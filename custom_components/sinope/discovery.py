"""Find a GT125 on the local network."""

from __future__ import annotations

import asyncio
from ipaddress import IPv4Interface

from homeassistant.components import network
from homeassistant.core import HomeAssistant

from .gt125 import ping

MIN_PREFIX = 23  # 510 addresses at most per network
PROBE_TIMEOUT = 1.5
PARALLEL_PROBES = 128


async def async_find_gateways(hass: HomeAssistant) -> list[str]:
    """Return the addresses that answer the GT125 ping."""
    hosts: set[str] = set()
    for adapter in await network.async_get_adapters(hass):
        if not adapter["enabled"]:
            continue
        for ip in adapter["ipv4"]:
            if ip["network_prefix"] >= MIN_PREFIX:
                interface = IPv4Interface(f"{ip['address']}/{ip['network_prefix']}")
                hosts.update(str(host) for host in interface.network.hosts())
                hosts.discard(ip["address"])

    limit = asyncio.Semaphore(PARALLEL_PROBES)

    async def probe(host: str) -> str | None:
        async with limit:
            try:
                async with asyncio.timeout(PROBE_TIMEOUT):
                    return host if await ping(host) else None
            except TimeoutError:
                return None

    results = await asyncio.gather(*(probe(host) for host in hosts))
    return sorted(host for host in results if host)
