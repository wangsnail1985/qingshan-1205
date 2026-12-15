"""User-scoped memory: per-turn service routing and fail-closed behaviour.

These tests exercise the isolation contract without a graph or an LLM:

* recall and capture go to the *speaking user's* store only;
* a turn without a resolvable user gets no memory at all;
* the memory tools read the same store the middleware bound for that turn;
* the per-user stores wired by ``MemoryRuntime`` get the same document review
  and maintenance an agent store gets.
"""

from __future__ import annotations

import contextlib
import functools
import logging
import sqlite3
import threading
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from langchain_core.messages import AIMessage, HumanMessage
from langgraph._internal._config import var_child_runnable_config

from octop_harness.builtin.tools.memory_tools import build_memory_tools
from octop_harness.config import HarnessAgentConfig
from octop_harness.memory.policy import effective_manual_document_policy
from octop_harness.memory.runtime import MemoryRuntime
from octop_harness.memory.scope import turn_memory_user
from octop_harness.middleware import memory as memory_mw
from octop_harness.middleware.memory import (
    MemoryMiddleware,
    current_memory_service,
    service_write_lock,
    store_identity,
)


@dataclass
class StubService:
    name: str
    calls: list[tuple[str, Any]] = field(default_factory=list)
    memory: Any = None

    def recall(self, query: str, **kwargs: Any) -> Any:
        self.calls.append(("recall", query))
        return SimpleNamespace(rendered=f"recall:{self.name}")

    def capture_turn(self, **kwargs: Any) -> None:
        self.calls.append(("capture", kwargs.get("user_id")))

    def extract(self, session_id: str, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(("extract", session_id))
        return {"candidates": 0, "promoted": 0}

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


def _overlapping_captures(services: list[StubService]) -> int:
    """Run one turn per service at once; return the most captures in flight together.

    Each service gets its own middleware, the way each expert runtime owns a
    ``MemoryMiddleware``.
    """
    active = 0
    max_active = 0
    guard = threading.Lock()

    def _timed(service: StubService, **kwargs: Any) -> None:
        nonlocal active, max_active
        with guard:
            active += 1
            max_active = max(max_active, active)
        time.sleep(0.05)
        with guard:
            active -= 1
        service.calls.append(("capture", kwargs.get("user_id")))

    for service in services:
        service.capture_turn = functools.partial(_timed, service)  # type: ignore[method-assign]
    middlewares = [
        MemoryMiddleware(service=service, jsonl_enabled=False, extract_idle_seconds=0.0, extract_interval_seconds=0.0)
        for service in services
    ]
    threads = [threading.Thread(target=_turn, args=(mw, "1", f"t{i}")) for i, mw in enumerate(middlewares)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    # Capture runs on background workers; wait for them before asserting.
    pending = len(middlewares)
    drained = threading.Event()

    def _done() -> None:
        nonlocal pending
        pending -= 1
        if pending == 0:
            drained.set()

    for mw in middlewares:
        mw.shutdown(on_idle=_done)
    assert drained.wait(5), "background capture did not drain"
    return max_active


@dataclass
class _Store:
    """Just enough of a ``Memory`` for ``store_identity``."""

    namespace: str
    backend: Any


def test_capture_writes_are_serialized_per_service() -> None:
    """Concurrent turns through one service must not write concurrently."""
    service = StubService("alice")
    assert _overlapping_captures([service, service]) == 1
    assert len([c for c in service.calls if c[0] == "capture"]) == 2


def test_capture_writes_are_serialized_per_store() -> None:
    """Two experts hold two services over one account store; they still queue."""
    store = _Store("user_1", SimpleNamespace(_db_path=Path("users/1/memory.sqlite")))
    experts = [StubService("alice", memory=store), StubService("alice", memory=store)]
    assert _overlapping_captures(experts) == 1
    assert service_write_lock(experts[0]) is service_write_lock(experts[1])


def test_store_identity_follows_backend_location() -> None:
    def sqlite_service(path: str) -> StubService:
        return StubService("s", memory=_Store("user_1", SimpleNamespace(_db_path=Path(path))))

    alice = sqlite_service("users/1/memory.sqlite")
    assert store_identity(alice) == store_identity(sqlite_service("users/1/memory.sqlite"))
    assert store_identity(alice) != store_identity(sqlite_service("users/2/memory.sqlite"))
    postgres = StubService("s", memory=_Store("user_1", SimpleNamespace(_dsn="postgresql://db")))
    assert store_identity(postgres) == ("SimpleNamespace", "postgresql://db", "user_1")
    assert store_identity(StubService("bare")) is None
    # A wrapper that cannot describe its store keeps a lock of its own.
    assert service_write_lock(StubService("bare")) is not service_write_lock(StubService("bare"))


def test_turn_memory_user_closes_for_fallback_identities() -> None:
    assert turn_memory_user({"user": "5"}) == "5"
    assert turn_memory_user({"user": " 7 "}) == "7"
    # A host that can tell the speaker is a fallback identity closes memory.
    assert turn_memory_user({"user": "5", "memory_user": None}) is None
    assert turn_memory_user({"user": "5", "memory_user": ""}) is None
    assert turn_memory_user({"user": "9", "memory_user": "12"}) == "12"
    # "No authenticated user" must never open a shared ``user_0`` store.
    assert turn_memory_user({"user": "0"}) is None
    assert turn_memory_user({}) is None


def test_middleware_and_tools_follow_memory_user() -> None:
    alice = StubService("alice")
    resolver = lambda uid: alice if uid == "1" else None  # noqa: E731
    mw = _middleware(resolver)
    # The expert owner stands in for an unmapped IM sender.
    _turn(mw, "owner", thread_id="ta")
    assert alice.calls == []

    tools = {tool.name: tool for tool in build_memory_tools(None, resolve_service=resolver)}
    closed = {"configurable": {"thread_id": "ta", "session_id": "ta", "user": "owner", "memory_user": None}}
    assert "memory_unavailable" in tools["memory_search"].invoke({"query": "x"}, config=closed)
    assert "unavailable" in tools["memory_save"].invoke({"content": "y"}, config=closed)
    assert "unavailable" in tools["memory_get"].invoke({"path": "atom/x.md"}, config={"configurable": {"user": "0"}})


def test_session_owner_is_forgotten_after_extraction() -> None:
    alice = StubService("alice")
    mw = _middleware(lambda uid: alice if uid == "1" else None)
    _turn(mw, "1", thread_id="ta")
    assert mw._session_users == {"ta": "1"}

    mw.end_session("ta", background=False)

    assert ("extract", "ta") in alice.calls
    assert mw._session_users == {}
    assert mw._session_threads == {}
    drained = threading.Event()
    mw.shutdown(on_idle=drained.set)
    assert drained.wait(5)

    # Agent scope never needs the mapping, so it never grows.
    agent_mw = MemoryMiddleware(service=StubService("agent"), jsonl_enabled=False, extract_idle_seconds=0.0)
    _turn(agent_mw, "ignored", thread_id="tb")
    assert agent_mw._session_users == {}
    agent_mw.shutdown()


def _user_runtime(tmp_path: Path) -> MemoryRuntime:
    config = HarnessAgentConfig(
        name="expert",
        workspace_dir=tmp_path,
        memory_scope="user",
        memory_user_store_dir=str(tmp_path / "users"),
        memory_aux_model_enabled=False,
        session_log_enabled=False,
    )
    return MemoryRuntime(config=config, workspace_path=tmp_path, model_factory=None)  # type: ignore[arg-type]


def _write_dossier(tmp_path: Path, user: str, name: str, text: str) -> None:
    folder = tmp_path / "users" / user
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_text(text, encoding="utf-8")


def test_manual_docs_resolver_reads_the_speaking_users_files(tmp_path: Path) -> None:
    runtime = _user_runtime(tmp_path)
    _write_dossier(tmp_path, "7", "USER.md", "call me qi")
    middleware = runtime.build_middleware()
    assert middleware is not None

    # The middleware hands the resolver the run's ``configurable``.
    assert middleware._manual_docs_resolver({"user": "7", "thread_id": "t1"}) == {"USER.md": "call me qi"}
    assert middleware._manual_docs_resolver({"user": "owner", "memory_user": None}) == {}
    runtime.close()


def test_maintenance_sweeps_every_user_store(monkeypatch) -> None:
    services = {"7": StubService("alice"), "9": StubService("bob")}
    mw = MemoryMiddleware(
        service=None,
        service_resolver=services.get,
        maintenance_services=lambda: list(services.values()),
        maintenance_interval_seconds=3600.0,
        maintenance_initial_delay_seconds=3600.0,
        jsonl_enabled=False,
    )
    assert mw._maintenance_timer is not None, "user stores need the periodic reclaim too"

    ticks: list[str] = []
    monkeypatch.setattr(
        MemoryMiddleware, "_run_maintenance_tick", lambda self, service: ticks.append(service.name)
    )
    mw._submit_maintenance()
    drained = threading.Event()
    mw.shutdown(on_idle=drained.set)
    assert drained.wait(5)

    assert sorted(ticks) == ["alice", "bob"]


def test_maintenance_tick_reclaims_a_real_user_store(tmp_path: Path, monkeypatch, caplog) -> None:
    from octop_memory.pipeline import lifecycle

    runtime = _user_runtime(tmp_path)
    service = runtime.service_for_user("7")
    assert service is not None
    service.save("likes tea")
    collected: list[Any] = []
    original_gc = lifecycle.run_gc
    monkeypatch.setattr(
        lifecycle, "run_gc", lambda memory: (collected.append(memory), original_gc(memory))[1]
    )

    with caplog.at_level(logging.WARNING):
        runtime.build_middleware()._run_maintenance_tick(service)

    assert collected == [service.memory]
    assert not [r for r in caplog.records if r.getMessage().startswith("memory.maintenance failed")]


@contextlib.contextmanager
def _graph_run(configurable: dict[str, Any]) -> Iterator[None]:
    """Make ``get_config()`` see a graph run, as a tool call inside one would."""
    token = var_child_runnable_config.set({"configurable": configurable})
    try:
        yield
    finally:
        var_child_runnable_config.reset(token)


def test_user_store_is_reviewed_after_save(tmp_path: Path, monkeypatch, caplog) -> None:
    runtime = _user_runtime(tmp_path)
    middleware = runtime.build_middleware()
    _write_dossier(tmp_path, "7", "USER.md", "call me qi")
    service = runtime.service_for_user("7")
    reviewed: list[Any] = []
    original = memory_mw._review_pending_manual_documents

    def _spy(target: Any) -> None:
        reviewed.append(target)
        original(target)

    monkeypatch.setattr(memory_mw, "_review_pending_manual_documents", _spy)
    with caplog.at_level(logging.WARNING), _graph_run({"user": "7"}):
        # ``memory_save`` runs inside the graph run, so the review it asks
        # for is bound to the calling user's store.
        service.save("likes tea")
        drained = threading.Event()
        middleware.shutdown(on_idle=drained.set)
        assert drained.wait(5), "saving did not schedule a review of the user's store"

    assert reviewed == [service]
    assert not [r for r in caplog.records if "memory.manual_review failed" in r.getMessage()]


def test_save_outside_a_speaker_context_schedules_nothing(tmp_path: Path, caplog) -> None:
    runtime = _user_runtime(tmp_path)
    middleware = runtime.build_middleware()
    service = runtime.service_for_user("7")
    # A dashboard-style save has no speaking user: never review somebody else's store.
    service.save("likes tea")
    drained = threading.Event()
    middleware.shutdown(on_idle=drained.set)
    assert drained.wait(5)
    assert middleware._manual_review_running is False


def _agent_runtime(tmp_path: Path) -> MemoryRuntime:
    config = HarnessAgentConfig(
        name="expert",
        workspace_dir=tmp_path,
        memory_aux_model_enabled=False,
        session_log_enabled=False,
    )
    return MemoryRuntime(config=config, workspace_path=tmp_path, model_factory=None)  # type: ignore[arg-type]


# octop-memory's capture policy drops very short turns, so these are long enough to be stored.
_TEXT = "Please remember that I prefer replies written in Simplified Chinese, with short bullet points and no emoji."
_REPLY = "Got it. From now on I will answer in Simplified Chinese using short bullet points without emoji."


def _long_turn(mw: MemoryMiddleware, thread_id: str) -> None:
    runtime = Runtime({"thread_id": thread_id, "session_id": thread_id, "user": "1"})
    mw.before_model({"messages": [HumanMessage(_TEXT)]}, runtime)
    mw.after_model({"messages": [HumanMessage(_TEXT), AIMessage(_REPLY)]}, runtime)


def test_agent_scope_still_captures_and_maintains_a_real_store(tmp_path: Path, caplog) -> None:
    """The shared plumbing (write lock, maintenance) must keep serving agent stores."""
    runtime = _agent_runtime(tmp_path)
    assert runtime.memory_scope == "agent"
    middleware = runtime.build_middleware()
    service = runtime.service
    assert service is not None

    with caplog.at_level(logging.WARNING):
        _long_turn(middleware, thread_id="ta")
        drained = threading.Event()
        middleware.shutdown(on_idle=drained.set)
        assert drained.wait(10), "capture did not finish"
        middleware._run_maintenance_tick(service)

    assert not [r for r in caplog.records if r.getMessage().startswith("MemoryMiddleware background")]
    assert not [r for r in caplog.records if r.getMessage().startswith("memory.maintenance failed")]
    assert service.memory.backend.count_stats()["raw_events"] == 2, "the turn was not captured into the agent store"


@pytest.mark.parametrize("scope", ["agent", "user"])
def test_rebuilding_the_middleware_reuses_the_running_instance(tmp_path: Path, scope: str) -> None:
    runtime = _user_runtime(tmp_path) if scope == "user" else _agent_runtime(tmp_path)
    first = runtime.build_middleware()
    assert first is not None
    # A recompile must not arm a second set of timers.
    assert runtime.build_middleware() is first


def test_zero_and_missing_users_open_no_store(tmp_path: Path) -> None:
    runtime = _user_runtime(tmp_path)
    assert runtime.service_for_user("0") is None
    assert runtime.service_for_user(None) is None
    assert runtime.service_for_user(" ") is None
    assert not (tmp_path / "users").exists()


def test_release_user_closes_the_store_for_good(tmp_path: Path) -> None:
    runtime = _user_runtime(tmp_path)
    service = runtime.service_for_user("7")
    assert service is not None
    assert runtime.service_for_user("7") is service
    other = runtime.service_for_user("9")
    assert other is not None
    store = tmp_path / "users" / "7" / "memory.sqlite"

    runtime.release_user("7")

    assert service.memory.backend._closed
    # The checkpointer owns a second connection; left open it keeps the file
    # locked on Windows when the account is deleted.
    with pytest.raises(sqlite3.ProgrammingError):
        service.memory._checkpointer.conn.execute("SELECT 1")
    store.unlink()
    assert runtime.maintenance_services() == [other]
    # The account is gone for good: a turn still running for it, or a late
    # extraction, must not create the store a second time.
    assert runtime.service_for_user("7") is None
    assert not store.exists()
    assert runtime.service_for_user("9") is other
    runtime.close()


def test_release_user_drops_the_sessions_of_the_account(tmp_path: Path) -> None:
    runtime = _user_runtime(tmp_path)
    runtime.service_for_user("7")
    runtime.service_for_user("9")
    middleware = runtime.build_middleware()
    assert middleware is not None
    middleware._session_users = {"s-alice": "7", "s-bob": "9"}
    middleware._session_threads = {"s-alice": {"t1"}, "s-bob": {"t2"}}
    middleware._extract_idle_seconds = 3600.0
    middleware._arm_idle_extract("s-alice")
    middleware._arm_idle_extract("s-bob")
    assert set(middleware._idle_timers) == {"s-alice", "s-bob"}

    runtime.release_user("7")

    assert middleware._session_users == {"s-bob": "9"}
    assert middleware._session_threads == {"s-bob": {"t2"}}
    assert set(middleware._idle_timers) == {"s-bob"}, "the account's pending extraction is cancelled"
    # What the host runs when the session ends later: nothing is left to extract,
    # so the deleted account's store is not created again.
    (tmp_path / "users" / "7" / "memory.sqlite").unlink()
    middleware.end_session("s-alice", background=False)
    assert not (tmp_path / "users" / "7" / "memory.sqlite").exists()
    middleware.shutdown()
    runtime.close()


def test_manual_documents_stay_owner_maintained_in_user_scope() -> None:
    assert effective_manual_document_policy(scope="user", policy="agent") == "user"
    assert effective_manual_document_policy(scope="user", policy="auto") == "user"
    assert effective_manual_document_policy(scope="agent", policy="agent") == "agent"
    assert effective_manual_document_policy(scope="agent", policy="auto") == "auto"


def test_turn_memory_user_requires_positive_numeric_ids() -> None:
    for bad in ("abc", "../7", "7.0", "-1", "0", " ", None):
        assert turn_memory_user({"user": bad}) is None
    assert turn_memory_user({"user": " 7 "}) == "7"
    assert turn_memory_user({"user": "7", "memory_user": "9"}) == "9"


def test_manual_docs_resolver_follows_memory_user() -> None:
    runtime = _user_runtime(tmp_path := __import__("pathlib").Path(__import__("tempfile").mkdtemp()))
    try:
        _write_dossier(tmp_path, "7", "USER.md", "seven profile")
        _write_dossier(tmp_path, "9", "USER.md", "nine profile")
        middleware = runtime.build_middleware()
        assert middleware is not None
        assert middleware._manual_docs_resolver(
            {"user": "7", "memory_user": "9"}
        ) == {"USER.md": "nine profile"}
        # The session owner's dossier must not be served when memory is closed.
        _write_dossier(tmp_path, "owner", "USER.md", "owner profile")
        assert middleware._manual_docs_resolver(
            {"user": "owner", "memory_user": None}
        ) == {}
    finally:
        runtime.close()


def test_memory_disabled_in_user_scope_mounts_no_structured_memory(tmp_path: Path) -> None:
    config = HarnessAgentConfig(
        name="expert",
        workspace_dir=tmp_path,
        memory_scope="user",
        memory_user_store_dir=str(tmp_path / "users"),
        memory_enabled=False,
        memory_aux_model_enabled=False,
        session_log_enabled=False,
    )
    runtime = MemoryRuntime(config=config, workspace_path=tmp_path, model_factory=None)  # type: ignore[arg-type]
    try:
        assert runtime.build_tools() == []
        assert runtime.service_for_user("7") is None
        assert runtime.build_middleware() is None
        assert not (tmp_path / "users").exists()
    finally:
        runtime.close()
