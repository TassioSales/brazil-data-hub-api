"""Lightweight in-memory TTL cache for reference datasets and rate-limited endpoints."""

from __future__ import annotations

import asyncio
import time
from collections import OrderedDict
from typing import Any


class TTLCache:
    """Bounded in-memory cache storing values with per-key expiration timestamps."""

    def __init__(self, max_size: int = 256) -> None:
        self._max_size = max(1, max_size)
        self._store: OrderedDict[str, tuple[float, Any]] = OrderedDict()
        self._lock = asyncio.Lock()

    async def get(self, key: str) -> Any | None:
        """Return cached value if present and unexpired, else None."""
        now = time.monotonic()
        async with self._lock:
            entry = self._store.get(key)
            if entry is None:
                return None
            expires_at, value = entry
            if expires_at <= now:
                self._store.pop(key, None)
                return None
            self._store.move_to_end(key)
            return value

    async def set(self, key: str, value: Any, ttl_seconds: float) -> None:
        """Insert or update a cached item with the given TTL in seconds."""
        if ttl_seconds <= 0:
            return
        expires_at = time.monotonic() + ttl_seconds
        async with self._lock:
            if key in self._store:
                self._store.move_to_end(key)
            self._store[key] = (expires_at, value)
            while len(self._store) > self._max_size:
                self._store.popitem(last=False)

    async def clear(self) -> None:
        """Remove all entries from the cache."""
        async with self._lock:
            self._store.clear()
