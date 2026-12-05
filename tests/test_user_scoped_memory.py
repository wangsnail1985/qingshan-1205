"""User-scoped memory: per-turn service routing and fail-closed behaviour.

These tests exercise the isolation contract without a graph or an LLM:

* recall and capture go to the *speaking user's* store only;
* a turn without a resolvable user gets no memory at all;
* the memory tools read the same store the middleware bound for that turn.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage

from octop_harness.builtin.tools.memory_tools import build_memory_tools
from octop_harness.middleware.memory import MemoryMiddleware, current_memory_service


@dataclass
class StubService:
    name: str
    calls: list[tuple[str, Any]] = field(default_factory=list)

    def recall(self, query: str, **kwargs: Any) -> Any:
        self.calls.append(("recall", query))
        return SimpleNamespace(rendered=f"recall:{self.name}")

    def capture_turn(self, **kwargs: Any) -> None:
        self.calls.append(("capture", kwargs.get("user_id")))

    def search(self, query: str, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(("search", query))
        return {"hits": [{"path": f"atom/{self.name}.md", "layer": "atom", "snippet": self.name}]}

    def get(self, path: str, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(("get", path))
        return {"content": f"content:{self.name}"}

    def save(self, content: str, **kwargs: Any) -> None:
        self.calls.append(("save", content))


@dataclass
class Runtime:
    configurable: dict[str, Any]


def _middleware(resolver) -> MemoryMiddleware:
    return MemoryMiddleware(
        service=None,
        service_resolver=resolver,
        jsonl_enabled=False,
        recall_inject_enabled=True,
        capture_enabled=True,
        extract_idle_seconds=0.0,
        extract_interval_seconds=0.0,
        maintenance_interval_seconds=0.0,
    )


def _turn(mw: MemoryMiddleware, user: str | None, thread_id: str = "t1") -> Runtime:
    """Run one turn for *user* and return the runtime used."""
    configurable: dict[str, Any] = {"thread_id": thread_id, "session_id": thread_id}
    if user is not None:
        configurable["user"] = user
    runtime = Runtime(configurable)
    mw.before_model({"messages": [HumanMessage("hello")]}, runtime)
    mw.after_model(
        {"messages": [HumanMessage("hello"), AIMessage("hi there")]},
        runtime,
    )
    return runtime


def test_recall_and_capture_route_to_speaking_user() -> None:
    alice, bob = StubService("alice"), StubService("bob")
    services = {"1": alice, "2": bob}
    mw = _middleware(lambda uid: services.get(uid))

    _turn(mw, "1", thread_id="ta")
    _turn(mw, "2", thread_id="tb")

    assert ("recall", "hello") in alice.calls
    assert ("capture", "1") in alice.calls
    assert ("recall", "hello") in bob.calls
    assert ("capture", "2") in bob.calls
    # No cross-contamination: each store only saw its own user.
    assert all(call[1] != "2" for call in alice.calls if call[0] == "capture")
    assert all(call[1] != "1" for call in bob.calls if call[0] == "capture")


def test_missing_user_disables_memory_for_the_turn() -> None:
    alice = StubService("alice")
    mw = _middleware(lambda uid: alice if uid == "1" else None)

    _turn(mw, None, thread_id="tn")

    assert alice.calls == []
    assert current_memory_service() is None


def test_tools_follow_the_turn_service() -> None:
    alice, bob = StubService("alice"), StubService("bob")
    resolver = lambda uid: {"1": alice, "2": bob}.get(uid)  # noqa: E731

    # The middleware binds the ContextVar; tools read it at call time.
    mw = _middleware(resolver)
    _turn(mw, "1", thread_id="ta")

    tools = {
        tool.name: tool
        for tool in build_memory_tools(None, resolve_service=resolver)
    }
    assert set(tools) == {"memory_search", "memory_get", "memory_save"}

    # Tools resolve the speaking user from the live graph run config.
    turn_cfg = {"configurable": {"thread_id": "ta", "session_id": "ta", "user": "1"}}
    assert "alice" in tools["memory_search"].invoke(
        {"query": "hello"}, config=turn_cfg
    )
    assert "content:alice" == tools["memory_get"].invoke(
        {"path": "atom/alice.md"}, config=turn_cfg
    )
    tools["memory_save"].invoke({"content": "likes tea"}, config=turn_cfg)
    assert ("save", "likes tea") in alice.calls
    assert bob.calls == []


def test_tools_degrade_when_no_service_is_bound() -> None:
    tools = {tool.name: tool for tool in build_memory_tools(None, resolve_service=lambda uid: None)}
    assert "memory_unavailable" in tools["memory_search"].invoke({"query": "x"})
    assert "unavailable" in tools["memory_get"].invoke({"path": "atom/x.md"})
    assert "unavailable" in tools["memory_save"].invoke({"content": "y"})


def test_agent_scope_keeps_the_single_bound_service() -> None:
    agent_svc = StubService("agent")
    mw = MemoryMiddleware(service=agent_svc, jsonl_enabled=False, extract_idle_seconds=0.0)

    _turn(mw, "ignored", thread_id="ta")

    assert ("recall", "hello") in agent_svc.calls
    assert ("capture", "ignored") in agent_svc.calls


def test_capture_writes_are_serialized_per_service() -> None:
    """Two experts capturing into one account store must not write concurrently."""
    import threading

    active = 0
    max_active = 0
    guard = threading.Lock()

    class SlowService(StubService):
        def capture_turn(self, **kwargs: Any) -> None:
            nonlocal active, max_active
            with guard:
                active += 1
                max_active = max(max_active, active)
            time.sleep(0.05)
            with guard:
                active -= 1
            super().capture_turn(**kwargs)

    service = SlowService("alice")
    mw = MemoryMiddleware(
        service=service,
        jsonl_enabled=False,
        extract_idle_seconds=0.0,
        extract_interval_seconds=0.0,
    )
    runtime = Runtime({"thread_id": "t1", "session_id": "t1", "user": "1"})

    # Two turns racing on the same store (as two experts would).
    threads = [threading.Thread(target=_turn, args=(mw, "1", f"t{i}")) for i in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    # Capture runs on background workers; wait for them before asserting.
    drained = threading.Event()
    mw.shutdown(on_idle=drained.set)
    assert drained.wait(2), "background capture did not drain"

    assert max_active == 1, f"captures overlapped: {max_active}"
    assert len([c for c in service.calls if c[0] == "capture"]) == 2
