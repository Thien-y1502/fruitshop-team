"""Resolve client IPs only through explicitly trusted reverse proxies."""
from ipaddress import ip_address, ip_network

from django.conf import settings


def client_ip(request):
    if request is None:
        return None
    if getattr(request, "_verified_edge_proxy", False):
        raw_edge_ip = request.META.get("HTTP_X_EDGE_CLIENT_IP", "")
        if not isinstance(raw_edge_ip, str):
            return None
        try:
            return str(ip_address(raw_edge_ip.strip()))
        except (ValueError, TypeError):
            return None
    try:
        peer = ip_address(request.META.get("REMOTE_ADDR", ""))
    except (ValueError, TypeError):
        return None
    networks = [ip_network(value) for value in settings.TRUSTED_PROXY_CIDRS]
    if not any(peer in network for network in networks):
        return str(peer)

    # Walk from the server towards the client; stop at the first untrusted hop.
    # Azure Container Apps appends the address it observes on the right.
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "")
    if not isinstance(forwarded, str) or len(forwarded) > 4096:
        return None
    for value in reversed(forwarded.split(",")):
        try:
            peer = ip_address(value.strip())
        except ValueError:
            return None
        if not any(peer in network for network in networks):
            return str(peer)
    # Missing/ambiguous client information must not create a shared proxy bucket.
    return None
