"""Match SBOM components to known vulnerabilities and to known-exploited lists.

Sources (all free and public):
* OSV.dev query API (aggregates GitHub, PyPI, Go, RustSec, distro advisories...);
* CISA Known Exploited Vulnerabilities catalog (official JSON feed, with the
  cisagov/kev-data GitHub repository as a mirror);
* ENISA EU Vulnerability Database "exploited" list (parsed tolerantly: the
  endpoint could not be reached from the build sandbox, so verify the format
  before production use).

A component CVE on a known-exploited list is not automatically a CRA
Article 14 event: the vulnerability must be in *your* product and exploited.
These alerts start the triage clock in practice, so they come first.
"""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass, field

from .sbom import Component, Sbom, parse_purl

OSV_API = "https://api.osv.dev/v1"
KEV_URLS = [
    "https://www.cisa.gov/sites/default/files/feeds/known_exploited_vulnerabilities.json",
    "https://raw.githubusercontent.com/cisagov/kev-data/develop/known_exploited_vulnerabilities.json",
]
EUVD_EXPLOITED_URL = "https://euvdservices.enisa.europa.eu/api/exploitedvulnerabilities"
RE_CVE = re.compile(r"CVE-\d{4}-\d{4,}", re.I)
SEVERITY_RANK = {"CRITICAL": 4, "HIGH": 3, "MODERATE": 2, "MEDIUM": 2, "LOW": 1}
USER_AGENT = "ConformKit-VulnWatch/0.1"


class FeedError(RuntimeError):
    pass


def http_json(method: str, url: str, payload: dict | None = None, timeout: float = 30.0,
              max_bytes: int = 64 * 1024 * 1024):
    """Default transport for fixed public APIs (not user-supplied URLs)."""
    data = json.dumps(payload).encode() if payload is not None else None
    request = urllib.request.Request(url, data=data, method=method, headers={
        "User-Agent": USER_AGENT, "Accept": "application/json",
        **({"Content-Type": "application/json"} if data else {}),
    })
    try:
        with urllib.request.urlopen(request, timeout=timeout) as resp:  # noqa: S310 - fixed https hosts
            body = resp.read(max_bytes + 1)
    except urllib.error.HTTPError as exc:
        raise FeedError(f"{url}: HTTP {exc.code}") from exc
    except (urllib.error.URLError, OSError) as exc:
        raise FeedError(f"{url}: {getattr(exc, 'reason', exc)}") from exc
    if len(body) > max_bytes:
        raise FeedError(f"{url}: response larger than {max_bytes} bytes")
    try:
        return json.loads(body)
    except ValueError as exc:
        raise FeedError(f"{url}: not JSON") from exc


# --------------------------------------------------------------------------
# Known-exploited lists
# --------------------------------------------------------------------------
def load_kev(data: str | bytes | dict) -> dict[str, dict]:
    """CISA KEV JSON -> {CVE-ID: entry}."""
    doc = json.loads(data) if isinstance(data, (str, bytes)) else data
    entries = doc.get("vulnerabilities") if isinstance(doc, dict) else None
    if not isinstance(entries, list):
        raise ValueError("not a CISA KEV catalog (missing 'vulnerabilities' list)")
    out = {}
    for entry in entries:
        cve = str(entry.get("cveID", "")).upper()
        if cve:
            out[cve] = {
                "source": "CISA KEV",
                "date_added": entry.get("dateAdded"),
                "due_date": entry.get("dueDate"),
                "vendor": entry.get("vendorProject"),
                "product": entry.get("product"),
                "name": entry.get("vulnerabilityName"),
                "ransomware": entry.get("knownRansomwareCampaignUse"),
                "required_action": entry.get("requiredAction"),
            }
    return out


def fetch_kev(transport=http_json) -> tuple[dict[str, dict], str]:
    """Download the CISA catalog; returns (index, url used). Tries the official feed, then the mirror."""
    errors = []
    for url in KEV_URLS:
        try:
            return load_kev(transport("GET", url)), url
        except (FeedError, ValueError) as exc:
            errors.append(str(exc))
    raise FeedError("could not download the KEV catalog: " + "; ".join(errors))


def load_euvd_exploited(data) -> dict[str, dict]:
    """Tolerant parser for ENISA EUVD exploited-vulnerability lists -> {CVE-ID: entry}."""
    doc = json.loads(data) if isinstance(data, (str, bytes)) else data
    items = doc.get("items", doc.get("content", [])) if isinstance(doc, dict) else doc
    out = {}
    for item in items or []:
        if not isinstance(item, dict):
            continue
        text = " ".join(str(item.get(k, "")) for k in ("aliases", "id", "cveId", "cve", "alias"))
        for cve in {m.upper() for m in RE_CVE.findall(text)}:
            out[cve] = {"source": "EUVD exploited", "euvd_id": item.get("id"),
                        "exploited_since": item.get("exploitedSince"), "date_updated": item.get("dateUpdated")}
    return out


# --------------------------------------------------------------------------
# OSV
# --------------------------------------------------------------------------
def osv_query(component: Component) -> dict | None:
    """OSV query for a component, or None when OSV cannot match it (no known ecosystem or no version)."""
    if not component.ecosystem:
        return None
    if component.purl and "@" in component.purl:
        return {"package": {"purl": component.purl}}
    if component.purl and component.version:
        return {"package": {"purl": component.purl}, "version": component.version}
    if component.name and component.version:
        return {"package": {"name": component.name, "ecosystem": component.ecosystem}, "version": component.version}
    return None


class OsvClient:
    def __init__(self, transport=http_json, base: str = OSV_API, batch_size: int = 500):
        self.transport = transport
        self.base = base.rstrip("/")
        self.batch_size = batch_size
        self._cache: dict[str, dict] = {}

    def query(self, components: list[Component]) -> dict[int, list[str]]:
        """Return {index in components: [vuln ids]} for components that can be queried."""
        indexed = [(i, osv_query(c)) for i, c in enumerate(components)]
        indexed = [(i, q) for i, q in indexed if q]
        found: dict[int, list[str]] = {}
        for start in range(0, len(indexed), self.batch_size):
            chunk = indexed[start:start + self.batch_size]
            response = self.transport("POST", f"{self.base}/querybatch", {"queries": [q for _, q in chunk]})
            results = response.get("results", []) if isinstance(response, dict) else []
            for (index, query), result in zip(chunk, results):
                ids = [v["id"] for v in (result or {}).get("vulns", []) or [] if v.get("id")]
                token = (result or {}).get("next_page_token")
                while token:  # rare: more than 1000 vulns for one package version
                    page = self.transport("POST", f"{self.base}/query", {**query, "page_token": token})
                    ids += [v["id"] for v in page.get("vulns", []) or [] if v.get("id")]
                    token = page.get("next_page_token")
                if ids:
                    found[index] = ids
        return found

    def vuln(self, vuln_id: str) -> dict:
        if vuln_id not in self._cache:
            self._cache[vuln_id] = self.transport("GET", f"{self.base}/vulns/{vuln_id}", None)
        return self._cache[vuln_id]


# --------------------------------------------------------------------------
# Matching
# --------------------------------------------------------------------------
@dataclass
class Alert:
    component: str
    version: str
    purl: str
    vuln_id: str
    aliases: list
    summary: str
    severity: str
    known_exploited: bool
    exploited_sources: list = field(default_factory=list)
    kev: dict | None = None
    fixed_versions: list = field(default_factory=list)
    article14_triage: bool = False
    action: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


def _severity(vuln: dict) -> str:
    level = str((vuln.get("database_specific") or {}).get("severity", "")).upper()
    if level:
        return level
    for item in vuln.get("severity", []) or []:
        score = str(item.get("score", ""))
        if score.startswith("CVSS:"):
            return "SEE CVSS " + score
    return "UNKNOWN"


def _version_key(version: str) -> tuple:
    return tuple(int(part) for part in re.findall(r"\d+", version or ""))


def _package_names(component: Component) -> set[str]:
    names = {component.name.lower()} if component.name else set()
    parsed = parse_purl(component.purl)
    if parsed:
        ns, name = parsed["namespace"], parsed["name"]
        names.add(name.lower())
        if ns:
            names.add(f"{ns}:{name}".lower() if parsed["type"] == "maven" else f"{ns}/{name}".lower())
        if parsed["type"] == "pypi":
            names.add(re.sub(r"[-_.]+", "-", name).lower())
    return names


def _same_package(package: dict, component: Component) -> bool:
    if package.get("purl") and component.purl:
        return component.purl.lower().startswith(package["purl"].split("@")[0].lower())
    if package.get("name"):
        return package["name"].lower() in _package_names(component)
    return True


def _fixed_versions(vuln: dict, component: Component) -> list[str]:
    """Fixed versions for the range that contains the component's version (numeric heuristic);
    all fixed versions if no range can be matched."""
    every, matching = [], []
    current = _version_key(component.version)
    for affected in vuln.get("affected", []) or []:
        if not _same_package(affected.get("package") or {}, component):
            continue
        for rng in affected.get("ranges", []) or []:
            introduced = None
            for event in rng.get("events", []) or []:
                if "introduced" in event:
                    introduced = _version_key(event["introduced"])
                elif "fixed" in event:
                    fixed = event["fixed"]
                    if fixed not in every:
                        every.append(fixed)
                    if current and introduced is not None and introduced <= current < _version_key(fixed):
                        if fixed not in matching:
                            matching.append(fixed)
    return matching or every


def match(sbom: Sbom, osv: OsvClient, kev: dict | None = None, euvd: dict | None = None) -> dict:
    """Return {'alerts': [...], 'not_checked': [...], 'stats': {...}} sorted most urgent first."""
    kev, euvd = kev or {}, euvd or {}
    components = sbom.components
    hits = osv.query(components)
    alerts: list[Alert] = []
    for index, vuln_ids in hits.items():
        component = components[index]
        for vuln_id in vuln_ids:
            vuln = osv.vuln(vuln_id)
            aliases = sorted({a.upper() for a in vuln.get("aliases", []) or [] if a} |
                             ({vuln_id.upper()} if vuln_id.upper().startswith("CVE-") else set()))
            cves = [a for a in aliases if a.startswith("CVE-")]
            sources, kev_entry = [], None
            for cve in cves:
                if cve in kev:
                    kev_entry = kev[cve]
                    sources.append(f"CISA KEV ({cve}, added {kev[cve].get('date_added')})")
                if cve in euvd:
                    sources.append(f"EUVD exploited ({cve})")
            exploited = bool(sources)
            fixed = _fixed_versions(vuln, component)
            if exploited:
                action = ("Triage now: confirm whether the vulnerable code is present and reachable in each product "
                          "version that ships this component. If your product is affected and the vulnerability is "
                          "actively exploited, the CRA Article 14 clock (24h early warning) runs from the moment you "
                          "become aware. Record a VEX status either way.")
            else:
                action = "Assess exploitability; plan the update" + (f" to {', '.join(fixed)}" if fixed else "") + \
                         "; publish an advisory once fixed (CRA Annex I Part II point 4)."
            alerts.append(Alert(
                component=component.name, version=component.version, purl=component.purl, vuln_id=vuln_id,
                aliases=aliases, summary=vuln.get("summary") or (vuln.get("details") or "")[:200],
                severity=_severity(vuln), known_exploited=exploited, exploited_sources=sources, kev=kev_entry,
                fixed_versions=fixed, article14_triage=exploited, action=action,
            ))
    alerts.sort(key=lambda a: (not a.known_exploited, -SEVERITY_RANK.get(a.severity, 0), a.component, a.vuln_id))
    queried = {i for i, c in enumerate(components) if osv_query(c)}
    not_checked = [c.name + (f"@{c.version}" if c.version else "") for i, c in enumerate(components) if i not in queried]
    return {
        "alerts": [a.to_dict() for a in alerts],
        "not_checked": not_checked,
        "stats": {
            "components": len(components),
            "checked": len(queried),
            "vulnerable_components": len(hits),
            "alerts": len(alerts),
            "known_exploited": sum(1 for a in alerts if a.known_exploited),
            "kev_entries_loaded": len(kev),
            "euvd_entries_loaded": len(euvd),
        },
    }
