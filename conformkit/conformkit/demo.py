"""Offline demo data: three fictional manufacturer sites on reserved .example domains.

Used by `python -m conformkit demo` and by the tests, so the product can be
shown working without network access. None of these companies exist.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from .http import StaticFetcher

HTML = "text/html; charset=utf-8"
TEXT = "text/plain; charset=utf-8"


def _page(title: str, body: str, links: str = "") -> str:
    return (f"<!DOCTYPE html><html><head><title>{title}</title></head><body><nav>{links}</nav>"
            f"<main>{body}</main><footer>(c) fictional demo company</footer></body></html>")


def routes(now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    future = (now + timedelta(days=300)).strftime("%Y-%m-%dT%H:%M:%SZ")
    r: dict = {}

    # 1. A well-prepared manufacturer -------------------------------------
    g = "https://good-devices.example"
    r[g + "/.well-known/security.txt"] = (200, {"content-type": TEXT}, (
        "Contact: mailto:security@good-devices.example\n"
        f"Expires: {future}\n"
        "Policy: https://good-devices.example/security/disclosure-policy\n"
        "Preferred-Languages: en, de\n"
        "Canonical: https://good-devices.example/.well-known/security.txt\n"
        "CSAF: https://good-devices.example/.well-known/csaf/provider-metadata.json\n"))
    r[g + "/robots.txt"] = (200, {"content-type": TEXT}, "User-agent: *\nDisallow: /admin\n")
    r[g + "/"] = (200, {"content-type": HTML}, _page(
        "Good Devices - smart home hubs",
        "<h1>Smart home hubs and cameras</h1><p>Shipping to the EU, UK and Australia.</p>",
        '<a href="/security">Security</a> <a href="/security/support-periods">Support periods</a> '
        '<a href="/security/advisories">Security advisories</a>'))
    r[g + "/security/disclosure-policy"] = (200, {"content-type": HTML}, _page(
        "Vulnerability disclosure policy",
        "<h1>Vulnerability disclosure policy</h1><p>To report a security vulnerability in any of our products, "
        "email security@good-devices.example or use our web form.</p><p>We will acknowledge your report within "
        "5 working days and provide status updates at least every 14 days until the issue is resolved.</p>"
        "<p>Safe harbour: we will not pursue legal action against good-faith research under this policy.</p>"
        "<p>This policy follows the UK PSTI regulations and the EU Cyber Resilience Act.</p>"))
    r[g + "/security"] = (301, {"location": "/security/disclosure-policy"}, "")
    r[g + "/security/support-periods"] = (200, {"content-type": HTML}, _page(
        "Support periods",
        "<h1>Security support periods</h1><table><tr><td>Hub X2</td><td>Security updates until December 2031"
        "</td></tr><tr><td>Cam C1</td><td>Security updates until June 2030</td></tr></table>"
        "<p>Statements of compliance and EU declarations of conformity are published per product.</p>"
        "<p>SBOMs in CycloneDX format are available to customers on request.</p>"))
    r[g + "/security/advisories"] = (200, {"content-type": HTML}, _page(
        "Security advisories",
        "<h1>Security advisories</h1><ul><li>GD-2026-01: CVE-2021-44228 not affected (VEX).</li></ul>"))
    r[g + "/.well-known/csaf/provider-metadata.json"] = (200, {"content-type": "application/json"},
                                                         '{"canonical_url": "https://good-devices.example/'
                                                         '.well-known/csaf/provider-metadata.json", '
                                                         '"role": "csaf_provider"}')

    # 2. Half-way there ---------------------------------------------------
    p = "https://partial-devices.example"
    r[p + "/.well-known/security.txt"] = (200, {"content-type": TEXT},
                                          "Contact: mailto:security@partial-devices.example\n"
                                          "Expires: 2025-01-01T00:00:00Z\n")
    r[p + "/robots.txt"] = (200, {"content-type": TEXT}, "User-agent: *\nDisallow: /private\n")
    r[p + "/"] = (200, {"content-type": HTML}, _page(
        "Partial Devices - smart plugs", "<h1>Smart plugs and bulbs</h1>",
        '<a href="/responsible-disclosure">Responsible disclosure</a> <a href="/private/security">x</a>'))
    r[p + "/responsible-disclosure"] = (200, {"content-type": HTML}, _page(
        "Responsible disclosure",
        "<h1>Responsible disclosure</h1><p>If you find a vulnerability, report it to "
        "security@partial-devices.example. We aim to fix issues quickly.</p>"
        "<p>Our products receive security updates for a minimum of three years after launch.</p>"))

    # 3. Nothing published; unknown paths serve the home page (soft 404) ---
    n = "https://nothing-devices.example"
    home = _page("Nothing Devices - baby monitors", "<h1>Baby monitors</h1><p>Buy now.</p>",
                 '<a href="/shop">Shop</a> <a href="/about">About</a>')
    r[n + "/"] = (200, {"content-type": HTML}, home)
    for path in ("/security", "/vulnerability-disclosure", "/vulnerability-disclosure-policy",
                 "/responsible-disclosure", "/psirt", "/product-security", "/security-advisories", "/trust",
                 "/security.txt"):
        r[n + path] = (200, {"content-type": HTML}, home)
    r[n + "/.well-known/security.txt"] = (200, {"content-type": HTML}, home)
    return r


def fetcher(now: datetime | None = None) -> StaticFetcher:
    return StaticFetcher(routes(now))


DOMAINS = ["good-devices.example", "partial-devices.example", "nothing-devices.example"]

PROFILE = {
    "company": {
        "legal_name": "Nothing Devices Ltd (fictional)",
        "trade_name": "Nothing Devices",
        "address": "1 Example Street, Example City, EX1 1EX, United Kingdom",
        "website": "https://nothing-devices.example",
        "security_email": "security@nothing-devices.example",
        "languages": ["en"],
        "ack_days": 5,
        "update_days": 14,
        "disclosure_days": 90,
        "signatory_name": "",
        "signatory_title": "",
        "place": "Example City",
    },
    "products": [
        {
            "name": "BabyCam B1",
            "model": "B1-2026",
            "type_batch": "B1-2026 batches from 2026-01",
            "description": "Wi-Fi baby monitor camera with companion app",
            "kind": "hardware",
            "connects": True,
            "radio": True,
            "consumer": True,
            "markets": ["EU", "UK", "AU"],
            "support_end": "2031-12",
            "update_mechanism": "automatic over-the-air updates, signed",
            "intended_purpose": "Remote audio and video monitoring of a sleeping child at home.",
        },
        {
            "name": "Nursery Hub",
            "model": "NH-1",
            "description": "Smart home hub and gateway for nursery sensors",
            "kind": "hardware",
            "connects": True,
            "radio": True,
            "consumer": True,
            "markets": ["EU", "UK"],
            "support_end": "2029-06",
            "update_mechanism": "automatic over-the-air updates",
        },
    ],
}
