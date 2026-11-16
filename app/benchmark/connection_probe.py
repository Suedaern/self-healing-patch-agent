"""HTTP connection set-up measurement for the LLM endpoint (no generation, no model load).

FAZ 7B showed that client-measured LLM latency exceeded Ollama's own ``total_duration`` by an
almost constant ~2.04 s per call. On the experiment machine ``localhost`` resolves to ``::1``
first; a fresh connection then waits ~2 s before it falls back to IPv4 (``127.0.0.1``). This
module measures exactly that, with cheap ``GET /api/version`` requests:

* ``fresh``: a new client (new TCP connection) per request - what every LLM call paid with
  ``llm_connection: per_request``;
* ``reused``: one client, the connection set up by the first request and reused afterwards -
  what ``llm_connection: persistent`` pays per call.

Results are measurements of this machine at this moment, recorded next to the experiment; they
are never used to correct other measurements.
"""

from __future__ import annotations

import socket
import time
from collections.abc import Callable
from typing import Any
from urllib.parse import urlsplit

import httpx

from app.benchmark.stats import percentile
from app.llm.http_provider import build_http_client

ENDPOINT = "/api/version"


def _dist(values: list[float]) -> dict[str, float | int | None]:
    return {
        "n": len(values),
        "min": round(min(values), 1) if values else None,
        "median": round(m, 1) if (m := percentile(values, 50)) is not None else None,
        "max": round(max(values), 1) if values else None,
    }


def resolved_addresses(url: str) -> list[str]:
    """Addresses in the order the resolver returns them (what a client tries first)."""
    parts = urlsplit(url)
    if not parts.hostname:
        return []
    try:
        infos = socket.getaddrinfo(parts.hostname, parts.port or 80, proto=socket.IPPROTO_TCP)
    except OSError:
        return []
    seen: list[str] = []
    for info in infos:
        address = str(info[4][0])
        if address not in seen:
            seen.append(address)
    return seen


def probe_connection(
    base_url: str,
    *,
    samples: int = 5,
    timeout_seconds: float = 10.0,
    transport_factory: Callable[[], httpx.BaseTransport] | None = None,
    clock: Callable[[], float] = time.perf_counter,
) -> dict[str, Any]:
    errors: list[str] = []

    def timed(client: httpx.Client) -> float | None:
        started = clock()
        try:
            response = client.get(ENDPOINT)
        except httpx.HTTPError as exc:
            errors.append(type(exc).__name__)
            return None
        elapsed = (clock() - started) * 1000
        if response.status_code != 200:
            errors.append(f"HTTP {response.status_code}")
            return None
        return elapsed

    def client() -> httpx.Client:
        transport = transport_factory() if transport_factory else None
        return build_http_client(base_url, timeout_seconds, transport=transport)

    fresh: list[float] = []
    for _ in range(samples):
        with client() as one:
            if (value := timed(one)) is not None:
                fresh.append(value)
    first: float | None = None
    reused: list[float] = []
    with client() as shared:
        first = timed(shared)
        for _ in range(samples):
            if (value := timed(shared)) is not None:
                reused.append(value)
    return {
        "url": base_url,
        "endpoint": ENDPOINT,
        "resolved_addresses": resolved_addresses(base_url),
        "fresh_connection_ms": _dist(fresh),
        "reused_first_request_ms": round(first, 1) if first is not None else None,
        "reused_connection_ms": _dist(reused),
        "errors": errors,
    }
