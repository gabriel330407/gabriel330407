"""Outside-in readiness scan of a manufacturer's public security disclosures.

What it checks (public web pages only, at most ~16 GET requests per domain):
* /.well-known/security.txt (RFC 9116) and its validity;
* a vulnerability disclosure policy page and what it promises
  (reporting channel, acknowledgement time, status updates);
* a published support period, ideally with an end date;
* security advisories / CSAF provider metadata;
* SBOM availability and published declarations (PSTI/AU statements, EU DoC).

The score is a transparent sum of points; every finding carries the legal
references it relates to and a concrete fix. A missing page means "not found
in the public pages checked", never proof of non-compliance: documents that
ship with the product (manuals, packaging) are invisible to this scan.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from html.parser import HTMLParser
from urllib.parse import urljoin, urlparse

from . import securitytxt
from .http import HttpFetcher, RobotsCache, UnsafeURL, validate_url
from .rules import LEGAL_REFS

COMMON_PATHS = [
    "/security", "/vulnerability-disclosure", "/vulnerability-disclosure-policy",
    "/responsible-disclosure", "/psirt", "/product-security", "/security-advisories", "/trust",
]
LINK_HINT = re.compile(
    r"security|vulnerab|disclos|psirt|bug.?bounty|\bcvd\b|advisor|trust|end.of.(life|support)|support.period",
    re.I,
)
NUM = r"(\d+|one|two|three|four|five|six|seven|ten|fourteen|thirty)"
RE_VDP = re.compile(
    r"vulnerabilit(y|ies).{0,80}(report|disclos)|report.{0,60}vulnerabilit|\bpsirt\b|bug bounty|"
    r"responsible disclosure|coordinated (vulnerability )?disclosure", re.I | re.S)
RE_ACK = re.compile(
    rf"acknowledg\w*.{{0,120}}?\b(within|in)\s+{NUM}\s*(business |working |calendar )?(hours?|days?|weeks?)\b|"
    rf"\b(within|in)\s+{NUM}\s*(business |working |calendar )?(hours?|days?|weeks?)\b.{{0,80}}acknowledg", re.I | re.S)
RE_STATUS = re.compile(r"status updates?|keep you (informed|updated)|regular updates|update you (on|about)|progress updates?", re.I)
RE_SAFE_HARBOR = re.compile(r"safe harbou?r|good[- ]faith|will not (pursue|initiate|take) legal action", re.I)
RE_SUPPORT = re.compile(
    r"support period|security updates? (until|through|for at least|for a minimum)|minimum security update period|"
    r"end[- ]of[- ](support|life)|receive security updates|security support (ends|until)", re.I)
RE_DATE = re.compile(
    r"\b(19|20)\d{2}-(0[1-9]|1[0-2])\b|\b(jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?\s+(19|20)\d{2}\b|"
    r"\b(0?[1-9]|[12]\d|3[01])[./](0?[1-9]|1[0-2])[./](19|20)\d{2}\b|\b(19|20)\d{2}\b", re.I)
RE_SOC = re.compile(r"statements? of compliance", re.I)
RE_DOC = re.compile(r"declarations? of conformity|\bEU DoCs?\b", re.I)
RE_SBOM = re.compile(r"\bSBOMs?\b|software bill of materials|CycloneDX|\bSPDX\b", re.I)
RE_ADVISORY = re.compile(r"security advisor(y|ies)|security bulletins?|\bCVE-\d{4}-\d{4,}\b", re.I)
RE_CRA = re.compile(r"cyber resilience act|2024/2847", re.I)
RE_PSTI = re.compile(r"\bPSTI\b|product security and telecommunications infrastructure", re.I)
RE_EMAIL = re.compile(r"[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}", re.I)
RE_JS_SHELL = re.compile(r"<script[^>]+src=|enable javascript|id=[\"'](root|app|__next|__nuxt)[\"']", re.I)
NEUTRAL_TITLES = {
    "security_txt": "security.txt", "security_txt_expiry": "security.txt expiry",
    "security_txt_policy": "Policy link in security.txt", "vdp": "Vulnerability disclosure policy",
    "reporting_channel": "Reporting channel", "ack_timeline": "Acknowledgement time",
    "status_updates": "Status-update commitment", "support_period": "Support period",
    "support_end_date": "Support end date", "advisories": "Security advisories", "sbom": "SBOM information",
    "declarations": "Declarations online",
}
RE_DOMAIN = re.compile(r"^(?=.{1,253}$)([a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")


class _PageParser(HTMLParser):
    SKIP = {"script", "style", "noscript", "template", "svg"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.links: list[tuple[str, str]] = []
        self.text_parts: list[str] = []
        self.title = ""
        self.lang = ""
        self._skip_depth = 0
        self._in_title = False
        self._href: str | None = None
        self._anchor_text: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag == "html" and not self.lang:
            self.lang = (dict(attrs).get("lang") or "").strip().lower()
        if tag in self.SKIP:
            self._skip_depth += 1
        elif tag == "title":
            self._in_title = True
        elif tag == "a":
            self._href = dict(attrs).get("href")
            self._anchor_text = []

    def handle_endtag(self, tag):
        if tag in self.SKIP and self._skip_depth:
            self._skip_depth -= 1
        elif tag == "title":
            self._in_title = False
        elif tag == "a" and self._href is not None:
            self.links.append((self._href, " ".join(self._anchor_text).strip()))
            self._href = None

    def handle_data(self, data):
        if self._skip_depth:
            return
        if self._in_title:
            self.title += data
        if self._href is not None:
            self._anchor_text.append(data.strip())
        if data.strip():
            self.text_parts.append(data.strip())

    @property
    def text(self) -> str:
        return " ".join(self.text_parts)


@dataclass
class Finding:
    id: str
    status: str  # pass | warn | fail | info | unknown (could not be checked)
    title: str
    detail: str
    points: int
    max_points: int
    legal: list = field(default_factory=list)
    fix: str = ""
    evidence: str = ""


@dataclass
class ScanResult:
    domain: str
    scanned_at: str
    score: int
    grade: str
    summary: str
    findings: list
    security_txt: dict | None
    pages_checked: list
    errors: list
    conclusive: bool = True  # False when the site could not be read well enough to judge it

    def to_dict(self) -> dict:
        data = asdict(self)
        data["gaps"] = self.gaps()
        return data

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), indent=2)

    def gaps(self) -> list[str]:
        return [f.id for f in self.findings if f.status in ("fail", "warn") and f.max_points]

    def finding(self, finding_id: str) -> Finding | None:
        return next((f for f in self.findings if f.id == finding_id), None)


def normalize_domain(value: str) -> str:
    value = value.strip().lower()
    if "://" not in value:
        value = "https://" + value
    host = urlparse(value).hostname or ""
    host = host.rstrip(".")
    try:
        host = host.encode("idna").decode("ascii")
    except UnicodeError as exc:
        raise ValueError(f"invalid domain: {value}") from exc
    if not RE_DOMAIN.match(host):
        raise ValueError(f"invalid domain: {value}")
    return host


def _grade(score: int) -> str:
    for threshold, grade in ((85, "A"), (70, "B"), (50, "C"), (30, "D")):
        if score >= threshold:
            return grade
    return "F"


def _snippet(text: str, match: re.Match, width: int = 160) -> str:
    start = max(0, match.start() - 40)
    return " ".join(text[start:start + width].split())


def _unclear(resp) -> str | None:
    """Why a response proves nothing about the resource (blocked, rate-limited, server error), if it doesn't."""
    if resp.status == 0:
        return resp.error or "no response"
    if resp.status in (401, 403, 429) or resp.status >= 500:
        return f"HTTP {resp.status}"
    return None


def _same_site(host: str, domain: str) -> bool:
    host = (host or "").lower()
    bare = domain[4:] if domain.startswith("www.") else domain
    return host == bare or host.endswith("." + bare)


class Scanner:
    def __init__(self, fetcher=None, scheme: str = "https", max_pages: int = 12,
                 now: datetime | None = None, allow_private: bool = False):
        self.fetcher = fetcher or HttpFetcher(allow_private=allow_private)
        self.scheme = scheme
        self.max_pages = max_pages
        self.now = now
        self.allow_private = allow_private
        self.robots = RobotsCache(self.fetcher)

    # -- fetching helpers ---------------------------------------------------
    def _origin(self, domain: str) -> str:
        return f"{self.scheme}://{domain}"

    def _fetch_security_txt(self, origin: str):
        """Return (response, path, problem). problem is set when the canonical location could not be read."""
        problem = None
        for path in ("/.well-known/security.txt", "/security.txt"):
            resp = self.fetcher.get(origin + path)
            text = resp.text if resp.ok else ""
            looks_html = "<html" in text[:2000].lower() or resp.content_type == "text/html"
            if resp.ok and "contact:" in text.lower() and not looks_html:
                return resp, path, None
            if path == "/.well-known/security.txt":
                problem = _unclear(resp)
        return None, None, problem

    def scan(self, domain: str) -> ScanResult:
        domain = normalize_domain(domain) if not self.allow_private else domain.strip().lower()
        now = self.now or datetime.now(timezone.utc)
        errors: list[str] = []
        pages: list[str] = []
        evidence: dict[str, tuple[str, str]] = {}
        texts: list[tuple[str, str]] = []
        origin = self._origin(domain)
        if not self.allow_private:
            try:
                validate_url(origin + "/", resolve=False)
            except UnsafeURL as exc:
                raise ValueError(str(exc)) from exc

        # 1. security.txt
        st_resp, st_path, st_problem = self._fetch_security_txt(origin)
        if st_problem:
            errors.append(f"/.well-known/security.txt could not be read ({st_problem})")
        parsed_st = None
        if st_resp is not None:
            parsed_st = securitytxt.parse(st_resp.text, now=now, source_url=st_resp.final_url)
            pages.append(st_resp.final_url)

        # 2. home page and links
        home = self.fetcher.get(origin + "/")
        if home.status == 0 and not domain.startswith("www."):
            alt = self.fetcher.get(f"{self.scheme}://www.{domain}/")
            if alt.status:
                home = alt
        candidates: list[str] = []
        home_hash = None
        conclusive = home.ok
        unread_reason = ("the site did not respond to the scanner" if home.status == 0
                         else f"the server answered HTTP {home.status}")
        if home.ok:
            pages.append(home.final_url)
            parser = _PageParser()
            parser.feed(home.text)
            texts.append((home.final_url, parser.text))
            if parser.lang and not parser.lang.startswith("en"):
                conclusive = False
                unread_reason = f'its pages are in another language (lang="{parser.lang}"), and the check reads English only so far'
                errors.append(f"the site is in another language (lang=\"{parser.lang}\"); this check reads English "
                              "pages only so far")
            elif len(parser.text) < 200 and len(parser.links) < 3 and RE_JS_SHELL.search(home.text):
                conclusive = False
                unread_reason = "its home page is built with JavaScript, which the check does not run"
                errors.append("the home page has almost no readable text or links; it is probably built in the "
                              "browser with JavaScript, which this check does not run")
            home_hash = hashlib.sha1(parser.text.encode()).hexdigest()
            for href, label in parser.links:
                if not href or href.startswith(("mailto:", "tel:", "javascript:", "#")):
                    continue
                absolute = urljoin(home.final_url, href)
                if not _same_site(urlparse(absolute).hostname, domain):
                    continue
                if LINK_HINT.search(href) or LINK_HINT.search(label):
                    candidates.append(absolute.split("#")[0])
        elif home.error or home.status == 0:
            errors.append(f"home page: {home.error or 'no response'}")
        else:
            errors.append(f"home page returned HTTP {home.status}")

        if parsed_st and parsed_st.policy:
            candidates.insert(0, parsed_st.policy)
        base = home.final_url if home.ok else origin + "/"
        candidates += [urljoin(base, path) for path in COMMON_PATHS]

        seen = set(pages)
        fetched = 0
        for url in candidates:
            if fetched >= self.max_pages:
                break
            if url in seen or not url.startswith(("http://", "https://")):
                continue
            seen.add(url)
            if not self.robots.allowed(url):
                continue
            resp = self.fetcher.get(url)
            fetched += 1
            if not resp.ok or resp.content_type not in ("text/html", "text/plain", "application/xhtml+xml", ""):
                continue
            parser = _PageParser()
            parser.feed(resp.text)
            digest = hashlib.sha1(parser.text.encode()).hexdigest()
            if digest == home_hash:
                continue  # soft 404 that serves the home page
            pages.append(resp.final_url)
            texts.append((resp.final_url, parser.text))

        csaf = self.fetcher.get(origin + "/.well-known/csaf/provider-metadata.json")
        csaf_ok = False
        if csaf.ok:
            try:
                json.loads(csaf.text)
                csaf_ok = True
                pages.append(csaf.final_url)
            except ValueError:
                pass

        # Prefer evidence from dedicated pages; the home page often only links to them.
        ordered = texts[1:] + texts[:1] if home.ok else texts

        def find(regex: re.Pattern, key: str) -> bool:
            for url, text in ordered:
                match = regex.search(text)
                if match:
                    evidence[key] = (url, _snippet(text, match))
                    return True
            return False

        has_vdp = find(RE_VDP, "vdp")
        has_ack = find(RE_ACK, "ack")
        has_status = find(RE_STATUS, "status")
        has_support = find(RE_SUPPORT, "support")
        has_support_date = False
        for url, text in ordered:
            for match in RE_SUPPORT.finditer(text):
                window = text[match.start(): match.end() + 200]
                if RE_DATE.search(window):
                    has_support_date = True
                    evidence["support_date"] = (url, " ".join(window[:180].split()))
                    break
            if has_support_date:
                break
        has_advisories = find(RE_ADVISORY, "advisories")
        has_sbom = find(RE_SBOM, "sbom")
        has_decl = find(RE_SOC, "declarations") or find(RE_DOC, "declarations")
        has_safe_harbor = find(RE_SAFE_HARBOR, "safe_harbor")
        mentions_cra = find(RE_CRA, "cra")
        mentions_psti = find(RE_PSTI, "psti")
        vdp_email = False
        if has_vdp:
            vdp_url = evidence["vdp"][0]
            vdp_text = next(text for url, text in texts if url == vdp_url)
            vdp_email = bool(RE_EMAIL.search(vdp_text)) or "form" in vdp_text.lower()

        findings = self._findings(parsed_st, st_path, has_vdp, vdp_email, has_ack, has_status, has_support,
                                  has_support_date, csaf_ok, has_advisories, has_sbom, has_decl,
                                  has_safe_harbor, mentions_cra, mentions_psti, evidence, st_problem)
        score = sum(f.points for f in findings)
        if conclusive:
            grade, summary = _grade(score), _summary(findings)
        else:
            # A site we could not read proves nothing: never report its gaps as findings.
            for f in findings:
                if f.status in ("fail", "warn") and f.max_points:
                    f.status, f.fix = "unknown", ""
                    f.title = NEUTRAL_TITLES.get(f.id, f.title) + ": not checked"
                    f.detail = "Not checked: the site could not be read well enough to judge this."
            grade = "?"
            summary = (f"Not graded: {unread_reason}. This is not evidence that anything is missing; the full "
                       "report lists the technical details. Run it again later or from another network.")
        return ScanResult(
            domain=domain,
            scanned_at=now.isoformat(timespec="seconds"),
            score=score,
            grade=grade,
            summary=summary,
            findings=findings,
            security_txt=parsed_st.to_dict() if parsed_st else None,
            pages_checked=pages,
            errors=errors,
            conclusive=conclusive,
        )

    @staticmethod
    def _findings(st, st_path, has_vdp, vdp_email, has_ack, has_status, has_support, has_support_date,
                  csaf_ok, has_advisories, has_sbom, has_decl, has_safe_harbor, mentions_cra,
                  mentions_psti, evidence, st_problem=None) -> list[Finding]:
        ev = lambda key: f"{evidence[key][0]} - \"{evidence[key][1]}\"" if key in evidence else ""  # noqa: E731
        out: list[Finding] = []
        if st is None and st_problem:
            detail = f"/.well-known/security.txt could not be read ({st_problem}), so its presence is unknown."
            fix = "Make sure automated tools can fetch the file: it exists to be machine-readable."
            out.append(Finding("security_txt", "unknown", "security.txt could not be checked", detail, 0, 15,
                               LEGAL_REFS["security_txt"], fix))
            out.append(Finding("security_txt_expiry", "unknown", "security.txt expiry", "Not checked.", 0, 5,
                               LEGAL_REFS["security_txt"]))
            out.append(Finding("security_txt_policy", "unknown", "Policy link in security.txt", "Not checked.", 0, 5,
                               LEGAL_REFS["security_txt"]))
        elif st is None:
            out.append(Finding("security_txt", "fail", "No security.txt file",
                               "Nothing was found at /.well-known/security.txt.", 0, 15, LEGAL_REFS["security_txt"],
                               "Publish /.well-known/security.txt with a Contact and an Expires date (RFC 9116)."))
            out.append(Finding("security_txt_expiry", "fail", "security.txt expiry", "No file to check.", 0, 5,
                               LEGAL_REFS["security_txt"], "Set an Expires date less than a year ahead and renew it."))
            out.append(Finding("security_txt_policy", "fail", "Policy link in security.txt", "No file to check.", 0, 5,
                               LEGAL_REFS["security_txt"], "Add a Policy: line pointing to your disclosure policy."))
        else:
            contact_ok = bool(st.contacts) and not any("Contact must" in e for e in st.errors)
            location = "legacy /security.txt location" if st_path == "/security.txt" else "/.well-known/security.txt"
            out.append(Finding("security_txt", "pass" if contact_ok else "warn",
                               "security.txt published" if contact_ok else "security.txt has problems",
                               f"Found at {location}; contacts: {', '.join(st.contacts) or 'none'}.",
                               15 if contact_ok else 5, 15, LEGAL_REFS["security_txt"],
                               "" if contact_ok else "Fix the Contact field: " + "; ".join(st.errors)))
            expired = any("expired" in e for e in st.errors)
            if st.expires and not expired:
                out.append(Finding("security_txt_expiry", "pass", "security.txt is current",
                                   f"Expires {st.expires.date().isoformat()}.", 5, 5, LEGAL_REFS["security_txt"]))
            else:
                detail = "The file has expired, so tools and researchers treat it as stale." if expired \
                    else "Expires is missing or unreadable."
                out.append(Finding("security_txt_expiry", "fail", "security.txt expired or undated", detail, 0, 5,
                                   LEGAL_REFS["security_txt"], "Update the Expires field and set a renewal reminder."))
            if st.policy:
                out.append(Finding("security_txt_policy", "pass", "security.txt links a policy", st.policy, 5, 5,
                                   LEGAL_REFS["security_txt"]))
            else:
                out.append(Finding("security_txt_policy", "fail", "security.txt has no Policy link",
                                   "Researchers cannot find your disclosure rules from the file.", 0, 5,
                                   LEGAL_REFS["security_txt"], "Add a Policy: line pointing to your disclosure policy."))

        out.append(Finding("vdp", "pass" if has_vdp else "fail",
                           "Vulnerability disclosure policy found" if has_vdp else "No vulnerability disclosure policy found",
                           ev("vdp") or "No page in the checked locations explains how to report a vulnerability.",
                           15 if has_vdp else 0, 15, LEGAL_REFS["reporting_contact"],
                           "" if has_vdp else "Publish a disclosure policy page and link it from your footer and security.txt."))
        channel = bool(st and st.contacts) or vdp_email
        if not channel and st_problem:
            out.append(Finding("reporting_channel", "unknown", "Reporting channel not confirmed",
                               "No contact was found on the pages read, and security.txt could not be checked.", 0, 5,
                               LEGAL_REFS["reporting_contact"]))
        else:
            out.append(Finding("reporting_channel", "pass" if channel else "fail",
                               "Reporting channel published" if channel else "No reporting channel published",
                               "A contact address or form for vulnerability reports is public." if channel
                               else "No security contact address or form was found.", 5 if channel else 0, 5,
                               LEGAL_REFS["reporting_contact"],
                               "" if channel else "Publish a monitored address such as security@ or a web form."))
        out.append(Finding("ack_timeline", "pass" if has_ack else "fail",
                           "Acknowledgement time stated" if has_ack else "No acknowledgement time stated",
                           ev("ack") or "Reporters are not told when they will hear back.", 5 if has_ack else 0, 5,
                           LEGAL_REFS["ack_timeline"],
                           "" if has_ack else "State when reporters get an acknowledgement (e.g. within 5 working days)."))
        out.append(Finding("status_updates", "pass" if has_status else "fail",
                           "Status updates promised" if has_status else "No status-update commitment",
                           ev("status") or "Reporters are not told they will receive updates until resolution.",
                           5 if has_status else 0, 5, LEGAL_REFS["ack_timeline"],
                           "" if has_status else "Commit to status updates until the issue is resolved."))
        out.append(Finding("support_period", "pass" if has_support else "fail",
                           "Support period published" if has_support else "No support period published",
                           ev("support") or "No page states how long products receive security updates.",
                           15 if has_support else 0, 15, LEGAL_REFS["support_period"],
                           "" if has_support else "Publish a support-period table per product with end dates."))
        out.append(Finding("support_end_date", "pass" if has_support_date else "fail",
                           "Support end date given" if has_support_date else "No support end date found",
                           ev("support_date") or "A support period needs an end date (month and year).",
                           10 if has_support_date else 0, 10, LEGAL_REFS["support_period"],
                           "" if has_support_date else "Give each product an end-of-support month and year."))
        if csaf_ok:
            out.append(Finding("advisories", "pass", "CSAF provider metadata published",
                               "/.well-known/csaf/provider-metadata.json exists.", 10, 10, LEGAL_REFS["advisories"]))
        elif has_advisories:
            out.append(Finding("advisories", "warn", "Advisories published, not machine-readable",
                               ev("advisories"), 5, 10, LEGAL_REFS["advisories"],
                               "Publish advisories as CSAF 2.0 with provider metadata."))
        else:
            out.append(Finding("advisories", "fail", "No security advisories found",
                               "No advisory page or CSAF metadata was found.", 0, 10, LEGAL_REFS["advisories"],
                               "Start an advisories page; publish fixed vulnerabilities with severity and remediation."))
        out.append(Finding("sbom", "pass" if has_sbom else "fail",
                           "SBOM availability mentioned" if has_sbom else "No SBOM information",
                           ev("sbom") or "Nothing public says whether an SBOM exists or where to get it.",
                           5 if has_sbom else 0, 5, LEGAL_REFS["sbom"],
                           "" if has_sbom else "Maintain a CycloneDX or SPDX SBOM per release; say how to request it."))
        out.append(Finding("declarations", "pass" if has_decl else "fail",
                           "Declarations published online" if has_decl else "No declarations found online",
                           ev("declarations") or "No statement of compliance or EU declaration of conformity was found.",
                           5 if has_decl else 0, 5, LEGAL_REFS["declarations"],
                           "" if has_decl else "Publish PSTI/AU statements of compliance and the EU DoC per product."))
        if has_safe_harbor:
            out.append(Finding("safe_harbor", "info", "Safe-harbour language present", ev("safe_harbor"), 0, 0))
        if mentions_cra or mentions_psti:
            laws = " and ".join(x for x, ok in (("the CRA", mentions_cra), ("PSTI", mentions_psti)) if ok)
            out.append(Finding("regulation_awareness", "info", f"Site mentions {laws}",
                               ev("cra") or ev("psti"), 0, 0))
        if st is not None and st.signed:
            out.append(Finding("security_txt_signed", "info", "security.txt is PGP-signed", "", 0, 0))
        return out


def _summary(findings: list[Finding]) -> str:
    by_id = {f.id: f for f in findings}
    parts = []
    vdp, channel = by_id["vdp"].status, by_id["reporting_channel"].status
    if vdp == "fail" and channel == "fail":
        parts.append("no public way to report a vulnerability was found")
    elif vdp == "fail" and channel == "unknown":
        parts.append("no disclosure policy was found on the pages read")
    elif vdp == "fail":
        parts.append("a security contact exists but no disclosure policy was found")
    if by_id["support_period"].status == "fail":
        parts.append("no support period is published")
    elif by_id["support_end_date"].status == "fail":
        parts.append("the support period has no end date")
    if by_id["security_txt_expiry"].status == "fail" and by_id["security_txt"].status != "fail":
        parts.append("security.txt has expired")
    if by_id["security_txt"].status == "unknown":
        parts.append("security.txt could not be checked")
    if not parts:
        return "The core public disclosures were found."
    text = "; ".join(parts)
    return text[0].upper() + text[1:] + "."
