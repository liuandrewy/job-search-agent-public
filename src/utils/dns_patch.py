"""DNS workaround for AT&T router DNS issues.

Some ISP DNS servers fail to resolve certain domains.
This module patches socket.getaddrinfo to use hardcoded IPs as fallback.
"""

import socket

# Fallback IPs from Google DNS (8.8.8.8)
DNS_FALLBACKS = {
    'supabase.co': '104.18.38.10',
    'api.lever.co': '44.253.170.209',
    'api.greenhouse.io': None,  # Usually works, but add if needed
}

_original_getaddrinfo = socket.getaddrinfo
_patched = False


def _patched_getaddrinfo(host, port, family=0, type=0, proto=0, flags=0):
    """Patched getaddrinfo that falls back to hardcoded IPs."""
    if isinstance(host, str):
        # Check if we have a fallback for this domain
        fallback_ip = None
        for domain, ip in DNS_FALLBACKS.items():
            if domain in host and ip:
                fallback_ip = ip
                break

        if fallback_ip:
            try:
                # Try original first
                return _original_getaddrinfo(host, port, family, type, proto, flags)
            except socket.gaierror:
                # Fall back to hardcoded IP
                if port is None:
                    port = 443
                return [(socket.AF_INET, socket.SOCK_STREAM, 6, '', (fallback_ip, port))]

    return _original_getaddrinfo(host, port, family, type, proto, flags)


def apply_dns_patch():
    """Apply the DNS patch if not already applied."""
    global _patched
    if not _patched:
        socket.getaddrinfo = _patched_getaddrinfo
        _patched = True
