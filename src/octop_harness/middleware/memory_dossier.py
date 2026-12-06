"""Workspace context files for the system prompt, with a per-speaker dossier.

deepagents' ``MemoryMiddleware`` loads every source from the workspace
backend. Under user-scoped memory that would put the *expert's* ``USER.md`` /
``MEMORY.md`` into every session, while the dossier the user edits on the
memory page lives in their own store directory. This middleware keeps the
expert's context files (``AGENTS.md``, ``SOUL.md``, ...) and serves the two
dossier files from the speaking user's directory instead.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextvars import ContextVar
from typing import TYPE_CHECKING, Any

from deepagents.backends.protocol import FileDownloadResponse
from deepagents.middleware.memory import MemoryMiddleware

from octop_harness.memory.scope import turn_memory_user

if TYPE_CHECKING:
    from langchain_core.runnables import RunnableConfig
    from langgraph.runtime import Runtime

logger = logging.getLogger(__name__)

# ``memory_contents`` only maps source path -> text, so the speaker whose
# dossier was loaded rides along under this key. It is not one of the
# middleware's sources, so it never reaches the prompt.
_DOSSIER_USER_KEY = "#dossier-user"
_UNSET = object()

_speaker: ContextVar[str | None] = ContextVar("octop_memory_dossier_speaker", default=None)


def _run_configurable(config: Any) -> dict[str, Any]:
    if isinstance(config, dict):
        configurable = config.get("configurable")
        if isinstance(configurable, dict):
            return configurable
    try:
        from langgraph.config import get_config

        configurable = (get_config() or {}).get("configurable")
    except (RuntimeError, ImportError):  # pragma: no cover - outside a graph run
        return {}
    return configurable if isinstance(configurable, dict) else {}


class _DossierRoutingBackend:
    """Dossier sources come from the user directory, the rest from the workspace."""

    def __init__(
        self,
        backend: Any,
        dossier: Mapping[str, str],
        read_document: Callable[[str | None, str], bytes | None],
    ) -> None:
        self._backend = backend
        self._dossier = dict(dossier)
        self._read_document = read_document

    def __getattr__(self, name: str) -> Any:
        return getattr(self._backend, name)

    def download_files(self, paths: Sequence[str]) -> list[FileDownloadResponse]:
        plain = [path for path in paths if path not in self._dossier]
        results: Iterator[FileDownloadResponse] = iter(self._backend.download_files(plain)) if plain else iter(())
        return self._assemble(paths, results)

    async def adownload_files(self, paths: Sequence[str]) -> list[FileDownloadResponse]:
        plain = [path for path in paths if path not in self._dossier]
        fetched = await self._backend.adownload_files(plain) if plain else []
        return self._assemble(paths, iter(fetched))

    def _assemble(self, paths: Sequence[str], results: Iterator[FileDownloadResponse]) -> list[FileDownloadResponse]:
        return [self._dossier_response(path) if path in self._dossier else next(results) for path in paths]

    def _dossier_response(self, path: str) -> FileDownloadResponse:
        try:
            content = self._read_document(_speaker.get(), self._dossier[path])
        except OSError:
            logger.debug("cannot read dossier source %s", path, exc_info=True)
            content = None
        if content is None:
            return FileDownloadResponse(path=path, content=None, error="file_not_found")
        return FileDownloadResponse(path=path, content=content, error=None)


class UserDossierMiddleware(MemoryMiddleware):
    """``MemoryMiddleware`` whose ``USER.md`` / ``MEMORY.md`` follow the speaker.

    The dossier is snapshotted once per session like any other source. If a
    later turn of the same session resolves a different speaker, only the two
    dossier entries are swapped so nobody keeps reading the previous speaker's
    files.
    """

    def __init__(
        self,
        *,
        backend: Any,
        sources: Sequence[str],
        dossier: Mapping[str, str],
        read_document: Callable[[str | None, str], bytes | None],
        system_prompt: str | None,
        add_cache_control: bool = False,
    ) -> None:
        self._dossier_paths = dict(dossier)
        self._read_document = read_document
        super().__init__(
            backend=_DossierRoutingBackend(backend, dossier, read_document),
            sources=list(sources),
            add_cache_control=add_cache_control,
            system_prompt=system_prompt,
        )

    @property
    def name(self) -> str:
        """Same slot as the middleware it stands in for."""
        return "MemoryMiddleware"

    def _begin(self, config: Any) -> str | None:
        speaker = turn_memory_user(_run_configurable(config))
        _speaker.set(speaker)
        return speaker

    def _swap_needed(self, state: Any, speaker: str | None) -> bool:
        loaded = state.get("memory_contents") if isinstance(state, Mapping) else None
        return isinstance(loaded, dict) and loaded.get(_DOSSIER_USER_KEY, _UNSET) != (speaker or "")

    def _redossier(self, state: Any, speaker: str | None) -> dict[str, Any]:
        loaded = state["memory_contents"]
        contents = {
            path: text for path, text in loaded.items() if path not in self._dossier_paths and path != _DOSSIER_USER_KEY
        }
        for path, name in self._dossier_paths.items():
            try:
                data = self._read_document(speaker, name)
            except OSError:
                logger.debug("cannot read dossier source %s", path, exc_info=True)
                data = None
            if data is not None:
                contents[path] = data.decode("utf-8", errors="replace")
        contents[_DOSSIER_USER_KEY] = speaker or ""
        return {"memory_contents": contents}

    def before_agent(self, state: Any, runtime: Runtime, config: RunnableConfig) -> dict[str, Any] | None:
        speaker = self._begin(config)
        if self._swap_needed(state, speaker):
            return self._redossier(state, speaker)
        update = super().before_agent(state, runtime, config)
        if update is not None:
            update["memory_contents"][_DOSSIER_USER_KEY] = speaker or ""
        return update

    async def abefore_agent(self, state: Any, runtime: Runtime, config: RunnableConfig) -> dict[str, Any] | None:
        speaker = self._begin(config)
        if self._swap_needed(state, speaker):
            return self._redossier(state, speaker)
        update = await super().abefore_agent(state, runtime, config)
        if update is not None:
            update["memory_contents"][_DOSSIER_USER_KEY] = speaker or ""
        return update


__all__ = ["UserDossierMiddleware"]
