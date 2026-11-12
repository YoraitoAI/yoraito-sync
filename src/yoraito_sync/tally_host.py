"""Where the daemon may send TallyPrime requests.

TallyPrime answers XML over plain HTTP on the PC it runs on, usually this one or
another PC in the same office. Whoever can call the daemon's API (the command
line, the window, an AI client through MCP) chooses the host when connecting,
so without a rule the daemon could be told to post requests to any server on
the internet and store whatever came back as a company's books. The rule:

* ``localhost`` and loopback addresses (127.0.0.0/8, ``::1``) are allowed;
* private-network addresses are allowed: 10.0.0.0/8, 172.16.0.0/12,
  192.168.0.0/16 and IPv6 unique local addresses ``fc00::/7``. Link-local
  addresses (169.254.0.0/16) are not: they include cloud metadata services;
* a host name (``ACCOUNTS-PC``, ``tally.office.lan``) is resolved, and allowed
  only when every address it resolves to is one of those. Requests then go to
  the resolved address, so a DNS answer cannot change between the check and
  the request. This happens when connecting and again before every sync;
* anything else needs the user to list it in ``tally_allowed_hosts`` in
  settings.json, for example a TallyPrime reached over a VPN on a public
  address. No API route sets ``tally_allowed_hosts``, so widening the rule
  always takes a deliberate edit by the user: in settings.json, or in the
  window's Settings dialog, which writes settings.json itself and then asks the
  daemon to read the file again (``POST /api/v1/settings/reload`` carries no
  values).
"""

from __future__ import annotations

import ipaddress
import socket
from collections.abc import Callable, Iterable

LOCAL_NETWORKS = tuple(ipaddress.ip_network(n) for n in (
    "127.0.0.0/8", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "::1/128", "fc00::/7",
))

Address = ipaddress.IPv4Address | ipaddress.IPv6Address


class TallyHostError(Exception):
    """The host cannot be used. ``code`` and ``status`` are what the daemon answers."""

    code = "tally_host_not_allowed"
    status = 400


class TallyHostRefused(TallyHostError):
    """The host is outside this computer and the private network, and not in ``tally_allowed_hosts``."""


class TallyHostUnknown(TallyHostError):
    """The host name does not resolve."""

    code = "tally_unavailable"
    status = 502


def _ip(text: str) -> Address | None:
    try:
        address = ipaddress.ip_address(text)
    except ValueError:
        return None
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped:
        return address.ipv4_mapped
    return address


def is_local(address: Address) -> bool:
    return any(address in network for network in LOCAL_NETWORKS if network.version == address.version)


def _for_url(address: Address) -> str:
    return f"[{address}]" if address.version == 6 else str(address)


def _refused(host: str) -> TallyHostRefused:
    return TallyHostRefused(
        f"{host!r} is not on this computer or the local network, so yoraito-sync will not send Tally requests to "
        "it. If TallyPrime really runs there, add the host to tally_allowed_hosts in yoraito-sync's settings.json.")


def address(host: str, allowed: Iterable[str] = (),
            resolve: Callable[..., list] | None = None) -> str:
    """The host to put in the Tally URL for ``host``, or raise :class:`TallyHostError`."""
    name = (host or "").strip()
    bare = name[1:-1] if name.startswith("[") and name.endswith("]") else name
    if not bare:
        raise TallyHostRefused("no Tally host given")
    ip = _ip(bare)
    if bare.lower() in {a.strip().strip("[]").lower() for a in allowed if a and a.strip()}:
        return _for_url(ip) if ip else bare
    if bare.lower() == "localhost":
        return "localhost"
    if ip is not None:
        if is_local(ip):
            return _for_url(ip)
        raise _refused(bare)
    try:
        found = (resolve or socket.getaddrinfo)(bare, None, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError) as exc:
        raise TallyHostUnknown(f"could not find {bare!r} on the network ({exc}); check the PC's name, or use its "
                               "IP address") from None
    addresses = [a for a in (_ip(str(info[4][0]).split("%")[0]) for info in found) if a is not None]
    if not addresses or not all(is_local(a) for a in addresses):
        raise _refused(bare)
    ipv4 = [a for a in addresses if a.version == 4]  # TallyPrime listens on IPv4; prefer it
    return _for_url((ipv4 or addresses)[0])
