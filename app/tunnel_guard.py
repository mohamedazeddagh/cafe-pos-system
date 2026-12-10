"""Public-tunnel guard: expose ONLY the client QR menu to the internet.

A Cloudflare Tunnel (quick or named) forwards to the whole backend on
127.0.0.1:8000, so without this guard anyone with the public URL could
reach the caisse, waiter app and admin APIs. Requests arriving through
Cloudflare carry headers a direct LAN request does not
(``cf-connecting-ip`` / ``cf-ray``, or a public ``x-forwarded-host``);
those requests may only use the client QR menu surface:

- ``GET /menu?table=N``   (the client menu page; plain ``/menu`` is the
  authenticated menu API and stays blocked)
- ``/client/*``           (menu data, ordering, status polling, QR svg)
- ``GET /static/*``       (menu page CSS/JS/icons)
- ``GET /uploads/*``      (product photos)

Everything else (caisse, serveur, auth, orders, reports, system...)
returns 403. LAN requests (no Cloudflare headers, or a forwarded host
that is a private/LAN address) are unaffected. A LAN client spoofing
Cloudflare headers only restricts itself, and a tunnel client cannot
strip the headers Cloudflare adds, so detection is safe.
"""
import ipaddress

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

_BLOCKED_DETAIL = "Accès public limité au menu client QR"


def _is_lan_host(host: str) -> bool:
    """True for localhost / private IPs / mDNS-style local names."""
    host = host.strip().lower().split(",")[0].strip()
    if host.startswith("["):  # [::1]:8000
        host = host[1:].split("]")[0]
    elif host.count(":") == 1:  # name:port or ipv4:port
        host = host.split(":")[0]
    if host in ("localhost", "") or host.endswith(".local"):
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return "." not in host  # bare intranet name, e.g. "caisse-pc"
    return ip.is_private or ip.is_loopback or ip.is_link_local


def is_tunnel_request(headers) -> bool:
    """True when the request arrived via Cloudflare Tunnel / a public
    reverse proxy rather than directly from the café LAN."""
    if headers.get("cf-connecting-ip") or headers.get("cf-ray"):
        return True
    forwarded_host = headers.get("x-forwarded-host")
    return bool(forwarded_host) and not _is_lan_host(forwarded_host)


def is_public_path(method: str, path: str, query_string: str = "") -> bool:
    """Paths a tunnel (internet) request is allowed to use."""
    if path.startswith("/client/"):
        return True
    if method in ("GET", "HEAD"):
        if path == "/menu" and "table=" in query_string:
            return True
        if path.startswith(("/static/", "/uploads/")):
            return True
    return False


class TunnelGuardMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        if is_tunnel_request(request.headers) and not is_public_path(
                request.method, request.url.path, request.url.query):
            return JSONResponse(
                status_code=403, content={"detail": _BLOCKED_DETAIL})
        return await call_next(request)
