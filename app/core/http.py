"""HTTP client helpers shared by all outbound integrations."""

from __future__ import annotations

import ssl
from functools import lru_cache

import httpx


@lru_cache(maxsize=1)
def shared_ssl_context() -> ssl.SSLContext:
    """Loading CA certificates is slow (notably on Windows); one verified context is shared
    by all clients. SSLContext objects are safe to share between connections/threads."""
    return httpx.create_ssl_context()
