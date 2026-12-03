"""Self-hosted web app: landing page, free scan, generators and the demand-test funnel.

Standard library only. Run with `python -m conformkit serve`. Put it behind
a TLS-terminating reverse proxy (Caddy, nginx) for production; set
CONFORMKIT_TRUST_PROXY=1 there so rate limits use X-Forwarded-For.
"""

from __future__ import annotations

import io
import json
import os
import re
import threading
import time
import zipfile
from collections import defaultdict, deque
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse

from . import __version__, securitytxt
from .classifier import classify
from .documents import build_pack
from .report_html import render
from .rules import DISCLAIMER
from .sbom import load as load_sbom, quality
from .scanner import Scanner, normalize_domain
from .store import Store

WEB_DIR = Path(__file__).resolve().parent.parent / "web"
MAX_BODY = 5 * 1024 * 1024
PLANS = {"free", "starter", "growth", "scale", "pack", "founding"}
CLIENT_EVENTS = {"pricing_viewed", "plan_clicked", "cta_clicked", "faq_opened"}
RE_EMAIL = re.compile(r"^[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}$", re.I)
SECURITY_HEADERS = {
    "Content-Security-Policy": "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' "
                               "'unsafe-inline'; img-src 'self' data:; connect-src 'self'; font-src 'self'; "
                               "frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
}


class RateLimiter:
    def __init__(self):
        self._hits: dict[tuple[str, str], deque] = defaultdict(deque)
        self._lock = threading.Lock()

    def allow(self, bucket: str, key: str, limit: int, window: float) -> bool:
        now = time.monotonic()
        with self._lock:
            hits = self._hits[(bucket, key)]
            while hits and now - hits[0] > window:
                hits.popleft()
            if len(hits) >= limit:
                return False
            hits.append(now)
            return True


class Reply:
    def __init__(self, status: int, body: bytes | str | dict | list, content_type: str | None = None,
                 headers: dict | None = None):
        if isinstance(body, (dict, list)):
            body, content_type = json.dumps(body, indent=2).encode(), content_type or "application/json"
        elif isinstance(body, str):
            body = body.encode("utf-8")
        self.status, self.body = status, body
        self.headers = {"Content-Type": content_type or "text/plain; charset=utf-8", **(headers or {})}


def _error(status: int, message: str) -> Reply:
    return Reply(status, {"error": message})


class App:
    def __init__(self, store: Store | None = None, scanner_factory=None, web_dir: Path | str = WEB_DIR,
                 public_url: str = "", admin_token: str | None = None, kev: dict | None = None,
                 osv=None, scan_limit: tuple[int, float] = (10, 3600.0), cache_hours: float = 24.0):
        self.store = store or Store()
        self.scanner_factory = scanner_factory or (lambda: Scanner())
        self.web_dir = Path(web_dir)
        self.public_url = public_url.rstrip("/")
        self.admin_token = admin_token
        self.kev = kev or {}
        self.osv = osv
        self.scan_limit = scan_limit
        self.cache_hours = cache_hours
        self.limiter = RateLimiter()

    # ------------------------------------------------------------ dispatch
    def handle(self, method: str, raw_path: str, headers: dict, body: bytes, client: str) -> Reply:
        path = urlparse(raw_path).path
        try:
            if method == "GET":
                if path in ("/", "/index.html"):
                    return self._static("index.html")
                if path in ("/app", "/app.html"):
                    return self._static("app.html")
                if path == "/healthz":
                    return Reply(200, {"ok": True, "version": __version__})
                if path.startswith("/r/"):
                    return self._report(unquote(path[3:]))
                if path.startswith("/api/scan/"):
                    scan = self.store.latest_scan(unquote(path[len("/api/scan/"):]).lower())
                    return Reply(200, scan) if scan else _error(404, "no scan for this domain yet")
                if path == "/api/stats":
                    return self._stats(headers)
                return _error(404, "not found")
            if method == "POST":
                if not self.limiter.allow("post", client, 120, 3600):
                    return _error(429, "too many requests; try again later")
                data = self._json(body)
                routes = {
                    "/api/scan": self._scan, "/api/classify": self._classify, "/api/pack": self._pack,
                    "/api/securitytxt": self._securitytxt, "/api/securitytxt/validate": self._validate,
                    "/api/sbom": self._sbom, "/api/signup": self._signup, "/api/event": self._event,
                }
                handler = routes.get(path)
                return handler(data, client) if handler else _error(404, "not found")
            return _error(405, "method not allowed")
        except ValueError as exc:
            return _error(400, str(exc))

    @staticmethod
    def _json(body: bytes) -> dict:
        if not body:
            return {}
        try:
            data = json.loads(body)
        except ValueError as exc:
            raise ValueError("request body must be JSON") from exc
        if not isinstance(data, dict):
            raise ValueError("request body must be a JSON object")
        return data

    def _static(self, name: str) -> Reply:
        file = self.web_dir / name
        if not file.is_file():
            return _error(404, f"{name} not found")
        return Reply(200, file.read_bytes(), "text/html; charset=utf-8")

    # -------------------------------------------------------------- routes
    def _scan(self, data: dict, client: str) -> Reply:
        domain = normalize_domain(str(data.get("domain", "")))
        cached = self.store.latest_scan(domain, max_age_hours=self.cache_hours)
        if cached and cached.get("conclusive", True) and not data.get("refresh"):
            self.store.log_event("scan_done", domain, {"cached": True})
            return Reply(200, {**cached, "report_url": self._report_url(domain), "cached": True})
        limit, window = self.scan_limit
        if not self.limiter.allow("scan", client, limit, window):
            return _error(429, f"scan limit reached ({limit} per hour); try again later")
        self.store.log_event("scan_started", domain)
        result = self.scanner_factory().scan(domain).to_dict()
        self.store.save_scan(result)
        self.store.log_event("scan_done", domain, {"score": result["score"]})
        return Reply(200, {**result, "report_url": self._report_url(domain), "cached": False})

    def _report_url(self, domain: str) -> str:
        return f"{self.public_url}/r/{domain}"

    def _report(self, domain: str) -> Reply:
        scan = self.store.latest_scan(domain.lower())
        if not scan:
            return _error(404, "no report for this domain yet; run a scan first")
        self.store.log_event("report_viewed", domain.lower())
        reply = Reply(200, render(scan, cta_url=f"{self.public_url}/app"), "text/html; charset=utf-8")
        reply.headers["X-Robots-Tag"] = "noindex, nofollow"  # reports about third parties stay out of search engines
        return reply

    def _classify(self, data: dict, client: str) -> Reply:
        product = data.get("product")
        if not isinstance(product, dict):
            raise ValueError("expected {'product': {...}}")
        result = classify(product)
        self.store.log_event("classify", str(product.get("name", ""))[:80])
        return Reply(200, result)

    def _pack(self, data: dict, client: str) -> Reply:
        if not self.limiter.allow("pack", client, 30, 3600):
            return _error(429, "too many document packs; try again later")
        profile = data.get("profile")
        if not isinstance(profile, dict):
            raise ValueError("expected {'profile': {'company': {...}, 'products': [...]}}")
        files = build_pack(profile)
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("README.txt", f"ConformKit document pack\n\n{DISCLAIMER}\n\nFiles:\n" +
                             "\n".join(f"- {name}" for name in sorted(files)) + "\n")
            for name, content in files.items():
                archive.writestr(name, content)
        company = (profile.get("company") or {}).get("website", "")
        self.store.log_event("pack_generated", str(company)[:120], {"files": len(files)})
        return Reply(200, buffer.getvalue(), "application/zip",
                     {"Content-Disposition": 'attachment; filename="conformkit-pack.zip"'})

    def _securitytxt(self, data: dict, client: str) -> Reply:
        contacts = [c for c in data.get("contacts", []) if isinstance(c, str) and c.strip()]
        if not contacts:
            raise ValueError("at least one contact is required")
        text = securitytxt.generate(
            contacts=[c.strip() for c in contacts][:5],
            policy=data.get("policy") or None,
            preferred_languages=[l.strip() for l in str(data.get("languages", "en")).split(",") if l.strip()],
            canonical=[data["canonical"]] if data.get("canonical") else None,
            encryption=[data["encryption"]] if data.get("encryption") else None,
        )
        return Reply(200, {"text": text, "validation": securitytxt.parse(text).to_dict()})

    def _validate(self, data: dict, client: str) -> Reply:
        text = str(data.get("text", ""))[:65536]
        return Reply(200, securitytxt.parse(text).to_dict())

    def _sbom(self, data: dict, client: str) -> Reply:
        raw = data.get("sbom")
        if raw is None:
            raise ValueError("expected {'sbom': <CycloneDX or SPDX JSON>}")
        sbom = load_sbom(raw)
        result = {"sbom": sbom.to_dict(), "quality": quality(sbom)}
        if data.get("check"):
            if self.osv is None:
                result["vuln_check_error"] = "vulnerability lookups are not enabled on this server"
            else:
                from .vulns import FeedError, match
                try:
                    result["vulnerabilities"] = match(sbom, self.osv, self.kev)
                except FeedError as exc:
                    result["vuln_check_error"] = str(exc)
        self.store.log_event("sbom_checked", sbom.name[:120], {"components": len(sbom.components)})
        return Reply(200, result)

    def _signup(self, data: dict, client: str) -> Reply:
        email = str(data.get("email", "")).strip()
        if not RE_EMAIL.match(email) or len(email) > 254:
            raise ValueError("a valid work email is required")
        plan = str(data.get("plan", "free")).lower()
        if plan not in PLANS:
            raise ValueError("unknown plan")
        if not data.get("consent"):
            raise ValueError("please tick the box to agree to be contacted about your sign-up")
        created = self.store.add_signup(email, str(data.get("company", ""))[:200], plan,
                                        str(data.get("source", "web"))[:100], consent=True)
        self.store.log_event("signup", email.split("@")[-1], {"plan": plan, "new": created})
        return Reply(200, {"ok": True, "new": created,
                           "message": "Thanks - you are on the list. No payment is taken at this stage."})

    def _event(self, data: dict, client: str) -> Reply:
        kind = str(data.get("kind", ""))
        if kind not in CLIENT_EVENTS:
            raise ValueError("unknown event")
        self.store.log_event(kind, str(data.get("ref", ""))[:120])
        return Reply(204, b"")

    def _stats(self, headers: dict) -> Reply:
        token = headers.get("authorization", "").removeprefix("Bearer ").strip()
        if not self.admin_token or token != self.admin_token:
            return _error(401, "admin token required")
        return Reply(200, {"funnel": self.store.funnel(), "signups": len(self.store.signups()),
                           "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds")})


def make_handler(app: App, trust_proxy: bool = False):
    class Handler(BaseHTTPRequestHandler):
        server_version = f"ConformKit/{__version__}"
        sys_version = ""

        def _client(self) -> str:
            if trust_proxy and self.headers.get("X-Forwarded-For"):
                return self.headers["X-Forwarded-For"].split(",")[0].strip()
            return self.client_address[0]

        def _send(self, reply: Reply) -> None:
            self.send_response(reply.status)
            for key, value in {**SECURITY_HEADERS, **reply.headers}.items():
                self.send_header(key, value)
            self.send_header("Content-Length", str(len(reply.body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(reply.body)

        def _dispatch(self, method: str) -> None:
            length = int(self.headers.get("Content-Length") or 0)
            if length > MAX_BODY:
                self._send(_error(413, "request too large"))
                return
            if method == "POST" and length and "json" not in (self.headers.get("Content-Type") or ""):
                self._send(_error(415, "send application/json"))
                return
            body = self.rfile.read(length) if length else b""
            headers = {k.lower(): v for k, v in self.headers.items()}
            self._send(app.handle(method, self.path, headers, body, self._client()))

        def do_GET(self):  # noqa: N802
            self._dispatch("GET")

        def do_HEAD(self):  # noqa: N802
            self._dispatch("GET")

        def do_POST(self):  # noqa: N802
            self._dispatch("POST")

        def log_message(self, fmt, *args):  # keep logs free of query strings and bodies
            if os.environ.get("CONFORMKIT_ACCESS_LOG"):
                super().log_message(fmt, *args)

    return Handler


def serve(app: App, host: str = "127.0.0.1", port: int = 8080, trust_proxy: bool = False) -> ThreadingHTTPServer:
    httpd = ThreadingHTTPServer((host, port), make_handler(app, trust_proxy))
    httpd.daemon_threads = True
    return httpd
