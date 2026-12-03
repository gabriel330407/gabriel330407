"""CRA Article 14 case tracking: clocks, report drafts, user notice and CSAF VEX.

Article 14 has applied since 11 September 2026. For an actively exploited
vulnerability in a product: early warning within 24 hours of becoming aware,
a vulnerability notification within 72 hours, and a final report no later
than 14 days after a corrective or mitigating measure is available. For a
severe incident: 24 hours, 72 hours, and a final report within one month of
the incident notification. Reports go through ENISA's Single Reporting
Platform. Drafts produced here must be reviewed by a person before sending.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone

from .rules import DISCLAIMER

VEX_STATUSES = ("under_investigation", "known_affected", "known_not_affected", "fixed")
VEX_JUSTIFICATIONS = (
    "component_not_present", "vulnerable_code_not_present", "vulnerable_code_not_in_execute_path",
    "vulnerable_code_cannot_be_controlled_by_adversary", "inline_mitigations_already_exist",
)


def _utc(value) -> datetime | None:
    if value is None or isinstance(value, datetime):
        return value.astimezone(timezone.utc) if value and value.tzinfo else (
            value.replace(tzinfo=timezone.utc) if value else None)
    parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    return parsed.astimezone(timezone.utc) if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _iso(value: datetime | None) -> str | None:
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if value else None


def _add_month(moment: datetime) -> datetime:
    month = moment.month + 1
    year = moment.year + (month - 1) // 12
    month = (month - 1) % 12 + 1
    for day in (moment.day, 30, 29, 28):
        try:
            return moment.replace(year=year, month=month, day=day)
        except ValueError:
            continue
    raise ValueError("unreachable")


@dataclass
class AffectedProduct:
    name: str
    versions: list
    status: str = "under_investigation"  # one of VEX_STATUSES
    justification: str = ""              # required for known_not_affected
    impact_statement: str = ""
    remediation: str = ""                # required for known_affected / fixed
    fixed_in: str = ""


@dataclass
class Case:
    id: str
    kind: str                     # "vulnerability" | "incident"
    title: str
    aware_at: datetime
    products: list
    cve: str = ""
    component: str = ""
    description: str = ""
    evidence_of_exploitation: str = ""
    member_states: list = field(default_factory=list)
    suspected_malicious: bool | None = None
    measure_available_at: datetime | None = None   # vulnerability: starts the 14-day clock
    early_warning_sent_at: datetime | None = None
    notification_sent_at: datetime | None = None    # incident: starts the one-month clock
    final_report_sent_at: datetime | None = None
    sensitivity: str = "TLP:AMBER - share with the coordinating CSIRT and ENISA only"
    users_informed_at: datetime | None = None
    log: list = field(default_factory=list)

    def __post_init__(self):
        if self.kind not in ("vulnerability", "incident"):
            raise ValueError("kind must be 'vulnerability' or 'incident'")
        for name in ("aware_at", "measure_available_at", "early_warning_sent_at", "notification_sent_at",
                     "final_report_sent_at", "users_informed_at"):
            setattr(self, name, _utc(getattr(self, name)))
        self.products = [p if isinstance(p, AffectedProduct) else AffectedProduct(**p) for p in self.products]

    # ---------------------------------------------------------------- clocks
    def deadlines(self, now: datetime | None = None) -> list[dict]:
        now = _utc(now) or datetime.now(timezone.utc)
        steps = [
            ("early_warning", "Early warning", self.aware_at + timedelta(hours=24), self.early_warning_sent_at),
            ("notification", "Vulnerability notification" if self.kind == "vulnerability" else "Incident notification",
             self.aware_at + timedelta(hours=72), self.notification_sent_at),
        ]
        if self.kind == "vulnerability":
            due = self.measure_available_at + timedelta(days=14) if self.measure_available_at else None
            note = None if due else "14 days after a corrective or mitigating measure is available"
        else:
            due = _add_month(self.notification_sent_at) if self.notification_sent_at else None
            note = None if due else "one month after the incident notification is submitted"
        steps.append(("final_report", "Final report", due, self.final_report_sent_at))
        out = []
        for key, label, due_at, done_at in steps:
            item = {"step": key, "label": label, "due_at": _iso(due_at), "done_at": _iso(done_at),
                    "status": "done" if done_at else "pending"}
            if due_at and not done_at:
                hours_left = (due_at - now).total_seconds() / 3600
                item["hours_left"] = round(hours_left, 1)
                item["status"] = "overdue" if hours_left < 0 else ("due_soon" if hours_left < 12 else "pending")
            if due_at is None:
                item["note"] = note
            out.append(item)
        return out

    def next_action(self, now: datetime | None = None) -> str:
        for item in self.deadlines(now):
            if item["status"] in ("overdue", "due_soon", "pending") and item.get("due_at"):
                return f"{item['label']} due {item['due_at']} ({item['status']})"
        if not self.users_informed_at:
            return "Inform affected users (Art. 14(8))"
        return "No open reporting step"

    def record(self, step: str, when=None, note: str = "") -> None:
        when = _utc(when) or datetime.now(timezone.utc)
        field_name = {"early_warning": "early_warning_sent_at", "notification": "notification_sent_at",
                      "final_report": "final_report_sent_at", "users_informed": "users_informed_at",
                      "measure_available": "measure_available_at"}.get(step)
        if not field_name:
            raise ValueError(f"unknown step: {step}")
        setattr(self, field_name, when)
        self.log.append({"at": _iso(when), "step": step, "note": note})

    # --------------------------------------------------------------- drafts
    def _products_text(self) -> str:
        return "; ".join(f"{p.name} ({', '.join(p.versions) or 'versions to confirm'})" for p in self.products)

    def early_warning(self) -> str:
        lines = [
            f"CRA Article 14 early warning - {self.title}",
            f"Type: {'actively exploited vulnerability (Art. 14(2)(a))' if self.kind == 'vulnerability' else 'severe incident having an impact on the security of the product (Art. 14(4)(a))'}",
            f"Became aware: {_iso(self.aware_at)}",
            f"Product(s): {self._products_text()}",
        ]
        if self.cve:
            lines.append(f"Vulnerability: {self.cve}" + (f" in component {self.component}" if self.component else ""))
        lines.append("Member States where the product is made available: " +
                     (", ".join(self.member_states) if self.member_states else "TO COMPLETE"))
        if self.kind == "incident":
            suspected = {True: "yes", False: "no", None: "unknown at this stage"}[self.suspected_malicious]
            lines.append(f"Suspected to be caused by unlawful or malicious acts: {suspected}")
        lines.append(f"Sensitivity: {self.sensitivity}")
        return "\n".join(lines) + "\n"

    def notification(self) -> str:
        affected = [p for p in self.products if p.status in ("known_affected", "under_investigation")]
        measures = [p.remediation for p in self.products if p.remediation]
        lines = [
            f"CRA Article 14 {'vulnerability' if self.kind == 'vulnerability' else 'incident'} notification - {self.title}",
            f"Product(s) concerned: {self._products_text()}",
            "General nature of the " + ("exploit and of the vulnerability: " if self.kind == "vulnerability"
                                        else "incident and initial assessment: ") + (self.description or "TO COMPLETE"),
        ]
        if self.evidence_of_exploitation:
            lines.append(f"Evidence of exploitation: {self.evidence_of_exploitation}")
        lines += [
            "Corrective or mitigating measures taken: " + ("; ".join(measures) if measures else "TO COMPLETE"),
            "Measures users can take: TO COMPLETE",
            f"Products still affected or under investigation: {', '.join(p.name for p in affected) or 'none'}",
            f"How sensitive we consider this information: {self.sensitivity}",
        ]
        return "\n".join(lines) + "\n"

    def final_report(self) -> str:
        if self.kind == "vulnerability":
            lines = [
                f"CRA Article 14 final report (vulnerability) - {self.title}",
                f"Description, severity and impact: {self.description or 'TO COMPLETE'}",
                "Information on the malicious actor, where available: TO COMPLETE or 'not available'",
                "Security update or other corrective measures made available: " +
                ("; ".join(f"{p.name}: {p.remediation}" + (f" (fixed in {p.fixed_in})" if p.fixed_in else "")
                           for p in self.products if p.remediation) or "TO COMPLETE"),
            ]
        else:
            lines = [
                f"CRA Article 14 final report (incident) - {self.title}",
                f"Detailed description, severity and impact: {self.description or 'TO COMPLETE'}",
                "Type of threat or root cause likely to have triggered the incident: TO COMPLETE",
                "Applied and ongoing mitigation measures: " +
                ("; ".join(p.remediation for p in self.products if p.remediation) or "TO COMPLETE"),
            ]
        return "\n".join(lines) + "\n"

    def user_notice(self) -> str:
        lines = [f"Security notice: {self.title}", ""]
        if self.cve:
            lines.append(f"We are aware of a vulnerability ({self.cve}) that is being actively exploited and affects:")
        else:
            lines.append("We are aware of a security incident that affects:")
        for p in self.products:
            if p.status in ("known_affected", "under_investigation"):
                lines.append(f"- {p.name}, versions {', '.join(p.versions) or 'to be confirmed'}")
        lines += ["", "What you should do now:"]
        remediations = [f"- {p.name}: {p.remediation}" for p in self.products if p.remediation]
        lines += remediations or ["- TO COMPLETE: concrete steps (update, configuration change, workaround)."]
        lines += ["", "We will update this notice as we learn more. Machine-readable version: CSAF document "
                      "published with this notice."]
        return "\n".join(lines) + "\n"

    # ----------------------------------------------------------------- CSAF
    def to_csaf_vex(self, publisher_name: str, publisher_namespace: str, now: datetime | None = None,
                    status: str = "draft") -> dict:
        """CSAF 2.0 VEX document. Validate it with a CSAF validator before publishing."""
        now = _utc(now) or datetime.now(timezone.utc)
        vendor_branches, ids = [], {}
        counter = 0
        for product in self.products:
            version_branches = []
            for version in product.versions or ["unspecified"]:
                counter += 1
                pid = f"CSAFPID-{counter:04d}"
                ids.setdefault(product.name, []).append(pid)
                version_branches.append({"category": "product_version", "name": version,
                                         "product": {"product_id": pid, "name": f"{product.name} {version}"}})
            vendor_branches.append({"category": "product_name", "name": product.name, "branches": version_branches})
        product_status: dict[str, list] = {}
        flags, threats, remediations = [], [], []
        for product in self.products:
            pids = ids[product.name]
            product_status.setdefault(product.status, []).extend(pids)
            if product.status == "known_not_affected":
                if product.justification in VEX_JUSTIFICATIONS:
                    flags.append({"label": product.justification, "product_ids": pids})
                threats.append({"category": "impact", "product_ids": pids,
                                "details": product.impact_statement or "Not affected: TO COMPLETE impact statement."})
            if product.status in ("known_affected", "fixed"):
                remediations.append({
                    "category": "vendor_fix" if product.fixed_in or product.status == "fixed" else "mitigation",
                    "details": product.remediation or "TO COMPLETE: update or mitigation.",
                    "product_ids": pids,
                })
        vulnerability = {
            "notes": [{"category": "description", "title": "Summary", "text": self.description or self.title}],
            "product_status": product_status,
        }
        if self.cve:
            vulnerability["cve"] = self.cve
        else:
            vulnerability["ids"] = [{"system_name": "Internal", "text": self.id}]
        if flags:
            vulnerability["flags"] = flags
        if threats:
            vulnerability["threats"] = threats
        if remediations:
            vulnerability["remediations"] = remediations
        if self.evidence_of_exploitation:
            vulnerability["notes"].append({"category": "general", "title": "Exploitation",
                                           "text": self.evidence_of_exploitation})
        return {
            "document": {
                "category": "csaf_vex",
                "csaf_version": "2.0",
                "publisher": {"category": "vendor", "name": publisher_name, "namespace": publisher_namespace},
                "title": self.title,
                "tracking": {
                    "id": self.id,
                    "status": status,
                    "version": "1",
                    "initial_release_date": _iso(now),
                    "current_release_date": _iso(now),
                    "revision_history": [{"date": _iso(now), "number": "1", "summary": "Initial version."}],
                },
                "notes": [{"category": "legal_disclaimer", "title": "Draft", "text": DISCLAIMER}],
            },
            "product_tree": {"branches": [{"category": "vendor", "name": publisher_name, "branches": vendor_branches}]},
            "vulnerabilities": [vulnerability],
        }

    def to_dict(self) -> dict:
        data = asdict(self)
        for key, value in list(data.items()):
            if isinstance(value, datetime):
                data[key] = _iso(value)
        return data

    @classmethod
    def from_dict(cls, data: dict) -> "Case":
        return cls(**data)


def case_from_alert(alert: dict, products: list[dict], aware_at=None, case_id: str | None = None) -> Case:
    """Open a triage case from a known-exploited alert produced by vulns.match()."""
    aware_at = _utc(aware_at) or datetime.now(timezone.utc)
    cves = [a for a in alert.get("aliases", []) if a.startswith("CVE-")]
    cve = cves[0] if cves else ""
    return Case(
        id=case_id or f"CK-{aware_at:%Y%m%d}-{(cve or alert.get('vuln_id', 'CASE')).replace('CVE-', '')}",
        kind="vulnerability",
        title=f"{cve or alert.get('vuln_id')} in {alert.get('component')} {alert.get('version')}",
        aware_at=aware_at,
        products=products,
        cve=cve,
        component=f"{alert.get('component')} {alert.get('version')}",
        description=alert.get("summary", ""),
        evidence_of_exploitation="; ".join(alert.get("exploited_sources", [])),
    )


def dumps(case: Case) -> str:
    return json.dumps(case.to_dict(), indent=2)
