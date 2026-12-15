"""Per-agent ``Memory`` instance management for the dashboard router.

Owns a tiny LRU cache of ``octop_memory.core.Memory`` instances
keyed by ``agent_id``. Backend may be sqlite (default workspace file) or
postgres when ``config_json.memory.backend`` says so.

In user scope (``memory_scope=user``) the same cache also holds one entry per
account store; see :func:`_open_memory_for_user`.
"""

from __future__ import annotations

import logging
import threading
from collections import OrderedDict
from pathlib import Path
from typing import Any

from octop.api.common.agent import require_agent_owner_row
from octop.infra.agents.memory.backend import open_memory_kwargs
from octop.infra.agents.memory.scope import (
    MEMORY_SCOPE_USER,
    resolve_memory_scope,
    user_memory_dir,
    user_memory_namespace,
    user_memory_store_backend,
)
from octop.infra.agents.memory.thread_cleanup import close_memory
from octop.infra.agents.workspace.dir import host_system_dir
from octop.infra.errors import ErrorCode, OctopError
from octop.infra.utils.paths import PathLayout

logger = logging.getLogger(__name__)

_MEMORY_NS_PREFIX = "agent_"
_USER_MEMORY_CACHE_PREFIX = "user:"

# Bridge methods that only read. Everything else — including methods added
# later — changes the store and is refused when an admin reaches into another
# account (see :func:`cross_user_memory_target`).
_MEMORY_READ_METHODS = frozenset(
    {
        "list_atoms",
        "list_raw_events",
        "list_entities",
        "list_episodes",
        "list_journal",
        "list_candidates",
        "get_raw_event",
        "get_candidate",
        "get_atom",
        "get_entity",
        "get_episode",
        "stats_counts",
        "stats_growth",
        "stats_atom_kinds",
        "recent_journal",
        "terminal_about_me",
        "terminal_current_focus",
        "terminal_things_you_told_me",
        "terminal_recent_stories",
        "terminal_entities",
        "manual_document_review_status",
    }
)


def memory_namespace(agent_id: str) -> str:
    """Return the memory namespace octop-memory uses for ``agent_id``."""
    return f"{_MEMORY_NS_PREFIX}{agent_id}"


def memory_db_path(workspace_dir: Path) -> Path:
    """Return the default SQLite file path within an agent workspace.

    Prefer an explicit on-disk file. When neither exists, treat a populated
    ``.octop/_builtin_skills`` tree as the new-layout signal (empty ``.octop/``
    alone is not enough for legacy agents).
    """
    nested = workspace_dir / ".octop" / "memory.sqlite"
    root = workspace_dir / "memory.sqlite"
    if nested.exists():
        return nested
    if root.exists():
        return root
    if (workspace_dir / ".octop" / "_builtin_skills").is_dir():
        return nested
    return root


def memory_db_path_for_cfg(workspace_dir: Path, cfg: dict[str, Any] | None) -> Path:
    """Return the default SQLite file path for a specific agent config."""
    return host_system_dir(workspace_dir, cfg) / "memory.sqlite"


_MAX_CACHED = 16


class _MemoryCache:
    """Thread-safe LRU of ``(agent_id) -> (memory, bridge, fingerprint)``."""

    def __init__(self, max_size: int = _MAX_CACHED) -> None:
        self._max_size = max_size
        self._lock = threading.Lock()
        self._entries: OrderedDict[str, tuple[Any, Any, str]] = OrderedDict()

    def get_or_open(
        self,
        cache_key: str,
        *,
        namespace: str,
        backend: str,
        backend_config: dict[str, Any] | None,
        fingerprint: str,
    ) -> tuple[Any, Any]:
        from octop_memory.adapters.bridge.handlers import Bridge  # noqa: PLC0415
        from octop_memory.core import Memory  # noqa: PLC0415

        stale: list[Any] = []
        with self._lock:
            cached = self._entries.get(cache_key)
            if cached is not None and cached[2] == fingerprint:
                self._entries.move_to_end(cache_key)
                return cached[0], cached[1]
            if cached is not None:
                stale.append(cached[0])

            memory = Memory(
                namespace=namespace,
                backend=backend,
                backend_config=backend_config,
            )
            bridge = Bridge(memory)
            self._entries[cache_key] = (memory, bridge, fingerprint)
            while len(self._entries) > self._max_size:
                key, evicted = self._entries.popitem(last=False)
                logger.debug("memory dashboard cache evicted key=%s", key)
                stale.append(evicted[0])
        # Close dropped handles outside the lock so their file descriptors are
        # not leaked (and Windows can delete a removed account's store).
        for old_memory in stale:
            try:
                close_memory(old_memory)
            except Exception:  # pragma: no cover - best-effort cleanup
                logger.debug("memory dashboard cache close failed", exc_info=True)
        return memory, bridge

    def invalidate(self, agent_id: str | None = None) -> None:
        dropped: list[Any] = []
        with self._lock:
            if agent_id is None:
                dropped = [entry[0] for entry in self._entries.values()]
                self._entries.clear()
            else:
                entry = self._entries.pop(agent_id, None)
                if entry is not None:
                    dropped.append(entry[0])
        for old_memory in dropped:
            try:
                close_memory(old_memory)
            except Exception:  # pragma: no cover - best-effort cleanup
                logger.debug("memory dashboard cache close failed", exc_info=True)

    def release(self, cache_key: str) -> None:
        """Drop one entry and close its store, so the file can then be deleted."""
        with self._lock:
            entry = self._entries.pop(cache_key, None)
        if entry is not None:
            close_memory(entry[0])


_CACHE = _MemoryCache()


def _open_memory_for_agent(server: Any, agent_id: str) -> tuple[Any, Any]:
    from octop.api.common.agent_workspace import resolve_agent_workspace_dir  # noqa: PLC0415

    workspace = resolve_agent_workspace_dir(server, agent_id)
    row = server.services.agent_repo.get(agent_id)
    cfg: dict[str, Any] = {}
    if row is not None and row.config_json:
        import json  # noqa: PLC0415

        try:
            parsed = json.loads(row.config_json)
            if isinstance(parsed, dict):
                cfg = parsed
        except json.JSONDecodeError:
            cfg = {}

    ns, backend, backend_config = open_memory_kwargs(
        agent_id=agent_id,
        cfg=cfg,
        octop_config=server.services.config,
        workspace_dir=workspace,
    )
    fingerprint = f"{ns}:{backend}:{backend_config}"
    runtime = getattr(server, "app_runtime", None)
    if runtime is not None:
        status = runtime.agent_registry.memory_slim.status(agent_id)
        if isinstance(status, dict) and status.get("operation") == "restore":
            fingerprint += f":restore:{status.get('job_id')}:{status.get('phase')}"
    if backend == "sqlite":
        db_path = Path(
            (backend_config or {}).get("db_path") or memory_db_path_for_cfg(workspace, cfg)
        )
        if not db_path.exists():
            logger.debug(
                "memory db not yet created for agent %s; opening will create empty schema",
                agent_id,
            )
    return _CACHE.get_or_open(
        agent_id,
        namespace=memory_namespace(agent_id),
        backend=backend,
        backend_config=backend_config,
        fingerprint=fingerprint,
    )


def user_memory_store_path(user_id: int, *, paths: PathLayout | None = None) -> Path:
    """SQLite store shared with the harness for ``memory_scope=user``."""
    return user_memory_dir(user_id, paths=paths) / "memory.sqlite"


def _open_memory_for_user(server: Any, user_id: int) -> tuple[Any, Any]:
    """Open the dashboard bridge onto one account's memory store.

    The harness opens account stores wherever the instance puts them (see
    ``octop.infra.agents.memory.scope.user_memory_store_backend``): the
    control-plane database, or ``users/<id>/memory.sqlite`` under the
    instance root on a SQLite control plane. The dashboard must resolve the
    same place, or it would show — and edit — a different store than the
    experts use.
    """
    paths = getattr(server.services, "paths", None)
    backend, backend_config = user_memory_store_backend(server.services.config, user_id, paths=paths)
    if backend == "sqlite":
        db_path = Path((backend_config or {}).get("db_path", ""))
        try:
            db_path.parent.mkdir(parents=True, exist_ok=True)
        except OSError:
            logger.warning("cannot create user memory dir %s", db_path.parent, exc_info=True)
    fingerprint = f"user:{user_id}:{backend}:{backend_config}"
    return _CACHE.get_or_open(
        f"{_USER_MEMORY_CACHE_PREFIX}{user_id}",
        namespace=user_memory_namespace(user_id),
        backend=backend,
        backend_config=backend_config,
        fingerprint=fingerprint,
    )


def close_cached_user_memory(user_id: int) -> None:
    """Drop the dashboard's handle on one account's store (the account is being deleted)."""
    _CACHE.release(f"{_USER_MEMORY_CACHE_PREFIX}{user_id}")


def cross_user_memory_target(
    user: Any,
    as_user: int | None,
    *,
    server: Any,
    action: str,
    write: bool,
) -> int | None:
    """Another account an admin asks to reach, once the access rules are applied.

    Returns ``None`` unless an admin targets an account other than their own;
    a non-admin's ``as_user`` is ignored by the caller and never gets here.
    Reading another account's memory is written to the audit log. Changing it
    is refused: memory belongs to the account it was captured from, admins
    included.

    Raises ``NOT_FOUND`` when the target account does not exist, so a deleted
    account's leftover store cannot be opened by id.
    """
    if as_user is None or not bool(getattr(user, "is_admin", False)) or int(as_user) == int(user.id):
        return None
    target = int(as_user)
    if server.services.user_repo.get(target) is None:
        raise OctopError.localized(ErrorCode.NOT_FOUND)
    if write:
        raise OctopError.localized(ErrorCode.FORBIDDEN)
    server.services.audit_repo.write(
        actor=getattr(user, "username", None),
        action=action,
        target=f"user:{target}",
        payload=None,
    )
    return target


def call_memory_rpc(
    *,
    agent_id: str,
    method: str,
    params: dict[str, Any] | None,
    user: Any,
    as_user: int | None,
    server: Any,
) -> Any:
    settings_repo = getattr(getattr(server, "services", None), "settings_repo", None)
    user_scope = settings_repo is not None and (
        resolve_memory_scope(settings_repo.get) == MEMORY_SCOPE_USER
    )
    runtime = server.app_runtime
    coordinator = runtime.agent_registry.memory_slim if runtime is not None else None
    if coordinator is not None:
        status = coordinator.status(agent_id)
        if isinstance(status, dict) and status.get("phase") in {
            "backing_up",
            "inspecting",
            "cleaning",
            "deduplicating",
            "compacting",
            "draining",
            "validating",
            "backing_up_current",
            "restoring",
            "restarting",
        }:
            # Avoid synchronous dashboard writes holding the event loop in a
            # SQLite busy wait while maintenance status needs to remain visible.
            raise OctopError.localized(ErrorCode.AGENT_BUSY)
    if user_scope:
        # Memory belongs to the speaking account; experts hold no store. Admins
        # may inspect another account's store through ``as_user`` (read-only,
        # audited).
        target_user = int(user.id)
        other = cross_user_memory_target(
            user,
            as_user,
            server=server,
            action=f"memory.as_user.read.{method}",
            write=method not in _MEMORY_READ_METHODS,
        )
        if other is not None:
            target_user = other
        _memory, bridge = _open_memory_for_user(server, target_user)
    else:
        require_agent_owner_row(agent_id, user=user, as_user=as_user, server=server)
        _memory, bridge = _open_memory_for_agent(server, agent_id)
    if method == "promote_candidate" and not user_scope:
        candidate = _memory.get_candidate((params or {}).get("candidate_id", ""))
        if candidate is not None and candidate.payload.get("manual_revision"):
            workspace = runtime.agent_registry.workspace_for_agent(agent_id)
            if workspace is None:
                raise OctopError.localized(ErrorCode.AGENT_BUSY)
            params = {
                **(params or {}),
                "manual_documents": {
                    name: (workspace.download_bytes(name) or b"").decode("utf-8")
                    for name in ("USER.md", "MEMORY.md")
                },
            }
    payload = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": method,
        "params": params or {},
    }
    response = bridge.handle(payload)
    if "error" in response:
        err = response["error"]
        code = err.get("code")
        message = err.get("message", "memory bridge error")
        if code == -32010:  # ERR_PATH_NOT_FOUND
            raise OctopError(ErrorCode.NOT_FOUND, message)
        if code == -32602:  # ERR_INVALID_PARAMS
            raise OctopError(ErrorCode.INTERNAL_ERROR, message, status=400)
        if code == -32601:  # ERR_METHOD_NOT_FOUND
            raise OctopError(
                ErrorCode.INTERNAL_ERROR,
                f"unknown memory dashboard method: {method!r}",
            )
        raise OctopError(ErrorCode.INTERNAL_ERROR, message)
    return response["result"]


async def call_memory_rpc_async(**kwargs: Any) -> Any:
    """Run :func:`call_memory_rpc` off the event loop.

    Memory queries touch SQLite / the memory bridge synchronously; keeping
    them on a worker thread avoids blocking the dashboard API event loop.
    """
    import asyncio  # noqa: PLC0415

    return await asyncio.to_thread(call_memory_rpc, **kwargs)


def invalidate_cached_memory(agent_id: str | None = None) -> None:
    _CACHE.invalidate(agent_id)


__all__ = [
    "call_memory_rpc",
    "call_memory_rpc_async",
    "close_cached_user_memory",
    "cross_user_memory_target",
    "invalidate_cached_memory",
    "memory_db_path",
    "memory_db_path_for_cfg",
    "memory_namespace",
    "user_memory_store_path",
]
