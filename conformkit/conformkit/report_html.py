"""Render a scan result as a standalone, printable HTML report (no external assets)."""

from __future__ import annotations

from html import escape

from .rules import DISCLAIMER

STATUS_LABEL = {"pass": "Pass", "warn": "Partial", "fail": "Gap", "info": "Note", "unknown": "Not checked"}
CSS = """
:root{--bg:#fff;--ink:#14161a;--muted:#555b63;--panel:#f6f7f8;--line:#d5d8dc;--accent:#0b5d63;--ok:#0b5d63;--warn:#8a5a00}
@media (prefers-color-scheme:dark){:root{--bg:#0d1416;--ink:#e6ecee;--muted:#9fb0b4;--panel:#121c1f;--line:#263236;--accent:#5cb8bf;--ok:#5cb8bf;--warn:#e0b04a}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.55 system-ui,-apple-system,"Segoe UI",sans-serif}
h1,.score b,.grade{font-family:Georgia,"Times New Roman",serif}
main{max-width:920px;margin:0 auto;padding:40px 20px 64px}
.eyebrow{font-size:13px;letter-spacing:.08em;text-transform:uppercase;color:var(--muted)}
h1{font-size:34px;line-height:1.15;margin:6px 0 4px;text-wrap:balance}
.score{display:flex;gap:28px;align-items:flex-end;margin:24px 0;padding:24px;background:var(--panel);border:1px solid var(--line)}
.score b{font-size:64px;line-height:1;font-variant-numeric:tabular-nums}.score .grade{font-size:28px;font-weight:700;color:var(--accent)}
.summary{margin:0;color:var(--ink)}
table{width:100%;border-collapse:collapse;background:var(--panel);border:1px solid var(--line)}
th,td{text-align:left;vertical-align:top;padding:12px 14px;border-bottom:1px solid var(--line);font-size:14.5px}
th{font-size:12px;letter-spacing:.06em;text-transform:uppercase;color:var(--muted);font-weight:600}
.st{font-weight:700;white-space:nowrap}.st.fail{color:var(--ink);text-decoration:underline 2px}.st.warn{color:var(--warn)}.st.pass{color:var(--ok)}.st.info,.st.unknown{color:var(--muted)}
.fix{margin-top:6px}.legal,.ev{color:var(--muted);font-size:13px;margin-top:6px;overflow-wrap:anywhere}
h2{font-size:20px;margin:36px 0 12px}ul{padding-left:20px}li{overflow-wrap:anywhere}
.note{font-size:13.5px;color:var(--muted);border-left:3px solid var(--accent);padding:4px 0 4px 12px;margin-top:28px}
.cta{margin-top:28px;padding:20px 24px;background:var(--ink);color:var(--bg)}.cta a{color:var(--bg);font-weight:700}
@media print{body{background:#fff}.cta{display:none}}
"""


def render(scan: dict, cta_url: str | None = None, generated_by: str = "ConformKit") -> str:
    findings = [f for f in scan.get("findings", []) if f.get("max_points")]
    notes = [f for f in scan.get("findings", []) if not f.get("max_points")]
    rows = []
    for f in findings:
        status = f.get("status", "info")
        legal = "; ".join(f.get("legal", []))
        rows.append(
            "<tr>"
            f"<td class=\"st {escape(status)}\">{escape(STATUS_LABEL.get(status, status))}</td>"
            f"<td><strong>{escape(f.get('title', ''))}</strong><div>{escape(f.get('detail', ''))}</div>"
            + (f"<div class=\"fix\"><strong>Fix:</strong> {escape(f['fix'])}</div>" if f.get("fix") and status != "pass" else "")
            + (f"<div class=\"ev\">Evidence: {escape(f['evidence'])}</div>" if f.get("evidence") else "")
            + (f"<div class=\"legal\">{escape(legal)}</div>" if legal else "")
            + "</td>"
            f"<td>{int(f.get('points', 0))}/{int(f.get('max_points', 0))}</td>"
            "</tr>"
        )
    note_items = "".join(f"<li><strong>{escape(n.get('title', ''))}</strong> {escape(n.get('detail', ''))}</li>"
                         for n in notes)
    pages = "".join(f"<li>{escape(p)}</li>" for p in scan.get("pages_checked", []))
    errors = "".join(f"<li>{escape(e)}</li>" for e in scan.get("errors", []))
    conclusive = scan.get("conclusive", True)
    cta = (f"<div class=\"cta\">Generate the missing documents for review: <a href=\"{escape(cta_url, quote=True)}\">"
           f"start the free pack</a></div>") if cta_url and conclusive else ""
    if conclusive:
        headline = (f"<div><b>{int(scan.get('score', 0))}</b>/100</div>"
                    f"<div class=\"grade\">Grade {escape(scan.get('grade', ''))}</div>")
    else:
        headline = "<div><b>&ndash;</b></div><div class=\"grade\">Not graded</div>"
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="color-scheme" content="light dark">
<title>Security disclosure readiness - {escape(scan.get('domain', ''))}</title>
<style>{CSS}</style></head>
<body><main>
<div class="eyebrow">Security disclosure readiness report</div>
<h1>{escape(scan.get('domain', ''))}</h1>
<div class="eyebrow">Checked {escape(scan.get('scanned_at', ''))} UTC by {escape(generated_by)}</div>
<div class="score">{headline}
<p class="summary">{escape(scan.get('summary', ''))}</p></div>
<table><thead><tr><th>Status</th><th>Check</th><th>Points</th></tr></thead><tbody>{''.join(rows)}</tbody></table>
{f'<h2>Notes</h2><ul>{note_items}</ul>' if note_items else ''}
<h2>Pages checked</h2><ul>{pages or '<li>None reachable</li>'}</ul>
{f'<h2>Problems during the check</h2><ul>{errors}</ul>' if errors else ''}
<p class="note">This check reads public web pages only. Documents shipped with products (manuals, packaging, in-app
text) are not visible to it, so "not found" means "not found on the pages checked", not proof of non-compliance.
{escape(DISCLAIMER)}</p>
{cta}
</main></body></html>
"""
