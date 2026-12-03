"""Compliant cold outreach: eligibility checks, personalised drafts, an outbox.

Defaults are deliberately strict:
* dry run: drafts are written as .eml files; sending needs SMTP settings and
  an explicit confirm flag;
* addresses published for vulnerability reports (security.txt, security@,
  psirt@ ...) are never used for marketing;
* country rules: where the law needs prior consent for B2B email, a lead is
  only eligible with a recorded consent basis; unknown countries are treated
  as consent-required;
* one sequence per domain, suppression list, daily cap, unsubscribe in
  every message, a postal address, and the data source stated (GDPR Art. 14).

The country table is a working summary for triage, not legal advice.
"""

from __future__ import annotations

import re
import smtplib
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
from pathlib import Path

from .leads import Lead

# rule codes:
#   opt_out            - allowed with identification and a working opt-out
#   opt_out_corporate  - allowed to companies (not sole traders) with opt-out
#   opt_out_relevant   - allowed B2B if relevant to the recipient's job, with opt-out
#   opt_out_adv        - allowed with "<ADV>" subject label and opt-out
#   implied_published  - needs consent, or an address conspicuously published for business, message relevant to role
#   generic_or_consent - consent, except impersonal company addresses (info@...)
#   consent            - prior consent required, also B2B
EMAIL_RULES = {
    "US": ("opt_out", "CAN-SPAM Act: no prior consent needed; truthful headers and subject, identify the message as "
                      "an ad, give a valid postal address, honour opt-outs within 10 business days."),
    "GB": ("opt_out_corporate", "PECR reg. 22 protects individual subscribers (incl. sole traders and some "
                                "partnerships). Limited companies and LLPs may be emailed if you identify yourself "
                                "and offer an opt-out. UK GDPR applies to named employees (legitimate interests, "
                                "privacy notice)."),
    "IE": ("opt_out_corporate", "S.I. 336/2011 reg. 13: email to corporate subscribers allowed unless they object; "
                                "consent needed for individuals."),
    "SE": ("opt_out_corporate", "Marketing Act s.19 consent rule protects natural persons; legal persons may be "
                                "emailed with an opt-out."),
    "FI": ("opt_out_corporate", "Information Society Code ss.200-202: legal persons may be emailed unless they have "
                                "refused."),
    "FR": ("opt_out_relevant", "CNIL: B2B email prospecting allowed without consent if the subject relates to the "
                               "recipient's profession, with an opt-out in every message."),
    "DE": ("consent", "UWG s.7(2) no. 2: email advertising needs prior express consent, also to businesses."),
    "AT": ("consent", "TKG 2021 s.174: prior consent required, also for businesses."),
    "IT": ("consent", "Privacy Code art. 130: prior consent, applied to business contacts too."),
    "ES": ("consent", "LSSI art. 21: prior request or express authorisation required, including B2B."),
    "NL": ("consent", "Telecommunicatiewet art. 11.7: consent needed for natural and legal persons, narrow "
                      "exceptions."),
    "PL": ("consent", "Electronic communications law: prior consent for direct marketing, also B2B."),
    "DK": ("consent", "Marketing Practices Act s.10: no unsolicited email marketing to anyone without consent."),
    "BE": ("generic_or_consent", "Consent required; a Royal Decree (4 April 2003) exception covers impersonal "
                                 "addresses of legal persons, such as info@."),
    "CA": ("implied_published", "CASL: consent required; implied consent where the address is conspicuously "
                                "published without a 'no CEM' statement and the message is relevant to the role."),
    "AU": ("implied_published", "Spam Act 2003: consent required; inferred consent where the address is "
                                "conspicuously published without a 'no spam' statement and the message is relevant "
                                "to the role."),
    "JP": ("implied_published", "Act on Specified Electronic Mail: opt-in, with an exception for addresses published "
                                "for business purposes unless refusal is indicated."),
    "KR": ("consent", "Network Act art. 50: prior consent for advertising information."),
    "CN": ("consent", "Measures for Internet E-mail Services art. 13: express consent for commercial email."),
    "IL": ("consent", "Communications Law s.30A: consent required (a single consent request to a business is "
                      "allowed; this tool does not send those)."),
    "HK": ("opt_out", "UEMO (Cap. 593): sender identification and a working unsubscribe facility."),
    "SG": ("opt_out_adv", "Spam Control Act: '<ADV>' label in the subject and an unsubscribe facility for "
                          "unsolicited commercial email sent in bulk."),
}
DEFAULT_RULE = ("consent", "Country not in the table: treated as consent-required until reviewed.")
# Conservative on purpose: a false positive only skips a lead.
SECURITY_ROLE_LOCALPARTS = re.compile(
    r"^(security|secure|psirt|cert|csirt|vuln|disclosure|bug-?bounty|abuse|soc|incident|infosec|"
    r"product-?security|hackerone|bugcrowd)[\w.+-]*@", re.I)
GENERIC_LOCALPARTS = re.compile(r"^(info|contact|hello|office|sales|kontakt|mail|enquiries|inquiries)@", re.I)
RE_EMAIL = re.compile(r"^[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}$", re.I)


@dataclass
class Sender:
    name: str
    company: str
    email: str
    postal_address: str
    website: str
    privacy_url: str
    unsubscribe_url: str = ""  # if empty, replying "unsubscribe" is the mechanism

    def problems(self) -> list[str]:
        missing = [k for k in ("name", "company", "email", "postal_address", "website", "privacy_url")
                   if not getattr(self, k)]
        return [f"sender.{k} is required" for k in missing]


@dataclass
class Decision:
    allowed: bool
    rule: str
    reasons: list = field(default_factory=list)


def _country(lead: Lead) -> str:
    code = (lead.country or "").upper()
    return "GB" if code == "UK" else code


def check(lead: Lead, security_contacts: list[str] | None = None, suppression: set | None = None,
          already_contacted: set | None = None) -> Decision:
    reasons: list[str] = []
    suppression = {s.lower() for s in (suppression or set())}
    email = (lead.contact_email or "").lower()
    rule, note = EMAIL_RULES.get(_country(lead), DEFAULT_RULE)
    if not email or not RE_EMAIL.match(email):
        reasons.append("no valid contact email")
    domain = email.split("@")[-1] if "@" in email else ""
    if email and SECURITY_ROLE_LOCALPARTS.match(email):
        reasons.append("address is a security-reporting channel; never used for marketing")
    for contact in security_contacts or []:
        if contact.lower().replace("mailto:", "") == email:
            reasons.append("address is listed in the company's security.txt; never used for marketing")
    if email in suppression or domain in suppression or lead.domain in suppression:
        reasons.append("on the suppression list")
    if already_contacted and (lead.domain in already_contacted or email in already_contacted):
        reasons.append("domain already in a sequence")
    if not lead.source:
        reasons.append("no recorded data source (needed for the GDPR Art. 14 notice)")
    basis = lead.basis
    if rule == "consent" and basis not in ("consent", "customer"):
        reasons.append(f"{_country(lead) or 'unknown country'}: {note}")
    elif rule == "implied_published" and basis not in ("consent", "customer", "published"):
        reasons.append(f"{_country(lead)}: needs consent or a conspicuously published business address "
                       f"(set basis=published only after checking). {note}")
    elif rule == "generic_or_consent" and basis not in ("consent", "customer") and not GENERIC_LOCALPARTS.match(email):
        reasons.append(f"{_country(lead)}: only impersonal addresses without consent. {note}")
    return Decision(allowed=not reasons, rule=rule, reasons=reasons)


# --------------------------------------------------------------------------
# Drafts
# --------------------------------------------------------------------------
# A gap that makes another one redundant: no policy page means its missing details are not worth listing.
IMPLIED_BY = {"ack_timeline": "vdp", "status_updates": "vdp", "security_txt_expiry": "security_txt",
              "support_end_date": "support_period"}
GAP_SENTENCES = {
    "security_txt": "there is no security.txt file at /.well-known/security.txt (RFC 9116), the standard place "
                    "researchers look for a reporting contact",
    "security_txt_expiry": "your security.txt has expired, so tools treat it as invalid",
    "vdp": "we could not find a vulnerability disclosure policy on the public pages we checked",
    "reporting_channel": "we could not find a published contact for reporting security issues",
    "ack_timeline": "your disclosure page does not say when reporters get an acknowledgement, which UK PSTI "
                    "requires",
    "status_updates": "your disclosure page does not say when reporters get status updates (a PSTI requirement)",
    "support_period": "we could not find a published security support period for your products",
    "support_end_date": "your support period has no end date; Australia's rules expect one, and CRA Art. 13(19) "
                        "requires at least the month and year",
    "advisories": "we found no published security advisories",
    "sbom": "we found no mention of SBOMs",
}

SEQUENCE = [
    {"step": 1, "day": 0, "subject": "{company}: {gap_count} (free report)"},
    {"step": 2, "day": 4, "subject": "Re: {company}: a ready-to-publish fix for the first gap"},
    {"step": 3, "day": 10, "subject": "Closing the loop on {company}'s disclosure gaps"},
]


def _greeting(lead: Lead) -> str:
    first = (lead.contact_name or "").split()[0] if lead.contact_name else ""
    return f"Hi {first}," if first else "Hello,"


def _footer(lead: Lead, sender: Sender) -> list[str]:
    unsubscribe = (f"Unsubscribe: {sender.unsubscribe_url}" if sender.unsubscribe_url
                   else "Reply \"unsubscribe\" and we will not contact you again.")
    return [
        "",
        "--",
        f"{sender.name}, {sender.company} - {sender.website}",
        sender.postal_address,
        f"You are receiving this business email about {lead.company}'s public security pages. "
        f"We found your address at: {lead.source}. Privacy notice: {sender.privacy_url}",
        unsubscribe,
    ]


def draft(lead: Lead, sender: Sender, report_url: str, step: int = 1) -> dict:
    """Return {'to','subject','body','step'} built only from facts in the scan."""
    gaps = [g for g in lead.gaps if g in GAP_SENTENCES and IMPLIED_BY.get(g) not in lead.gaps]
    template = next(s for s in SEQUENCE if s["step"] == step)
    gap_count = f"{len(gaps)} public security-disclosure gap{'' if len(gaps) == 1 else 's'}"
    subject = template["subject"].format(company=lead.company, gap_count=gap_count)
    if _country(lead) == "SG":
        subject = "<ADV> " + subject
    lines = [_greeting(lead), ""]
    if step == 1:
        lines += [
            f"I ran our automated check of {lead.domain}'s public security-disclosure pages. "
            f"It scored {lead.score}/100. The main gaps:",
            "",
            *[f"- {GAP_SENTENCES[g]}{'.' if i == len(gaps[:3]) - 1 else ';'}" for i, g in enumerate(gaps[:3])],
            "",
            "These matter now because UK PSTI (since April 2024) and Australia's Smart Device Rules (since March "
            "2026) are in force for consumer connected products, and EU CRA Article 14 vulnerability reporting has "
            "applied since 11 September 2026.",
            "",
            f"The full report, with the evidence and a fix for each item, is here: {report_url}",
            "The check only reads public web pages, so anything in your manuals or packaging will not show up.",
            "",
            "If useful, our tool generates the missing pages (disclosure policy, security.txt, support-period table, "
            "statements of compliance) for you to review.",
        ]
    elif step == 2:
        first_gap = GAP_SENTENCES.get(gaps[0], "the first gap") if gaps else "the gaps in the report"
        lines += [
            f"A quick follow-up on {lead.domain}: the fastest fix is usually the first one - {first_gap}.",
            "",
            "Our free generator produces a valid security.txt and a disclosure policy that states acknowledgement "
            f"and status-update times. You can start from the report: {report_url}",
        ]
    else:
        lines += [
            f"Last note from me about {lead.company}. If product security compliance sits with someone else, "
            "a forward would be appreciated; otherwise I will close this.",
            "",
            f"Report: {report_url}",
        ]
    lines += ["", sender.name] + _footer(lead, sender)
    return {"to": lead.contact_email, "subject": subject, "body": "\n".join(lines) + "\n", "step": step,
            "domain": lead.domain}


def to_message(item: dict, sender: Sender) -> EmailMessage:
    msg = EmailMessage()
    msg["From"] = f"{sender.name} <{sender.email}>"
    msg["To"] = item["to"]
    msg["Subject"] = item["subject"]
    msg["Date"] = formatdate(localtime=False)
    msg["Message-ID"] = make_msgid(domain=sender.email.split("@")[-1])
    if sender.unsubscribe_url:
        msg["List-Unsubscribe"] = f"<{sender.unsubscribe_url}>"
        msg["List-Unsubscribe-Post"] = "List-Unsubscribe=One-Click"
    else:
        msg["List-Unsubscribe"] = f"<mailto:{sender.email}?subject=unsubscribe>"
    msg.set_content(item["body"])
    return msg


def write_outbox(items: list[dict], sender: Sender, directory: str | Path) -> list[Path]:
    """Dry run: write each draft as an .eml file. Nothing is sent."""
    path = Path(directory)
    path.mkdir(parents=True, exist_ok=True)
    written = []
    for item in items:
        safe = re.sub(r"[^a-z0-9.-]+", "-", item["domain"].lower())
        file = path / f"{safe}-step{item['step']}.eml"
        file.write_bytes(bytes(to_message(item, sender)))
        written.append(file)
    return written


def plan(leads: list[Lead], sender: Sender, report_url_for, security_contacts_for=None, suppression=None,
         already_contacted=None, daily_cap: int = 30) -> dict:
    """Build today's step-1 drafts. Returns {'drafts': [...], 'skipped': [{domain, reasons}]}."""
    problems = sender.problems()
    if problems:
        raise ValueError("; ".join(problems))
    drafts, skipped = [], []
    for lead in leads:
        if len(drafts) >= daily_cap:
            skipped.append({"domain": lead.domain, "reasons": ["daily cap reached"]})
            continue
        if lead.score is None or lead.scan_error:
            skipped.append({"domain": lead.domain, "reasons": ["not scanned successfully"]})
            continue
        if not [g for g in lead.gaps if g in GAP_SENTENCES]:
            skipped.append({"domain": lead.domain, "reasons": ["no material gaps: nothing useful to say"]})
            continue
        contacts = security_contacts_for(lead) if security_contacts_for else []
        decision = check(lead, contacts, suppression, already_contacted)
        if not decision.allowed:
            skipped.append({"domain": lead.domain, "reasons": decision.reasons})
            continue
        drafts.append(draft(lead, sender, report_url_for(lead), step=1))
    return {"drafts": drafts, "skipped": skipped}


def send(items: list[dict], sender: Sender, host: str, port: int, username: str, password: str,
         confirm: bool = False, use_ssl: bool = True, suppression=None, on_sent=None) -> int:
    """Send drafts over SMTP. Refuses unless confirm=True (an explicit human decision).

    The suppression list is checked again at send time (an opt-out may have arrived after drafting),
    and on_sent(item) is called after each message so the caller can log it (store.log_outreach).
    """
    if not confirm:
        raise PermissionError("sending is disabled: pass confirm=True after a human has approved the batch")
    blocked = {value.lower() for value in (suppression or ())}
    smtp_cls = smtplib.SMTP_SSL if use_ssl else smtplib.SMTP
    sent = 0
    with smtp_cls(host, port, timeout=30) as smtp:
        if not use_ssl:
            smtp.starttls()
        smtp.login(username, password)
        for item in items:
            to = (item.get("to") or "").lower()
            if {to, to.split("@")[-1], (item.get("domain") or "").lower()} & blocked:
                continue
            smtp.send_message(to_message(item, sender))
            sent += 1
            if on_sent:
                on_sent(item)
    return sent


STOP_STATUSES = ("replied", "unsubscribed", "bounced", "complained")


def followups_due(history: list[dict], now: datetime | None = None, suppression=None) -> list[dict]:
    """Which companies are due their next email, from the outreach log.

    history rows: {domain, email, step, status, at}. A company stops for good at a reply, opt-out,
    bounce or complaint, or when its address or domain is suppressed; otherwise the next step is due
    once the gap in SEQUENCE has passed since the last step was sent.
    """
    now = now or datetime.now(timezone.utc)
    blocked = {value.lower() for value in (suppression or ())}
    stopped = {row["domain"] for row in history if row["status"] in STOP_STATUSES}
    last: dict[str, dict] = {}
    for row in history:
        if row["status"] == "sent" and (row["domain"] not in last or row["step"] > last[row["domain"]]["step"]):
            last[row["domain"]] = row
    due = []
    days = {step["step"]: step["day"] for step in SEQUENCE}
    for domain, row in sorted(last.items()):
        email = (row.get("email") or "").lower()
        if domain in stopped or {domain, email, email.split("@")[-1]} & blocked or row["step"] + 1 not in days:
            continue
        sent_at = datetime.fromisoformat(row["at"])
        if sent_at.tzinfo is None:
            sent_at = sent_at.replace(tzinfo=timezone.utc)
        if now - sent_at >= timedelta(days=days[row["step"] + 1] - days[row["step"]]):
            due.append({"domain": domain, "email": row["email"], "step": row["step"] + 1})
    return due


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")
