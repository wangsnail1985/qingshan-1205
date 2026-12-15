"""Dashboard memory cache must close handles it evicts or clears."""

from __future__ import annotations

import pytest

from octop.api.common import memory_client
from octop.api.common.memory_client import _MemoryCache


def test_memory_cache_closes_evicted_replaced_and_invalidated_handles(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    created: list[object] = []
    closed: list[object] = []

    class FakeMemory:
        def __init__(self, **_kwargs: object) -> None:
            created.append(self)

    class FakeBridge:
        def __init__(self, memory: object) -> None:
            self.memory = memory

    monkeypatch.setattr("octop_memory.core.Memory", FakeMemory)
    monkeypatch.setattr("octop_memory.adapters.bridge.handlers.Bridge", FakeBridge)
    monkeypatch.setattr(memory_client, "close_memory", closed.append)

    cache = _MemoryCache(max_size=2)
    cache.get_or_open("a", namespace="a", backend="sqlite", backend_config=None, fingerprint="1")
    cache.get_or_open("b", namespace="b", backend="sqlite", backend_config=None, fingerprint="1")
    cache.get_or_open("c", namespace="c", backend="sqlite", backend_config=None, fingerprint="1")

    assert closed == [created[0]], "LRU eviction must close the dropped store"

    # Reopening with a changed fingerprint replaces (and closes) the old handle.
    cache.get_or_open("c", namespace="c", backend="sqlite", backend_config=None, fingerprint="2")
    assert closed[-1] is created[2]

    cache.invalidate("b")
    assert closed[-1] is created[1]

    cache.get_or_open("d", namespace="d", backend="sqlite", backend_config=None, fingerprint="1")
    cache.invalidate()
    assert created[3] in closed and created[4] in closed
