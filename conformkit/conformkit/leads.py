"""Lead list handling: import, de-duplicate, scan and prioritise manufacturers.

Leads come from public business sources the operator records in the
`source` column (for example the FCC equipment-authorisation grantee
register, trade-fair exhibitor lists or retailer brand pages), because GDPR
Art. 14 requires telling people where their data came from. The scanner
only reads public pages. Nothing here sends anything.
"""

from __future__ import annotations

import csv
import io
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone

from .scanner import normalize_domain

COLUMN_ALIASES = {
    "company": ("company", "company_name", "name", "organisation", "organization", "grantee_name", "brand"),
    "domain": ("domain", "website", "url", "site", "homepage"),
    "country": ("country", "country_code", "hq_country"),
    "category": ("category", "product", "product_category", "products"),
    "markets": ("markets", "sells_in", "regions"),
    "source": ("source", "lead_source", "provenance"),
    "contact_name": ("contact_name", "contact", "first_name", "full_name"),
    "contact_email": ("contact_email", "email", "e-mail"),
    "contact_role": ("contact_role", "role", "title", "job_title"),
    "basis": ("basis", "lawful_basis", "consent"),
    "notes": ("notes", "comment"),
}
HIGH_EXPOSURE = re.compile(
    r"router|gateway|camera|baby monitor|smart lock|door ?lock|alarm|doorbell|thermostat|smart ?home|"
    r"\bhub\b|wearable|smartwatch|toy|speaker|voice assistant|vpn|firewall|modem|access point|nas\b|"
    r"\bplug\b|light|bulb|robot|vacuum|e-?bike|charger|inverter|solar|ev charg", re.I)


@dataclass
class Lead:
    company: str
    domain: str
    country: str = ""
    category: str = ""
    markets: str = ""
    source: str = ""
    contact_name: str = ""
    contact_email: str = ""
    contact_role: str = ""
    basis: str = ""  # consent | published | customer | "" (none recorded)
    notes: str = ""
    score: int | None = None
    grade: str = ""
    gaps: list = field(default_factory=list)
    summary: str = ""
    scanned_at: str = ""
    scan_error: str = ""
    priority: float = 0.0

    def to_row(self) -> dict:
        row = asdict(self)
        row["gaps"] = ";".join(self.gaps)
        return row


def _pick(row: dict, key: str) -> str:
    lowered = {k.strip().lower(): (v or "").strip() for k, v in row.items() if k}
    for alias in COLUMN_ALIASES[key]:
        if lowered.get(alias):
            return lowered[alias]
    return ""


def read_csv(text: str) -> tuple[list[Lead], list[str]]:
    """Parse CSV text into leads. Returns (leads, problems)."""
    leads, problems, seen = [], [], set()
    reader = csv.DictReader(io.StringIO(text))
    for number, row in enumerate(reader, start=2):
        company, raw_domain = _pick(row, "company"), _pick(row, "domain")
        if not raw_domain:
            problems.append(f"row {number}: no domain/website")
            continue
        try:
            domain = normalize_domain(raw_domain)
        except ValueError as exc:
            problems.append(f"row {number}: {exc}")
            continue
        if domain in seen:
            problems.append(f"row {number}: duplicate domain {domain}")
            continue
        seen.add(domain)
        basis = _pick(row, "basis").lower()
        if basis in ("yes", "true", "1", "y"):
            basis = "consent"
        leads.append(Lead(
            company=company or domain, domain=domain, country=_pick(row, "country").upper()[:2],
            category=_pick(row, "category"), markets=_pick(row, "markets").upper(), source=_pick(row, "source"),
            contact_name=_pick(row, "contact_name"), contact_email=_pick(row, "contact_email").lower(),
            contact_role=_pick(row, "contact_role"), basis=basis, notes=_pick(row, "notes"),
        ))
    return leads, problems


def write_csv(leads: list[Lead]) -> str:
    out = io.StringIO()
    fields = list(Lead.__dataclass_fields__)
    writer = csv.DictWriter(out, fieldnames=fields)
    writer.writeheader()
    for lead in leads:
        writer.writerow(lead.to_row())
    return out.getvalue()


def prioritise(lead: Lead) -> float:
    """0-100. Bigger gaps, regulated markets, exposed categories and a lawful contact rank higher."""
    if lead.score is None:
        gap_part = 25.0  # unknown: middle of the range
    else:
        gap_part = (100 - lead.score) / 100 * 50
    markets = set(re.split(r"[;,/ ]+", lead.markets)) if lead.markets else set()
    if not markets:
        market_part = 10.0  # unknown
    else:
        market_part = 20.0 if markets & {"EU", "UK", "GB", "AU"} else 0.0
    category_part = 15.0 if HIGH_EXPOSURE.search(f"{lead.category} {lead.company}") else 5.0
    contact_part = 15.0 if lead.contact_email else 0.0
    return round(gap_part + market_part + category_part + contact_part, 1)


def scan_leads(leads: list[Lead], scanner, limit: int | None = None, on_progress=None) -> list[Lead]:
    """Scan each lead's domain with a Scanner (polite pacing is the fetcher's job)."""
    for index, lead in enumerate(leads[:limit] if limit else leads):
        try:
            result = scanner.scan(lead.domain)
            lead.score, lead.grade, lead.gaps = result.score, result.grade, result.gaps()
            lead.summary, lead.scanned_at = result.summary, result.scanned_at
            if not result.conclusive:
                lead.scan_error = "not checked: " + ("; ".join(result.errors) or "site could not be read")
        except Exception as exc:  # noqa: BLE001 - one bad domain must not stop the batch
            lead.scan_error = str(exc)
            lead.scanned_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        lead.priority = prioritise(lead)
        if on_progress:
            on_progress(index + 1, lead)
    for lead in leads:
        if not lead.priority:
            lead.priority = prioritise(lead)
    return sorted(leads, key=lambda l: -l.priority)
