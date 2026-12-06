"""Instance-wide memory ownership scope.

``memory_scope`` decides where structured memory lives:

* ``user`` (default) — one store per speaking account; experts hold no memory
  of their own and only read the current user's store. Requires an
  ``octop-harness`` build that understands ``memory_scope`` (the internal
  fork); the PyPI release simply receives no extra kwargs and keeps agent
  scope.
* ``agent`` — one store per expert, the pre-existing behaviour.

An account's store is an instance-level resource: every expert and the
dashboard must open it at the same place, so this module is also the single
source for where that place is.
"""

from __future__ import annotations

from collections.abc import Callable, Container
from pathlib import Path
from typing import Any

from octop.infra.utils.paths import PathLayout

MEMORY_SCOPE_KEY = "memory_scope"
MEMORY_SCOPE_AGENT = "agent"
MEMORY_SCOPE_USER = "user"
USER_MEMORY_DIRNAME = "users"
USER_MEMORY_NAMESPACE_PREFIX = "user_"
_USER_MEMORY_FILENAME = "memory.sqlite"
# SQLite may leave these next to the store; they go with it.
_USER_MEMORY_SIDECARS = ("-wal", "-shm", "-journal")
_USER_DOSSIER_FILENAMES = ("USER.md", "MEMORY.md")


def resolve_memory_scope(settings_get: Callable[[str], Any]) -> str:
    """Read the instance memory scope.

    Default is ``user``: one store per speaking account, experts hold no
    memory of their own. Only an explicit ``agent`` keeps per-agent stores.
    """
    raw = str(settings_get(MEMORY_SCOPE_KEY) or "").strip().lower()
    return MEMORY_SCOPE_AGENT if raw == MEMORY_SCOPE_AGENT else MEMORY_SCOPE_USER


def memory_scope_harness_kwargs(
    settings_get: Callable[[str], Any],
    *,
    paths: PathLayout,
    supported_fields: Container[str],
) -> dict[str, Any]:
    """Harness ``HarnessAgentConfig`` kwargs for the configured memory scope.

    Returns an empty dict when the installed harness does not support
    ``memory_scope`` so the PyPI release keeps working unchanged.
    """
    if "memory_scope" not in supported_fields:
        return {}
    if resolve_memory_scope(settings_get) != MEMORY_SCOPE_USER:
        return {"memory_scope": MEMORY_SCOPE_AGENT}
    return {
        "memory_scope": MEMORY_SCOPE_USER,
        "memory_user_store_dir": str(paths.root / USER_MEMORY_DIRNAME),
        "memory_user_namespace_prefix": USER_MEMORY_NAMESPACE_PREFIX,
    }


def user_memory_dir(user_id: int, *, paths: PathLayout | None = None) -> Path:
    """Directory holding one account's own memory: the store plus USER.md / MEMORY.md.

    ``paths`` is the layout of the instance being served. Without it the
    layout is read from the environment, which is a different directory when
    the server was started with an explicit home.
    """
    root = paths.root if paths is not None else PathLayout.from_env().root
    return root / USER_MEMORY_DIRNAME / str(user_id)


def user_memory_namespace(user_id: int) -> str:
    """octop-memory namespace of one account's store."""
    return f"{USER_MEMORY_NAMESPACE_PREFIX}{user_id}"


def user_memory_filenames() -> tuple[str, ...]:
    """Every file an account's memory directory holds: the store and the dossier.

    ``users/<id>/`` can coincide with the legacy home directory of an account
    whose name is that number, so memory is removed file by file and anything
    else there is left alone.
    """
    return (
        _USER_MEMORY_FILENAME,
        *(_USER_MEMORY_FILENAME + suffix for suffix in _USER_MEMORY_SIDECARS),
        *_USER_DOSSIER_FILENAMES,
    )


def user_memory_store_backend(
    octop_config: Any,
    user_id: int,
    *,
    paths: PathLayout | None = None,
) -> tuple[str, dict[str, Any] | None]:
    """``(backend type, backend config)`` for one account's store.

    The location follows the control plane — its database when that is
    PostgreSQL, otherwise one SQLite file per account — never an expert's own
    ``memory.backend``: experts only borrow the store, they do not own it.
    """
    database = getattr(octop_config, "database", None)
    if getattr(database, "is_postgresql", False):
        return "postgres", {"dsn": str(database.postgresql_conninfo())}
    return "sqlite", {"db_path": str(user_memory_dir(user_id, paths=paths) / _USER_MEMORY_FILENAME)}


def user_memory_backend_kwargs(octop_config: Any) -> dict[str, Any]:
    """Harness ``HarnessAgentConfig`` kwargs for the backend behind account stores.

    Empty on a SQLite control plane: the harness default plus
    ``memory_user_store_dir`` already yields one file per account.
    """
    backend, backend_config = user_memory_store_backend(octop_config, user_id=0)
    if backend == "sqlite":
        return {}
    return {"memory_backend": {"type": backend, **(backend_config or {})}}
