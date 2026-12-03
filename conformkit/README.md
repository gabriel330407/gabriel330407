# ConformKit (working name)

Security-disclosure compliance for makers of connected products, run by one person with automation.

- **Free check:** reads a maker's public web pages and reports what UK PSTI, Australia's Smart Device Rules and EU CRA Article 14 expect to find there: security.txt, a disclosure policy, acknowledgement times, support periods, advisories, SBOM information and declarations.
- **Document pack:** draft security.txt, disclosure policy, support-period table, UK and Australian statements of compliance, EU declaration of conformity, CRA Annex II user information, an Annex VII technical-file outline and an Article 14 playbook. Every draft is for review, and gaps are marked `TO COMPLETE`.
- **Monitoring:** checks a CycloneDX or SPDX SBOM against OSV.dev, CISA KEV and ENISA EUVD. Exploited matches are flagged first.
- **Article 14 cases:** 24-hour, 72-hour and final-report clocks; drafts for each report and the user notice; CSAF 2.0 VEX export.
- **Lead tooling:** scans and ranks a list of makers, then writes first-touch emails that follow each country's email law. It is **dry-run by default** and never writes to security contacts.

The business case, research, ranking and risks are in [`docs/`](docs/) (Hebrew). Sales material is in [`sales/`](sales/) (English).

> **Not legal advice, and not a certificate.** ConformKit produces drafts and checklists, each with its legal reference, for a person to review.

## Quick start

Requires Python 3.10 or newer. The core uses only the standard library.

```bash
cd conformkit
python3 -m conformkit demo                      # full flow, offline, on three fictional .example sites
python3 -m unittest discover -s tests          # 66 tests
python3 -m conformkit serve --port 8080         # web app: http://127.0.0.1:8080/
```

You can also install it as a command, kept editable so the `web/` folder is still found:

```bash
pip install -e .            # core
pip install -e ".[ai]"      # with the optional AI memos
conformkit --help
```

## Commands

| Command | What it does |
|---|---|
| `scan example.com [--json] [--html report.html]` | Outside-in check, at most about 16 GET requests. It honours robots.txt and does no vulnerability testing. |
| `classify --name "Baby monitor" --radio --markets EU,UK,AU` | Which rules apply, and the likely CRA class with its conformity route. |
| `pack data/sample_profile.json --out pack/` | Generates the document pack from a company profile. |
| `kev-update` | Downloads CISA's Known Exploited Vulnerabilities catalogue to `data/kev.json`. |
| `sbom data/sample_sbom.cdx.json [--check] [--euvd file]` | SBOM quality score. With `--check`, also looks up known vulnerabilities. |
| `case new\|show\|record\|drafts\|csaf case.json ...` | Article 14 case file: clocks, report drafts, CSAF VEX. |
| `leads data/sample_leads.csv --out scored.csv` | Scans and ranks a lead list. |
| `outreach scored.csv --sender data/sample_sender.json --report-base https://…/r` | **Dry run.** Writes `.eml` drafts to `outbox/` and sends nothing. |
| `memo scan.json` | AI remediation memo from a scan. Needs `[ai]` and an API key. |

## Web app

`serve` runs a small standard-library HTTP server with security headers, rate limits and an SQLite file.

| Route | Purpose |
|---|---|
| `GET /` | Landing page: the label-shaped free check, deadlines, free tools, pricing, sign-up. |
| `GET /app` | Workspace: company and product form → document pack (.zip); SBOM check. |
| `GET /r/<domain>` | Printable report for the latest scan. Sent with `X-Robots-Tag: noindex`. |
| `POST /api/scan`, `/api/classify`, `/api/pack`, `/api/sbom`, `/api/securitytxt`, `/api/securitytxt/validate` | The same functions as JSON APIs. |
| `POST /api/signup`, `/api/event`; `GET /api/stats` | Sign-ups (consent required) and funnel events. `/api/stats` needs `Authorization: Bearer $CONFORMKIT_ADMIN_TOKEN`. |

Environment variables:
- `CONFORMKIT_ADMIN_TOKEN`: protects `/api/stats`.
- `CONFORMKIT_TRUST_PROXY=1`: set this behind a reverse proxy, so rate limits use `X-Forwarded-For`.
- `CONFORMKIT_ACCESS_LOG=1`: turns on request logging.

Fonts: the pages name Libre Caslon Text and Inter but fall back to system fonts. The Content-Security-Policy allows fonts only from the site itself. If you want the named fonts, host them yourself rather than loading them from Google Fonts. That avoids sending visitor IP addresses to a third party, which matters under the GDPR.

## How the check stays honest

- "Not found" means "not found on the public pages checked". Manuals and packaging are invisible to the check, and every report says so.
- If the site cannot be read, the result is **not graded**. That covers network errors, HTTP 401, 403 and 429, server errors, home pages built only in JavaScript, and sites in a language other than English (the check reads English only for now). Every gap becomes "not checked", the lead tooling records a scan error, and no outreach or AI memo is produced. If only security.txt is blocked, that item shows as "could not be checked" rather than "missing".
- Each finding carries its evidence (URL and text snippet), its legal reference and its fix.

## Outreach safety (read before sending anything)

- `outreach` writes drafts only. `outreach.send()` refuses to send unless it is called with `confirm=True`, which only the owner should do, after approving the sender identity, the domain and the list.
- Addresses meant for vulnerability reports are never marketed to. That covers security.txt contacts and names such as `security@` and `psirt@`.
- Country rules are in `outreach.EMAIL_RULES`. Countries not in the table count as consent-required. Germany, Austria, Italy and several others need prior consent, so their leads are skipped. The table is in [`sales/email-rules-by-country.md`](sales/email-rules-by-country.md).
- Every message carries the sender's identity and postal address, where the data came from (GDPR Art. 14), a one-click unsubscribe (`List-Unsubscribe`), and a suppression check. There is also a daily cap, 30 by default.

## Optional AI (`conformkit/ai.py`)

- Writes remediation memos from scan findings, and triage notes for a vulnerability alert.
- Uses `claude-opus-5-5` through the Anthropic SDK, with **server-side fallbacks enabled** (`betas=["server-side-fallback-2026-07-01"]`, `fallbacks="default"`). If the primary model is overloaded, the API may answer with a fallback model. The code detects this from `usage.iterations` and reports it with the result.
- The model receives only structured findings: titles, details, fixes and legal references, with email addresses redacted. It never sees raw page HTML or evidence snippets.
- Refusals are checked before any content is read. Scans that could not read the site are refused locally.
- Credentials: run `ant auth login` on your machine, or set `ANTHROPIC_API_KEY`.

## Data sources

All free and public:
- [CISA KEV](https://www.cisa.gov/kev), with a GitHub mirror as fallback.
- [OSV.dev](https://osv.dev/), its `querybatch` API.
- [ENISA EUVD](https://www.enisa.europa.eu/topics/vulnerability-services), its exploited-vulnerabilities list.
- RFC 9116 for security.txt.
- CSAF 2.0 for VEX.

Check each source's terms before commercial use.

## Network note for this build

The build environment's proxy blocks most outbound hosts, so live scans and live OSV and KEV lookups could not be run here. Everything was tested offline: fictional `.example` sites, recorded OSV advisories and a real subset of the CISA KEV catalogue (in `tests/fixtures/`). Run live scans on a normal network.

## Layout

```
conformkit/  rules.py (legal references, penalties, conformity routes)  http.py (SSRF-safe fetcher, robots.txt)
             securitytxt.py  scanner.py  classifier.py  documents.py  sbom.py  vulns.py  article14.py
             leads.py  outreach.py  report_html.py  ai.py  store.py  server.py  demo.py  cli.py
web/         index.html (landing page)  app.html (workspace)
data/        sample profile, SBOM, leads and sender (all fictional)
tests/       66 unit and integration tests, with fixtures
docs/        business case in Hebrew: research, ranking, model, go-to-market, skeptic review, approvals
sales/       outreach sequence, email rules by country, sales playbook
```

No licence has been chosen yet. Until the owner picks one, all rights are reserved.
