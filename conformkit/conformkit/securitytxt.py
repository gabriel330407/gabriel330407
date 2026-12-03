"""Parse, validate and generate security.txt files (RFC 9116)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

KNOWN_FIELDS = {
    "acknowledgments", "canonical", "contact", "encryption", "expires",
    "hiring", "policy", "preferred-languages", "csaf",
}
SINGLE_FIELDS = {"expires", "preferred-languages"}
URI_FIELDS = {"acknowledgments", "canonical", "policy", "hiring", "csaf"}


@dataclass
class SecurityTxt:
    raw: str
    fields: dict = field(default_factory=dict)  # lower-case name -> list of values
    signed: bool = False
    errors: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
    expires: datetime | None = None
    unknown_fields: list = field(default_factory=list)

    @property
    def valid(self) -> bool:
        return not self.errors

    @property
    def contacts(self) -> list[str]:
        return self.fields.get("contact", [])

    @property
    def policy(self) -> str | None:
        values = self.fields.get("policy", [])
        return values[0] if values else None

    def to_dict(self) -> dict:
        return {
            "valid": self.valid,
            "signed": self.signed,
            "fields": self.fields,
            "expires": self.expires.isoformat() if self.expires else None,
            "errors": self.errors,
            "warnings": self.warnings,
            "unknown_fields": self.unknown_fields,
        }


def _strip_signature(text: str) -> tuple[str, bool]:
    if "-----BEGIN PGP SIGNED MESSAGE-----" not in text:
        return text, False
    lines = text.splitlines()
    out: list[str] = []
    state = "header"
    for line in lines:
        if state == "header":
            if line.startswith("-----BEGIN PGP SIGNED MESSAGE-----"):
                continue
            if line.strip() == "":
                state = "body"
            continue
        if state == "body":
            if line.startswith("-----BEGIN PGP SIGNATURE-----"):
                break
            out.append(line[2:] if line.startswith("- ") else line)
    return "\n".join(out), True


def parse_datetime(value: str) -> datetime | None:
    value = value.strip()
    try:
        parsed = datetime.fromisoformat(value.replace("z", "Z"))
    except ValueError:
        return None
    return parsed


def parse(text: str, now: datetime | None = None, source_url: str | None = None) -> SecurityTxt:
    now = now or datetime.now(timezone.utc)
    body, signed = _strip_signature(text)
    result = SecurityTxt(raw=text, signed=signed)

    for number, raw_line in enumerate(body.splitlines(), start=1):
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if ":" not in line:
            result.warnings.append(f"line {number}: not a 'Field: value' line")
            continue
        name, value = line.split(":", 1)
        name, value = name.strip().lower(), value.strip()
        if not value:
            result.warnings.append(f"line {number}: empty value for {name}")
            continue
        if name not in KNOWN_FIELDS:
            result.unknown_fields.append(name)
        result.fields.setdefault(name, []).append(value)

    contacts = result.fields.get("contact", [])
    if not contacts:
        result.errors.append("missing required Contact field")
    for contact in contacts:
        lowered = contact.lower()
        if lowered.startswith("http://"):
            result.warnings.append(f"Contact should use https: {contact}")
        elif not lowered.startswith(("mailto:", "https://", "tel:")):
            result.errors.append(f"Contact must be a URI (mailto:, https: or tel:): {contact}")

    expires_values = result.fields.get("expires", [])
    if not expires_values:
        result.errors.append("missing required Expires field")
    else:
        if len(expires_values) > 1:
            result.errors.append("Expires must appear only once")
        expires = parse_datetime(expires_values[0])
        if expires is None:
            result.errors.append(f"Expires is not an RFC 3339 date-time: {expires_values[0]}")
        else:
            if expires.tzinfo is None:
                result.warnings.append("Expires has no time zone; read as UTC")
                expires = expires.replace(tzinfo=timezone.utc)
            result.expires = expires
            if expires < now:
                result.errors.append(f"file expired on {expires.date().isoformat()}")
            elif expires - now > timedelta(days=366):
                result.warnings.append("Expires is more than a year ahead; RFC 9116 recommends less than one year")

    for name in SINGLE_FIELDS:
        if len(result.fields.get(name, [])) > 1 and name != "expires":
            result.errors.append(f"{name} must appear only once")

    for name in URI_FIELDS:
        for value in result.fields.get(name, []):
            if not value.lower().startswith("https://"):
                result.warnings.append(f"{name} should be an https URI: {value}")

    for value in result.fields.get("encryption", []):
        if not value.lower().startswith(("https://", "dns:", "openpgp4fpr:")):
            result.warnings.append("Encryption should point to a key (https:, dns: or openpgp4fpr:), not contain one")

    canonical = result.fields.get("canonical", [])
    if source_url and canonical and source_url not in canonical:
        result.warnings.append("the URL this file was fetched from is not listed in Canonical")

    return result


def generate(contacts: list[str], expires: datetime | None = None, policy: str | None = None,
             preferred_languages: list[str] | None = None, canonical: list[str] | None = None,
             encryption: list[str] | None = None, acknowledgments: str | None = None,
             hiring: str | None = None, csaf: str | None = None, now: datetime | None = None) -> str:
    """Build a valid security.txt body. Expires defaults to 360 days ahead."""
    if not contacts:
        raise ValueError("at least one contact is required")
    now = now or datetime.now(timezone.utc)
    expires = expires or (now + timedelta(days=360)).replace(hour=23, minute=59, second=59, microsecond=0)
    lines = [
        "# Security contact information for this organisation (RFC 9116).",
        "# Use these channels only to report security vulnerabilities.",
    ]
    for contact in contacts:
        if "@" in contact and not contact.lower().startswith(("mailto:", "https://", "tel:")):
            contact = "mailto:" + contact
        lines.append(f"Contact: {contact}")
    lines.append(f"Expires: {expires.astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')}")
    for key in encryption or []:
        lines.append(f"Encryption: {key}")
    if acknowledgments:
        lines.append(f"Acknowledgments: {acknowledgments}")
    if preferred_languages:
        lines.append(f"Preferred-Languages: {', '.join(preferred_languages)}")
    for url in canonical or []:
        lines.append(f"Canonical: {url}")
    if policy:
        lines.append(f"Policy: {policy}")
    if hiring:
        lines.append(f"Hiring: {hiring}")
    if csaf:
        lines.append(f"CSAF: {csaf}")
    return "\n".join(lines) + "\n"
