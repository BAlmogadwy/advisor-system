"""Where a web request comes from, in a form that limits can count.

``client_network_key`` is what a limit stores. It is a keyed hash, so the database
never holds a visitor's address.
"""

from __future__ import annotations

import hashlib
import hmac
import ipaddress

from django.conf import settings
from django.http import HttpRequest


def client_address(request: HttpRequest) -> str:
    """The address the server itself saw. A caller cannot choose it.

    Behind the proxy (``IP_FROM_XFF``) that is the last ``X-Forwarded-For`` entry,
    the one the proxy added; everything before it is text the caller sent.
    """

    if getattr(settings, "IP_FROM_XFF", False):
        forwarded = str(request.META.get("HTTP_X_FORWARDED_FOR", "") or "")
        if forwarded:
            return forwarded.split(",")[-1].strip()[:64]
    return (request.META.get("REMOTE_ADDR", "") or "")[:64]


def client_network_key(request: HttpRequest) -> str:
    """A keyed hash of the IPv4 address, or of the /64 around an IPv6 address.

    One home or phone owns a whole /64 and can pick a new address in it for every
    request, so counting single IPv6 addresses would limit nobody.
    """

    raw = client_address(request).strip()
    try:
        address = ipaddress.ip_address(raw)
        if isinstance(address, ipaddress.IPv6Address):
            network = (
                str(address.ipv4_mapped)
                if address.ipv4_mapped
                else str(ipaddress.ip_network((address.packed, 64), strict=False))
            )
        else:
            network = str(address)
    except ValueError:
        # Not an address. Count it anyway, so that it cannot be a way around a limit.
        network = raw.casefold() or "unknown"
    return hmac.new(
        settings.SECRET_KEY.encode("utf-8"),
        f"client-network\0{network}".encode(),
        hashlib.sha256,
    ).hexdigest()
