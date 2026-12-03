"""Command line interface: python -m conformkit <command> ..."""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

from . import __version__


def _print(data) -> None:
    print(json.dumps(data, indent=2, default=str))


def _write_files(files: dict, out: Path) -> None:
    for name, content in files.items():
        target = out / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")


def cmd_scan(args) -> int:
    from .report_html import render
    from .scanner import Scanner
    result = Scanner().scan(args.domain)
    if args.html:
        Path(args.html).write_text(render(result.to_dict()), encoding="utf-8")
    if args.json:
        print(result.to_json())
    else:
        headline = f"{result.score}/100 (grade {result.grade})" if result.conclusive else "not graded"
        print(f"{result.domain}: {headline}\n{result.summary}\n")
        for f in result.findings:
            print(f"  [{f.status:7}] {f.title}" + (f" - {f.fix}" if f.status in ("fail", "warn") and f.fix else ""))
        if result.errors:
            print("\nProblems: " + "; ".join(result.errors))
    return 0


def cmd_classify(args) -> int:
    from .classifier import classify
    product = {
        "name": args.name, "description": args.description or "", "kind": args.kind,
        "markets": [m.strip().upper() for m in args.markets.split(",") if m.strip()],
        "consumer": not args.business, "radio": args.radio, "connects": not args.offline,
        "categories": [c for c in (args.category or []) if c],
    }
    result = classify(product)
    if args.json:
        _print(result)
    else:
        print(result["summary"])
        cra = result["eu_cra"]
        if cra.get("in_scope"):
            print(f"\nEU CRA class: {cra['cra_class']}")
            for route in cra["conformity_routes"]:
                print(f"  - {route}")
            for match in cra["matched_categories"]:
                print(f"  matched: {match['label']} ({match['matched']})")
        else:
            print(f"\nEU CRA: {cra.get('reason')}")
    return 0


def cmd_pack(args) -> int:
    from .documents import build_pack
    profile = json.loads(Path(args.profile).read_text(encoding="utf-8"))
    files = build_pack(profile)
    out = Path(args.out)
    _write_files(files, out)
    print(f"Wrote {len(files)} files to {out}/")
    for name in sorted(files):
        print(f"  {name}")
    return 0


def _load_kev(path: str | None) -> dict:
    from .vulns import load_kev
    if path and Path(path).is_file():
        return load_kev(Path(path).read_text(encoding="utf-8"))
    return {}


def cmd_sbom(args) -> int:
    from .sbom import load, quality
    sbom = load(Path(args.file).read_text(encoding="utf-8"))
    report = {"sbom": sbom.to_dict(), "quality": quality(sbom)}
    if args.check:
        from .vulns import FeedError, OsvClient, load_euvd_exploited, match
        euvd = load_euvd_exploited(Path(args.euvd).read_text(encoding="utf-8")) if args.euvd else {}
        try:
            report["vulnerabilities"] = match(sbom, OsvClient(), _load_kev(args.kev), euvd)
        except FeedError as exc:
            report["vuln_check_error"] = str(exc)
    if args.json:
        _print(report)
        return 0
    q = report["quality"]
    print(f"{sbom.format} {sbom.spec_version}: {sbom.name or '(unnamed)'} - {q['components']} components, "
          f"quality {q['score']}/100")
    for issue in q["issues"]:
        print(f"  - {issue}")
    if "vulnerabilities" in report:
        stats = report["vulnerabilities"]["stats"]
        print(f"\n{stats['alerts']} vulnerabilities, {stats['known_exploited']} on known-exploited lists "
              f"({stats['kev_entries_loaded']} KEV entries loaded)")
        for alert in report["vulnerabilities"]["alerts"][:20]:
            flag = "EXPLOITED " if alert["known_exploited"] else ""
            print(f"  {flag}{alert['vuln_id']} {','.join(alert['aliases'])} in {alert['component']} "
                  f"{alert['version']} [{alert['severity']}]")
    if "vuln_check_error" in report:
        print(f"\nVulnerability lookup failed: {report['vuln_check_error']}")
    return 0


def cmd_kev_update(args) -> int:
    from .vulns import KEV_URLS, fetch_kev, http_json
    index, url = fetch_kev()
    raw = http_json("GET", url)
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(raw), encoding="utf-8")
    print(f"Saved {len(index)} KEV entries from {url} to {args.out}")
    _ = KEV_URLS
    return 0


def _parse_products(values: list[str]) -> list[dict]:
    products = []
    for value in values:
        name, _, versions = value.partition(":")
        products.append({"name": name.strip(), "versions": [v.strip() for v in versions.split(",") if v.strip()]})
    return products


def cmd_case(args) -> int:
    from .article14 import Case, dumps
    path = Path(args.file)
    if args.action == "new":
        case = Case(id=args.id or f"CK-{datetime.now(timezone.utc):%Y%m%d%H%M}", kind=args.kind, title=args.title,
                    aware_at=args.aware_at or datetime.now(timezone.utc), products=_parse_products(args.product or []),
                    cve=args.cve or "", description=args.description or "",
                    member_states=[m.strip().upper() for m in (args.member_states or "").split(",") if m.strip()])
        path.write_text(dumps(case), encoding="utf-8")
        print(f"Created {path}")
    case = Case.from_dict(json.loads(path.read_text(encoding="utf-8")))
    if args.action == "record":
        case.record(args.step, args.at, args.note or "")
        path.write_text(dumps(case), encoding="utf-8")
    if args.action == "csaf":
        _print(case.to_csaf_vex(args.publisher, args.namespace))
        return 0
    if args.action == "drafts":
        for title, text in (("EARLY WARNING", case.early_warning()), ("NOTIFICATION", case.notification()),
                            ("FINAL REPORT", case.final_report()), ("USER NOTICE", case.user_notice())):
            print(f"===== {title} =====\n{text}")
        return 0
    print(f"{case.id}: {case.title}\nNext: {case.next_action()}")
    for item in case.deadlines():
        extra = f" ({item['hours_left']}h left)" if "hours_left" in item else ""
        print(f"  {item['label']:<28} due {item['due_at'] or item.get('note')}  [{item['status']}]{extra}")
    return 0


def cmd_leads(args) -> int:
    from .leads import read_csv, scan_leads, write_csv
    from .scanner import Scanner
    leads, problems = read_csv(Path(args.file).read_text(encoding="utf-8"))
    for problem in problems:
        print(f"skipped {problem}", file=sys.stderr)
    scanner = Scanner()
    ranked = scan_leads(leads, scanner, limit=args.limit,
                        on_progress=lambda i, l: print(f"[{i}] {l.domain}: {l.score} {l.scan_error}", file=sys.stderr))
    Path(args.out).write_text(write_csv(ranked), encoding="utf-8")
    print(f"Wrote {len(ranked)} leads to {args.out}")
    return 0


def _sender(path: str):
    from .outreach import Sender
    return Sender(**json.loads(Path(path).read_text(encoding="utf-8")))


def _read_scored(path: str):
    import csv
    from .leads import Lead
    leads = []
    with open(path, newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            row = {k: v for k, v in row.items() if k in Lead.__dataclass_fields__}
            row["gaps"] = [g for g in (row.get("gaps") or "").split(";") if g]
            row["score"] = int(row["score"]) if row.get("score") not in (None, "") else None
            row["priority"] = float(row.get("priority") or 0)
            leads.append(Lead(**row))
    return leads


def cmd_outreach(args) -> int:
    from .outreach import plan, write_outbox
    leads = _read_scored(args.file)
    sender = _sender(args.sender)
    base = args.report_base.rstrip("/")
    result = plan(leads, sender, lambda lead: f"{base}/{lead.domain}", daily_cap=args.cap)
    files = write_outbox(result["drafts"], sender, args.outbox)
    print(f"DRY RUN: wrote {len(files)} drafts to {args.outbox}/ - nothing was sent.")
    for skip in result["skipped"]:
        print(f"  skipped {skip['domain']}: {'; '.join(skip['reasons'])}")
    return 0


def cmd_serve(args) -> int:
    from .server import App, serve
    from .store import Store
    osv = None
    if args.vuln_lookups:
        from .vulns import OsvClient
        osv = OsvClient()
    app = App(store=Store(args.db), public_url=args.public_url, admin_token=os.environ.get("CONFORMKIT_ADMIN_TOKEN"),
              kev=_load_kev(args.kev), osv=osv)
    httpd = serve(app, args.host, args.port, trust_proxy=bool(os.environ.get("CONFORMKIT_TRUST_PROXY")))
    print(f"ConformKit {__version__} on http://{args.host}:{args.port}/ (Ctrl+C to stop)")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
    return 0


def cmd_memo(args) -> int:
    from .ai import AIError, remediation_memo
    scan = json.loads(Path(args.scan_json).read_text(encoding="utf-8"))
    try:
        result = remediation_memo(scan)
    except AIError as exc:
        print(f"AI memo unavailable: {exc}", file=sys.stderr)
        return 2
    print(result["text"])
    if result["fallback_used"]:
        print(f"\n(served by fallback model {result['model']})", file=sys.stderr)
    return 0


def cmd_demo(args) -> int:
    """Run the whole flow offline on fictional sites."""
    from . import demo
    from .classifier import classify
    from .documents import build_pack
    from .report_html import render
    from .scanner import Scanner
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    scanner = Scanner(fetcher=demo.fetcher())
    print("1) Outside-in scans (fictional sites, no network):")
    for domain in demo.DOMAINS:
        result = scanner.scan(domain)
        (out / f"report-{domain}.html").write_text(render(result.to_dict()), encoding="utf-8")
        print(f"   {domain:<26} {result.score:>3}/100 grade {result.grade}  gaps: {', '.join(result.gaps()) or '-'}")
    print("\n2) Product classification:")
    for product in demo.PROFILE["products"]:
        print(f"   {product['name']}: {classify(product)['summary']}")
    files = build_pack(demo.PROFILE)
    _write_files(files, out / "pack")
    print(f"\n3) Document pack: {len(files)} files in {out / 'pack'}/")
    print(f"\nHTML reports written to {out}/")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="conformkit", description="Cyber-disclosure compliance autopilot for "
                                     "connected-product makers (EU CRA, UK PSTI, Australia).")
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("scan", help="outside-in readiness scan of a manufacturer's domain")
    p.add_argument("domain")
    p.add_argument("--json", action="store_true")
    p.add_argument("--html", help="write an HTML report to this file")
    p.set_defaults(func=cmd_scan)

    p = sub.add_parser("classify", help="which regimes apply, and the CRA class")
    p.add_argument("--name", required=True)
    p.add_argument("--description")
    p.add_argument("--kind", default="hardware", choices=["hardware", "software", "component"])
    p.add_argument("--markets", default="EU,UK,AU")
    p.add_argument("--business", action="store_true", help="sold to businesses only")
    p.add_argument("--radio", action="store_true")
    p.add_argument("--offline", action="store_true", help="no data connection at all")
    p.add_argument("--category", action="append", help="force a CRA category id (repeatable)")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_classify)

    p = sub.add_parser("pack", help="generate the document pack from a company profile JSON")
    p.add_argument("profile")
    p.add_argument("--out", default="pack")
    p.set_defaults(func=cmd_pack)

    p = sub.add_parser("sbom", help="check an SBOM's quality and (with --check) known vulnerabilities")
    p.add_argument("file")
    p.add_argument("--check", action="store_true", help="query OSV.dev and match known-exploited lists")
    p.add_argument("--kev", default="data/kev.json", help="CISA KEV JSON (see kev-update)")
    p.add_argument("--euvd", help="ENISA EUVD exploited list JSON")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_sbom)

    p = sub.add_parser("kev-update", help="download CISA's Known Exploited Vulnerabilities catalog")
    p.add_argument("--out", default="data/kev.json")
    p.set_defaults(func=cmd_kev_update)

    p = sub.add_parser("case", help="CRA Article 14 case: clocks, drafts and CSAF VEX")
    p.add_argument("action", choices=["new", "show", "record", "drafts", "csaf"])
    p.add_argument("file")
    p.add_argument("--id")
    p.add_argument("--kind", default="vulnerability", choices=["vulnerability", "incident"])
    p.add_argument("--title", default="Untitled case")
    p.add_argument("--cve")
    p.add_argument("--description")
    p.add_argument("--product", action="append", help="name:version1,version2 (repeatable)")
    p.add_argument("--member-states", help="comma-separated, e.g. DE,FR,NL")
    p.add_argument("--aware-at", help="ISO time you became aware (default: now)")
    p.add_argument("--step", choices=["early_warning", "notification", "final_report", "users_informed",
                                      "measure_available"])
    p.add_argument("--at", help="ISO time the step happened (default: now)")
    p.add_argument("--note")
    p.add_argument("--publisher", default="Your Company")
    p.add_argument("--namespace", default="https://example.com")
    p.set_defaults(func=cmd_case)

    p = sub.add_parser("leads", help="scan and rank a lead CSV")
    p.add_argument("file")
    p.add_argument("--out", default="leads-scored.csv")
    p.add_argument("--limit", type=int)
    p.set_defaults(func=cmd_leads)

    p = sub.add_parser("outreach", help="DRY RUN: write compliant first-touch drafts as .eml files")
    p.add_argument("file", help="scored lead CSV from the leads command")
    p.add_argument("--sender", required=True, help="sender JSON (name, company, email, postal_address, ...)")
    p.add_argument("--report-base", required=True, help="public base URL of reports, e.g. https://x.com/r")
    p.add_argument("--outbox", default="outbox")
    p.add_argument("--cap", type=int, default=30)
    p.set_defaults(func=cmd_outreach)

    p = sub.add_parser("serve", help="run the web app")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8080)
    p.add_argument("--db", default="conformkit.db")
    p.add_argument("--public-url", default="")
    p.add_argument("--kev", default="data/kev.json")
    p.add_argument("--vuln-lookups", action="store_true", help="allow SBOM checks against OSV.dev")
    p.set_defaults(func=cmd_serve)

    p = sub.add_parser("memo", help="AI remediation memo from a scan JSON (needs conformkit[ai])")
    p.add_argument("scan_json")
    p.set_defaults(func=cmd_memo)

    p = sub.add_parser("demo", help="run the full flow offline on fictional sites")
    p.add_argument("--out", default="demo-output")
    p.set_defaults(func=cmd_demo)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except (ValueError, FileNotFoundError, PermissionError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
