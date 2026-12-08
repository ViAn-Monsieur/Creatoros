"""URL & SSRF security helpers for CreatorOS Tools."""

import ipaddress
import socket
from urllib.parse import urlparse


def validate_public_http_url(url: str) -> tuple[bool, str | None]:
    """Validate that a URL is http/https and does not resolve to private/loopback IPs (SSRF guard)."""
    try:
        parsed = urlparse((url or "").strip())
    except ValueError:
        return False, "Invalid URL syntax"

    if parsed.scheme not in ("http", "https"):
        return False, f"Unsupported URL scheme: '{parsed.scheme}'"

    hostname = parsed.hostname
    if not hostname:
        return False, "Missing hostname"

    lower_host = hostname.lower()
    if lower_host in ("localhost", "127.0.0.1", "::1", "0.0.0.0") or lower_host.endswith(".local"):
        return False, f"Blocked local/internal host: {hostname}"

    try:
        infos = socket.getaddrinfo(hostname, None)
    except socket.gaierror as exc:
        return False, f"DNS resolution failed for {hostname}: {exc}"

    for info in infos:
        ip_str = info[4][0]
        try:
            ip_obj = ipaddress.ip_address(ip_str)
        except ValueError:
            continue
        if (
            ip_obj.is_private
            or ip_obj.is_loopback
            or ip_obj.is_link_local
            or ip_obj.is_multicast
            or ip_obj.is_reserved
            or ip_obj.is_unspecified
        ):
            return False, f"Blocked non-public IP {ip_str} for host {hostname}"

    return True, None
