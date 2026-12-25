"""Runtime wiring for the structured ``octop-memory`` integration.

``HarnessAgent`` has several memory touchpoints: tools, middleware,
checkpointer reuse, and session-end extraction. This module keeps those
touchpoints behind one small component so the agent facade does not need to
know how ``Memory`` / ``MemoryService`` are assembled.
"""

from __future__ import annotations

import contextlib
import logging
import threading
from pathlib import Path
from typing import TYPE_CHECKING, Any

from langgraph.channels.delta import DeltaChannel
from langgraph.graph.message import _messages_delta_reducer
from octop_memory import Memory, MemoryService

from octop_harness.builtin.tools.memory_tools import build_memory_tools
from octop_harness.memory.llm_client import HarnessAgentLLMClient
from octop_harness.memory.scope import (
    DOSSIER_FILES,
    MEMORY_USER_KEY,
    current_turn_memory_user,
    turn_memory_user,
)
from octop_harness.memory.store import (
    MemoryIdentity,
    close_memory_resources,
    memory_identity,
    resolve_backend_config,
    shared_memory_store,
)
from octop_harness.middleware.memory import MemoryMiddleware

if TYPE_CHECKING:
    from octop_harness.backends.workspace import BackendWorkspace
    from octop_harness.config import HarnessAgentConfig
    from octop_harness.llm.factory import ChatModelFactory

logger = logging.getLogger(__name__)

_CHECKPOINT_MESSAGES_CHANNEL = DeltaChannel(lambda state, writes: _messages_delta_reducer(state, list(writes)), list)


class MemoryRuntime:
    """Per-agent memory wiring: tools, middleware, aux LLM.

    The ``Memory`` backend + checkpointer pool is process-shared for a given
    namespace + DSN/path (see ``octop_harness.memory.store``). Rebuilds swap
    this runtime and the graph; they do not open a second store.
    """

    def __init__(
        self,
        *,
        config: HarnessAgentConfig,
        workspace_path: Path,
        model_factory: ChatModelFactory,
        workspace: BackendWorkspace | None = None,
    ) -> None:
        self._config = config
        self._workspace_path = workspace_path
        self._model_factory = model_factory
        self._memory: Memory | None = None
        self._memory_key: MemoryIdentity | None = None
        self._service: MemoryService | None = None
        self._middleware: MemoryMiddleware | None = None
        self._middleware_kwargs: dict[str, Any] | None = None
        self._llm_client: HarnessAgentLLMClient | None = None
        self._lifecycle_lock = threading.RLock()
        self._closed = False
        # Retired middleware can still have accepted work using this memory.
        self._live_middlewares: set[MemoryMiddleware] = set()
        # Ownership scope: "agent" (one store per agent) or "user" (one store
        # per speaking user; the agent itself holds no memory).
        self._scope = str(getattr(config, "memory_scope", "agent") or "agent").strip().lower()
        self._user_services: dict[str, MemoryService] = {}
        self._user_services_lock = threading.RLock()
        # Accounts deleted while this runtime lives. Their ids are never reused,
        # so they resolve to no service for good (see ``release_user``).
        self._released_users: set[str] = set()

        if config.memory_enabled:
            extraction_config = _extraction_service_config(config)
            if self._scope != "user":
                self._memory = self._build_memory()
            self._llm_client = self._build_llm_client() if config.memory_aux_model_enabled else None
            if self._scope == "user":
                # No per-agent store: services are created lazily per user.
                self._service = None
            else:
                self._service = MemoryService(
                    self._memory,
                    llm=self._llm_client,
                    config=extraction_config,
                    host="octop-harness",
                    manual_documents_provider=(
                        lambda: {
                            name: (workspace.download_bytes(name) or b"").decode("utf-8")
                            for name in ("USER.md", "MEMORY.md")
                        }
                    )
                    if workspace is not None
                    else None,
                )

    @property
    def memory(self) -> Any | None:
        """The backing ``Memory`` instance, or ``None`` when disabled."""
        return self._memory

    @property
    def service(self) -> Any | None:
        """The bound ``MemoryService``, or ``None`` when memory is disabled."""
        return self._service

    @property
    def middleware(self) -> MemoryMiddleware | None:
        """The cached middleware instance, once built for the graph."""
        return self._middleware

    @property
    def memory_scope(self) -> str:
        """``"agent"`` (per-agent store) or ``"user"`` (per speaking user)."""
        return self._scope

    def _user_manual_docs_from_configurable(
        self, configurable: dict[str, Any] | None
    ) -> dict[str, str]:
        """Middleware resolver form: read the speaker's docs from run config."""
        key = turn_memory_user(configurable)
        if key is None:
            return {}
        return self._user_manual_docs(key)

    def _user_manual_docs(self, user_id: str) -> dict[str, str]:
        """Read USER.md / MEMORY.md from this user's store directory."""
        docs: dict[str, str] = {}
        for name in DOSSIER_FILES:
            data = self.read_user_dossier(user_id, name)
            if data is not None:
                docs[name] = data.decode("utf-8", errors="replace")
        return docs

    def read_user_dossier(self, user_id: str | None, name: str) -> bytes | None:
        """Raw bytes of one dossier file in the speaker's store directory.

        ``None`` when the speaker is unresolved, memory has no user directory,
        or the file does not exist — the dossier then stays out of the prompt.
        """
        key = turn_memory_user({MEMORY_USER_KEY: user_id})
        root = getattr(self._config, "memory_user_store_dir", None)
        if key is None or not root or name not in DOSSIER_FILES:
            return None
        try:
            return (Path(root).expanduser() / key / name).read_bytes()
        except OSError:
            return None

    def service_for_user(self, user_id: str | None) -> MemoryService | None:
        """Resolve the ``MemoryService`` for one speaking user.

        Agent scope returns the single bound service. User scope returns a
        lazily created per-user service (``user_<id>`` namespace). A missing
        user id is **fail-closed**: ``None`` means the turn gets no memory at
        all — never fall back to another user or to a shared store.
        """
        if self._scope != "user":
            return self._service
        if not getattr(self._config, "memory_enabled", True):
            return None
        key = turn_memory_user({MEMORY_USER_KEY: user_id})
        if key is None:
            return None
        if self._closed:
            return None
        with self._user_services_lock:
            if key in self._released_users:
                return None
            cached = self._user_services.get(key)
            if cached is not None:
                return cached
            service = self._build_user_service(key)
            if service is not None:
                self._user_services[key] = service
            return service

    def release_user(self, user_id: str | None) -> None:
        """Close one user's store and make sure nothing here reopens it.

        Called when the account is deleted. Besides closing the cached service,
        the user's sessions are dropped from the middlewares (no pending idle
        extraction) and the id stops resolving to a service: a turn that was
        still running for the account must not create the store again. Account
        ids are never reused, so this holds until the expert restarts.
        """
        key = turn_memory_user({MEMORY_USER_KEY: user_id})
        if self._scope != "user" or key is None:
            return
        with self._user_services_lock:
            self._released_users.add(key)
            service = self._user_services.pop(key, None)
        for middleware in list(self._live_middlewares):
            middleware.forget_user(key)
        if service is not None:
            _close_service(service)

    def maintenance_services(self) -> list[MemoryService]:
        """Snapshot of the cached per-user services, for the maintenance tick."""
        with self._user_services_lock:
            return list(self._user_services.values())

    def current_turn_service(self) -> MemoryService | None:
        """Service of the speaker in the graph run that is calling us."""
        user_id = current_turn_memory_user()
        return self.service_for_user(user_id) if user_id is not None else None

    def _schedule_manual_review(self) -> None:
        """``MemoryService.save`` hook: review the calling user's store in the background."""
        middleware = self._middleware
        if middleware is not None:
            middleware.schedule_manual_review()

    def _build_user_service(self, user_id: str) -> MemoryService | None:
        """Create one user's ``MemoryService`` (store isolated by namespace/path)."""
        cfg = self._config
        if not getattr(cfg, "memory_enabled", True):
            return None
        prefix = str(getattr(cfg, "memory_user_namespace_prefix", "user_") or "user_")
        namespace = f"{prefix}{user_id}"
        spec = cfg.memory_backend
        backend_type = "sqlite"
        backend_config: dict[str, Any] | None = None
        if isinstance(spec, str):
            backend_type = spec
            backend_config = dict(cfg.memory_backend_config or {})
        elif isinstance(spec, dict):
            backend_type = str(spec.get("type", "sqlite"))
            backend_config = {str(k): v for k, v in spec.items() if k != "type"}
        else:
            # A pre-built backend instance is per-agent by construction and
            # cannot be re-scoped per user.
            logger.warning(
                "memory_scope=user ignores a pre-built memory_backend instance; memory disabled"
            )
            return None
        if backend_type == "sqlite":
            root = getattr(cfg, "memory_user_store_dir", None)
            if root is None:
                logger.warning("memory_scope=user requires memory_user_store_dir; memory disabled")
                return None
            db_dir = Path(root).expanduser().joinpath(user_id)
            try:
                db_dir.mkdir(parents=True, exist_ok=True)
            except OSError:
                logger.warning("cannot create user memory dir %s", db_dir, exc_info=True)
                return None
            backend_config = {**(backend_config or {}), "db_path": str(db_dir / "memory.sqlite")}
        try:
            memory = Memory(namespace=namespace, backend=backend_type, backend_config=backend_config)
        except Exception:  # pragma: no cover - misconfigured backend
            logger.warning("cannot open user memory store %s", namespace, exc_info=True)
            return None
        service = MemoryService(
            memory,
            llm=self._llm_client,
            config=_extraction_service_config(cfg),
            host="octop-harness",
            # A callable, re-read on every review, so edits made on the memory
            # page are picked up without rebuilding the service.
            manual_documents_provider=lambda: self._user_manual_docs(user_id),
        )
        setter = getattr(service, "set_manual_review_scheduler", None)
        if callable(setter):
            setter(self._schedule_manual_review)
        return service

    def build_tools(self) -> list[Any]:
        """Return memory tools for the agent tool list."""
        if not getattr(self._config, "memory_enabled", True):
            return []
        if self._scope == "user":
            # Tools resolve the current turn's user at call time.
            return list(build_memory_tools(None, resolve_service=self.service_for_user))
        if self._service is None:
            return []
        return list(build_memory_tools(self._service))

    def build_middleware(self) -> MemoryMiddleware | None:
        """Build ``MemoryMiddleware`` for memory capture and/or JSONL.

        ``MemoryMiddleware`` handles two concerns: the MemoryService lifecycle
        hooks and the daily JSONL session log. They can be toggled
        independently:

        * ``memory_enabled=False`` (or no service) -> JSONL only.
        * ``session_log_enabled=False`` -> MemoryService only.
        * Both off -> middleware skipped entirely (return ``None``).

        When Memory is on, JSONL additionally honors ``memory_jsonl_enabled``;
        when Memory is off, only ``session_log_enabled`` gates JSONL.
        """
        with self._lifecycle_lock:
            if self._closed:
                return None
            return self._build_middleware()

    def _build_middleware(self) -> MemoryMiddleware | None:
        cfg = self._config
        structured_enabled = bool(getattr(cfg, "memory_enabled", True))
        service = self._service if structured_enabled else None
        user_scope = self._scope == "user" and structured_enabled
        if service is None and not user_scope and not cfg.session_log_enabled:
            return None

        jsonl_active = cfg.session_log_enabled and (service is None or cfg.memory_jsonl_enabled)
        jsonl_dir_cfg = cfg.memory_jsonl_dir if cfg.memory_jsonl_dir is not None else cfg.session_log_dir
        if jsonl_dir_cfg is None:
            prefix = str(cfg.system_files_path or "").strip()
            system = self._workspace_path / prefix if prefix else self._workspace_path
            jsonl_dir = system / "sessions"
        else:
            jsonl_dir = Path(jsonl_dir_cfg)
            if not jsonl_dir.is_absolute():
                jsonl_dir = self._workspace_path / jsonl_dir

        # Mutually exclusive automatic triggers: wire exactly one timer.
        extract_idle_seconds = 0.0
        extract_interval_seconds = 0.0
        if cfg.memory_extract_on_session_end:
            if cfg.memory_extract_trigger_mode == "interval":
                extract_interval_seconds = cfg.memory_extract_interval_seconds
            else:
                extract_idle_seconds = cfg.memory_extract_idle_seconds
        on_chat_model = self._llm_client.set_current_model if self._llm_client is not None else None
        # Slimming is host-scheduled (ADR-027). Default on when MemoryService
        # is bound; one-shot MemoryMiddleware() elsewhere stays off (0).
        # User scope has no per-agent service, but its per-user stores still
        # need the same periodic reclaim, so the middleware sweeps them instead.
        maintenance_interval = 3600.0 if (service is not None or user_scope) else 0.0
        kwargs: dict[str, Any] = {
            "service": service,
            "service_resolver": self.service_for_user if user_scope else None,
            "manual_docs_resolver": self._user_manual_docs_from_configurable if user_scope else None,
            "turn_service_resolver": self.current_turn_service if user_scope else None,
            "maintenance_services": self.maintenance_services if user_scope else None,
            "recall_inject_enabled": cfg.memory_recall_inject_enabled and structured_enabled,
            "capture_enabled": cfg.memory_capture_enabled and structured_enabled,
            "extract_idle_seconds": extract_idle_seconds,
            "extract_interval_seconds": extract_interval_seconds,
            "jsonl_enabled": jsonl_active,
            "jsonl_dir": jsonl_dir if jsonl_active else None,
            "jsonl_max_bytes": cfg.session_log_max_bytes,
            "on_chat_model": on_chat_model,
            "maintenance_interval_seconds": maintenance_interval,
            "checkpoint_messages_channel": _CHECKPOINT_MESSAGES_CHANNEL,
            # Start the first maintenance pass shortly after binding.
            "maintenance_initial_delay_seconds": 1.0,
        }
        # The middleware owns live timers (maintenance, interval/idle extract)
        # and per-session state; none of it depends on the graph shape. A
        # recompile (MCP tool injection, subagent reload, bootstrap) must
        # therefore reuse the running instance: building a second one would
        # arm a duplicate hourly timer, and the dropped instance is kept alive
        # by its own ``threading.Timer`` — it re-arms forever, so every
        # recompile used to leak one more maintenance beat.
        previous = self._middleware
        if previous is not None and self._middleware_kwargs == kwargs:
            self._bind_manual_review_scheduler(previous)
            return previous
        self._middleware = MemoryMiddleware(**kwargs)
        self._live_middlewares.add(self._middleware)
        self._middleware_kwargs = kwargs
        if previous is not None:
            # Config actually changed — retire the old timers rather than
            # letting them run beside the new ones.
            previous.shutdown(on_idle=lambda: self._forget_middleware(previous))
        self._bind_manual_review_scheduler(self._middleware)
        return self._middleware

    def _forget_middleware(self, middleware: MemoryMiddleware) -> None:
        with self._lifecycle_lock:
            self._live_middlewares.discard(middleware)

    def _bind_manual_review_scheduler(self, middleware: MemoryMiddleware) -> None:
        """Point saves at this middleware's background review, when the service supports it."""
        service = self._service
        setter = getattr(service, "set_manual_review_scheduler", None) if service is not None else None
        if setter is not None:
            setter(middleware.schedule_manual_review)

    def end_session(
        self,
        session_id: str,
        *,
        background: bool = True,
    ) -> None:
        """Trigger MemoryService extraction for a finished logical session."""
        if not getattr(self._config, "memory_enabled", True):
            return
        if not self._config.memory_extract_on_session_end:
            return
        if self._service is None and self._scope != "user":
            return
        middleware = self._middleware
        if middleware is None:
            middleware = self.build_middleware()
        if middleware is not None:
            middleware.end_session(session_id, background=background)

    def close(self) -> None:
        """Stop new work and release ``Memory`` once accepted workers finish.

        This is idempotent and does not wait for background work. The shared
        backend + checkpointer claim stays alive until all current and retired
        middleware workers finish, then closes when the last runtime lets go.
        """
        with self._lifecycle_lock:
            if self._closed:
                return
            self._closed = True
            middlewares = list(self._live_middlewares)
            self._live_middlewares.clear()
            key, memory = self._memory_key, self._memory
            self._memory_key = None
            self._memory = None
            self._service = None
            self._middleware = None
            self._middleware_kwargs = None
            self._llm_client = None
            with self._user_services_lock:
                user_services = list(self._user_services.values())
                self._user_services.clear()

        def release_memory() -> None:
            # Same rule as the shared store below: accepted capture / extract
            # work may still be using these handles.
            for service in user_services:
                _close_service(service)
            if key is not None:
                shared_memory_store().release(key)
            elif memory is not None:
                close_memory_resources(memory)

        if not middlewares:
            release_memory()
            return

        remaining = len(middlewares)
        release_lock = threading.Lock()

        def on_idle() -> None:
            nonlocal remaining
            with release_lock:
                remaining -= 1
                last = remaining == 0
            if last:
                release_memory()

        for middleware in middlewares:
            middleware.shutdown(on_idle=on_idle)

    def __del__(self) -> None:
        with contextlib.suppress(Exception):  # pragma: no cover - destructor must not raise
            self.close()

    def _build_memory(self) -> Memory:
        """Acquire the backing ``Memory``, sharing one per namespace + location.

        ``memory_backend`` may be a backend-type string, a dict spec
        (``{"type": "...", **kwargs}``), or a pre-built ``MemoryBackend``.
        SQLite defaults to a per-agent ``{workspace}/memory.sqlite``.
        Live backend instances are not shared.
        """
        identity = memory_identity(self._config, self._workspace_path)
        if identity is None:
            return self._construct_memory()
        self._memory_key = identity
        return shared_memory_store().acquire(identity, self._construct_memory)

    def _construct_memory(self) -> Memory:
        cfg = self._config
        spec = cfg.memory_backend
        namespace = cfg.memory_namespace or cfg.name

        if isinstance(spec, str):
            return Memory(
                namespace=namespace,
                backend=spec,
                backend_config=self._memory_backend_config(spec, cfg.memory_backend_config),
            )
        if isinstance(spec, dict):
            backend_type = spec.get("type", "sqlite")
            backend_config = {str(k): v for k, v in spec.items() if k != "type"}
            resolved_config = self._memory_backend_config(str(backend_type), backend_config)
            return Memory(namespace=namespace, backend=backend_type, backend_config=resolved_config)
        return Memory(namespace=namespace, backend=spec)

    def _memory_backend_config(
        self,
        backend_type: str,
        config: dict[str, Any] | None,
    ) -> dict[str, Any] | None:
        """Apply workspace-scoped defaults to the memory backend config."""
        return resolve_backend_config(self._config, self._workspace_path, backend_type, config)

    def _build_llm_client(self) -> HarnessAgentLLMClient | None:
        """Build the auxiliary LLM client used by extraction / promotion."""
        cfg = self._config
        aux = cfg.memory_aux_light_model or cfg.memory_aux_heavy_model
        default = cfg.default_model
        if aux is None and default is None:
            logger.info("memory aux LLM disabled: no aux / default model ref configured")
            return None
        try:
            return HarnessAgentLLMClient(
                self._model_factory,
                aux_model=aux,
                default_model=default,
                light_timeout_s=cfg.memory_aux_light_timeout_s,
                heavy_timeout_s=cfg.memory_aux_heavy_timeout_s,
                default_max_tokens=cfg.memory_aux_max_tokens,
                extra_body=cfg.memory_aux_extra_body,
                thinking=cfg.memory_aux_thinking,
                max_retries=cfg.memory_aux_max_retries,
                retry_backoff_s=cfg.memory_aux_retry_backoff_s,
                on_aux_usage=cfg.on_aux_usage,
            )
        except (ValueError, TypeError):  # pragma: no cover - defensive
            logger.warning(
                "memory aux LLM client construction failed; extraction will degrade",
                exc_info=True,
            )
            return None


def _extraction_service_config(config: HarnessAgentConfig) -> dict[str, Any] | None:
    """Extraction policy forwarded into octop-memory's ``extraction`` config.

    ``CandidateExtractor`` always sends its own ``max_tokens`` (default
    2048), so the host budget has to land in ``extraction.max_tokens``.
    Optional retention guidance lands in ``extraction.keep_rules`` and
    ``extraction.skip_rules``.
    """
    if (config.memory_extract_keep_rules or config.memory_extract_skip_rules) and not getattr(
        MemoryService, "supports_extraction_rules", False
    ):
        raise ValueError("Configured memory extraction rules require an octop-memory build with retention rule support")
    extraction: dict[str, Any] = {}
    if config.memory_extract_max_tokens is not None:
        extraction["max_tokens"] = config.memory_extract_max_tokens
    if config.memory_extract_keep_rules is not None:
        extraction["keep_rules"] = config.memory_extract_keep_rules
    if config.memory_extract_skip_rules is not None:
        extraction["skip_rules"] = config.memory_extract_skip_rules
    return {"extraction": extraction} if extraction else None


def _close_service(service: Any) -> None:
    """Best-effort close of a per-user service's store handles.

    octop-memory has no ``MemoryService.close()``: the checkpointer and the
    backend each own a database connection, and both must be closed
    explicitly or a deleted user's store file stays locked on Windows.
    """
    memory = getattr(service, "memory", None)
    for target in (service, memory):
        closer = getattr(target, "close", None)
        if callable(closer):
            with contextlib.suppress(Exception):
                closer()
            return
    conn = getattr(getattr(memory, "_checkpointer", None), "conn", None)
    if conn is not None:
        with contextlib.suppress(Exception):
            conn.close()
    for holder in (getattr(memory, "_checkpointer_pool", None), getattr(memory, "backend", None)):
        closer = getattr(holder, "close", None)
        if callable(closer):
            with contextlib.suppress(Exception):
                closer()


__all__ = ["MemoryRuntime"]
