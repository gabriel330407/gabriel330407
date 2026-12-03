"""A small, polite and SSRF-guarded HTTP client built on the standard library.

The scanner only ever issues GET requests for public pages. Guards:
* only http/https, default ports, no credentials in URLs;
* the target must resolve to globally routable addresses (checked again at
  connect time when no proxy is in use, which defeats DNS rebinding);
* every redirect hop is re-validated, at most 5 hops;
* response bodies are capped; one request per host per `min_interval` seconds;
* robots.txt is honoured for everything outside /.well-known/.
"""

from __future__ import annotations

import functools
import http.client
import ipaddress
import socket
import ssl
import threading
import time
import urllib.error
import urllib.request
import urllib.robotparser
from dataclasses import dataclass, field
from urllib.parse import urljoin, urlparse

from . import __version__

DEFAULT_USER_AGENT = (
    f"ConformKit-ReadinessScanner/{__version__} "
    "(+https://conformkit.example/scanner; reads public pages only)"
)


class UnsafeURL(ValueError):
    """Raised when a URL points somewhere the scanner must not go."""


@dataclass
class Response:
    url: str
    final_url: str
    status: int  # 0 means the request failed before an HTTP status arrived
    headers: dict = field(default_factory=dict)
    body: bytes = b""
    error: str | None = None
    truncated: bool = False

    @property
    def ok(self) -> bool:
        return 200 <= self.status < 300

    @property
    def content_type(self) -> str:
        return self.headers.get("content-type", "").split(";")[0].strip().lower()

    @property
    def text(self) -> str:
        charset = "utf-8"
        ctype = self.headers.get("content-type", "")
        if "charset=" in ctype:
            charset = ctype.split("charset=")[-1].split(";")[0].strip().strip('"') or "utf-8"
        try:
            return self.body.decode(charset, errors="replace")
        except LookupError:
            return self.body.decode("utf-8", errors="replace")


# ---------------------------------------------------------------------------
# Address checks
# ---------------------------------------------------------------------------
def _ip_is_public(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        return _ip_is_public(ip.ipv4_mapped)
    return ip.is_global and not ip.is_multicast


def _resolve(host: str, port: int) -> list[str]:
    infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return sorted({info[4][0] for info in infos})


def validate_url(url: str, allow_private: bool = False, resolve: bool = True) -> None:
    """Raise UnsafeURL if `url` must not be fetched."""
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise UnsafeURL(f"scheme not allowed: {parsed.scheme!r}")
    if parsed.username or parsed.password:
        raise UnsafeURL("credentials in URL are not allowed")
    host = parsed.hostname
    if not host:
        raise UnsafeURL("missing host")
    if allow_private:
        return
    if parsed.port not in (None, 80, 443):
        raise UnsafeURL("only default ports are allowed")
    lowered = host.lower().rstrip(".")
    if lowered in ("localhost",) or lowered.endswith((".localhost", ".local", ".internal", ".lan", ".home.arpa")):
        raise UnsafeURL("local host names are not allowed")
    try:
        literal = ipaddress.ip_address(lowered.strip("[]"))
    except ValueError:
        literal = None
    if literal is not None:
        if not _ip_is_public(literal):
            raise UnsafeURL("private or reserved address")
        return
    if not resolve:
        return
    try:
        addresses = _resolve(lowered, parsed.port or (443 if parsed.scheme == "https" else 80))
    except socket.gaierror as exc:  # unresolvable: nothing to fetch
        raise UnsafeURL(f"cannot resolve host: {exc}") from exc
    for addr in addresses:
        if not _ip_is_public(ipaddress.ip_address(addr.split("%")[0])):
            raise UnsafeURL("host resolves to a private or reserved address")


def _guarded_create_connection(address, timeout=socket._GLOBAL_DEFAULT_TIMEOUT,
                               source_address=None, *, allow_private=False, **_ignored):
    host, port = address
    last_error: Exception | None = None
    for family, socktype, proto, _canon, sockaddr in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM):
        ip = ipaddress.ip_address(sockaddr[0].split("%")[0])
        if not allow_private and not _ip_is_public(ip):
            last_error = UnsafeURL("connection to a private or reserved address blocked")
            continue
        sock = socket.socket(family, socktype, proto)
        try:
            if timeout is not socket._GLOBAL_DEFAULT_TIMEOUT:
                sock.settimeout(timeout)
            if source_address:
                sock.bind(source_address)
            sock.connect(sockaddr)
            return sock
        except OSError as exc:
            last_error = exc
            sock.close()
    raise last_error or OSError("no address to connect to")


class _GuardedHTTPConnection(http.client.HTTPConnection):
    def __init__(self, *args, allow_private: bool = False, **kwargs):
        super().__init__(*args, **kwargs)
        self._create_connection = functools.partial(_guarded_create_connection, allow_private=allow_private)


class _GuardedHTTPSConnection(http.client.HTTPSConnection):
    def __init__(self, *args, allow_private: bool = False, **kwargs):
        super().__init__(*args, **kwargs)
        self._create_connection = functools.partial(_guarded_create_connection, allow_private=allow_private)


class _GuardedHTTPHandler(urllib.request.HTTPHandler):
    def __init__(self, allow_private: bool):
        super().__init__()
        self.allow_private = allow_private

    def http_open(self, req):
        return self.do_open(functools.partial(_GuardedHTTPConnection, allow_private=self.allow_private), req)


class _GuardedHTTPSHandler(urllib.request.HTTPSHandler):
    def __init__(self, allow_private: bool, context: ssl.SSLContext):
        super().__init__(context=context)
        self.allow_private = allow_private
        self._ctx = context

    def https_open(self, req):
        return self.do_open(functools.partial(_GuardedHTTPSConnection, allow_private=self.allow_private),
                            req, context=self._ctx)


class _ValidatingRedirectHandler(urllib.request.HTTPRedirectHandler):
    max_redirections = 5

    def __init__(self, allow_private: bool, resolve: bool):
        super().__init__()
        self.allow_private = allow_private
        self.resolve = resolve

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        validate_url(newurl, allow_private=self.allow_private, resolve=self.resolve)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


# ---------------------------------------------------------------------------
# Fetchers
# ---------------------------------------------------------------------------
class HttpFetcher:
    """Real network fetcher. Thread-safe."""

    def __init__(self, user_agent: str = DEFAULT_USER_AGENT, timeout: float = 10.0,
                 max_bytes: int = 512 * 1024, allow_private: bool = False,
                 min_interval: float = 0.5):
        self.user_agent = user_agent
        self.timeout = timeout
        self.max_bytes = max_bytes
        self.allow_private = allow_private
        self.min_interval = min_interval
        self._last_hit: dict[str, float] = {}
        self._lock = threading.Lock()
        self._ctx = ssl.create_default_context()

    def _pace(self, host: str) -> None:
        with self._lock:
            now = time.monotonic()
            wait = self._last_hit.get(host, 0.0) + self.min_interval - now
            self._last_hit[host] = max(now, now + wait)
        if wait > 0:
            time.sleep(wait)

    def _opener(self, url: str):
        host = urlparse(url).hostname or ""
        proxies = urllib.request.getproxies()
        proxied = bool(proxies.get(urlparse(url).scheme)) and not urllib.request.proxy_bypass(host)
        redirect = _ValidatingRedirectHandler(self.allow_private, resolve=not proxied)
        if proxied:
            # The proxy connects for us; validate the name up front (best effort).
            return urllib.request.build_opener(
                urllib.request.ProxyHandler(proxies),
                urllib.request.HTTPSHandler(context=self._ctx),
                redirect,
            ), proxied
        return urllib.request.build_opener(
            urllib.request.ProxyHandler({}),
            _GuardedHTTPHandler(self.allow_private),
            _GuardedHTTPSHandler(self.allow_private, self._ctx),
            redirect,
        ), proxied

    def get(self, url: str) -> Response:
        opener, proxied = self._opener(url)
        try:
            validate_url(url, allow_private=self.allow_private, resolve=not proxied)
        except UnsafeURL as exc:
            return Response(url=url, final_url=url, status=0, error=f"blocked: {exc}")
        self._pace(urlparse(url).hostname or "")
        request = urllib.request.Request(url, method="GET", headers={
            "User-Agent": self.user_agent,
            "Accept": "text/html,text/plain,application/json;q=0.9,*/*;q=0.5",
        })
        try:
            with opener.open(request, timeout=self.timeout) as resp:
                body = resp.read(self.max_bytes + 1)
                headers = {k.lower(): v for k, v in resp.headers.items()}
                return Response(url=url, final_url=resp.geturl(), status=resp.status, headers=headers,
                                body=body[: self.max_bytes], truncated=len(body) > self.max_bytes)
        except urllib.error.HTTPError as exc:
            headers = {k.lower(): v for k, v in (exc.headers or {}).items()}
            try:
                body = exc.read(self.max_bytes)
            except Exception:  # noqa: BLE001 - body of an error page is optional
                body = b""
            return Response(url=url, final_url=exc.geturl() or url, status=exc.code, headers=headers, body=body)
        except UnsafeURL as exc:
            return Response(url=url, final_url=url, status=0, error=f"blocked: {exc}")
        except (urllib.error.URLError, OSError, http.client.HTTPException, ValueError) as exc:
            reason = getattr(exc, "reason", exc)
            return Response(url=url, final_url=url, status=0, error=str(reason))


class StaticFetcher:
    """In-memory fetcher for tests and demos.

    routes: {url: (status, headers, body)}. A 3xx route with a 'location'
    header is followed (max 5 hops). Unknown URLs return `default_status`.
    """

    def __init__(self, routes: dict, default_status: int = 404):
        self.routes = routes
        self.default_status = default_status
        self.requested: list[str] = []

    def get(self, url: str) -> Response:
        current = url
        for _ in range(6):
            self.requested.append(current)
            status, headers, body = self.routes.get(current, (self.default_status, {}, b""))
            headers = {k.lower(): v for k, v in headers.items()}
            if isinstance(body, str):
                body = body.encode("utf-8")
            if status in (301, 302, 303, 307, 308) and "location" in headers:
                current = urljoin(current, headers["location"])
                continue
            return Response(url=url, final_url=current, status=status, headers=headers, body=body)
        return Response(url=url, final_url=current, status=0, error="too many redirects")


class RobotsCache:
    """robots.txt checks, cached per origin. /.well-known/ paths are always allowed
    because they exist to be read by machines (RFC 8615, RFC 9116)."""

    def __init__(self, fetcher, user_agent: str = DEFAULT_USER_AGENT):
        self.fetcher = fetcher
        self.user_agent = user_agent
        self._cache: dict[str, urllib.robotparser.RobotFileParser] = {}

    def allowed(self, url: str) -> bool:
        parsed = urlparse(url)
        if parsed.path.startswith("/.well-known/"):
            return True
        origin = f"{parsed.scheme}://{parsed.netloc}"
        parser = self._cache.get(origin)
        if parser is None:
            parser = urllib.robotparser.RobotFileParser()
            resp = self.fetcher.get(origin + "/robots.txt")
            if resp.status == 200:
                parser.parse(resp.text.splitlines())
            elif resp.status >= 500:
                parser.disallow_all = True
            else:  # 4xx or network failure: no rules
                parser.allow_all = True
            self._cache[origin] = parser
        return parser.can_fetch(self.user_agent, url)
