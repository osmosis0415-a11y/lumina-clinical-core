"""Security boundary helpers for loopback-only local clinical services."""
from __future__ import annotations

from urllib.parse import urlparse

LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})

STRICT_CSP = (
    "default-src 'none'; "
    "script-src 'unsafe-inline'; "
    "style-src 'unsafe-inline'; "
    "img-src 'self' data: blob:; "
    "connect-src 'self'; "
    "form-action 'self'; "
    "frame-ancestors 'none'; "
    "base-uri 'none'"
)


def ensure_loopback_host(host: str) -> str:
    """Refuse any non-loopback bind host so local clinical data is never exposed on LAN/WAN."""
    if not isinstance(host, str) or host.strip().lower() not in LOOPBACK_HOSTS:
        raise ValueError(f"Non-loopback host refused: {host!r}. Only 127.0.0.1, localhost, or ::1 allowed.")
    return host.strip().lower()


def ensure_loopback_url(url: str) -> str:
    """Validate that an HTTP URL strictly targets a local loopback address."""
    if not isinstance(url, str) or not url.strip():
        raise ValueError("URL required")
    parsed = urlparse(url.strip())
    if parsed.scheme not in {"http", "https"}:
        raise ValueError("Only http/https loopback URLs are allowed")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("Embedded credentials in URL are refused")
    hostname = (parsed.hostname or "").lower()
    if hostname not in LOOPBACK_HOSTS:
        raise ValueError(f"External host refused: {hostname!r}. Offline loopback-only policy enforced.")
    return url.strip().rstrip("/")


def is_allowed_origin(origin: str | None, server_port: int) -> bool:
    """CSRF protection: allow absent Origin (CLI/API client) or exact loopback origin."""
    if origin is None or origin == "":
        return True
    parsed = urlparse(origin)
    if parsed.scheme != "http":
        return False
    hostname = (parsed.hostname or "").lower()
    if hostname not in LOOPBACK_HOSTS:
        return False
    port = parsed.port or 80
    return port == server_port


def build_security_headers(content_type: str) -> dict[str, str]:
    """Return defensive HTTP headers blocking external exfiltration, framing, and caching."""
    return {
        "Content-Type": content_type,
        "Content-Security-Policy": STRICT_CSP,
        "X-Content-Type-Options": "nosniff",
        "X-Frame-Options": "DENY",
        "Referrer-Policy": "no-referrer",
        "Cache-Control": "no-store, max-age=0",
        "Pragma": "no-cache",
        "Permissions-Policy": "camera=(self), microphone=(), geolocation=()",
    }
