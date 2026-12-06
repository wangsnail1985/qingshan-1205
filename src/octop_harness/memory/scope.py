"""Speaker resolution shared by every user-scope memory touchpoint.

Structured memory, the memory tools and the per-speaker dossier must agree on
*who* is speaking, so they all resolve it from the graph run's
``configurable``:

* ``memory_user`` — sent by hosts that can tell an authenticated speaker from a
  fallback identity (an IM sender attributed to the expert owner, for
  instance). An explicit empty value closes memory for the turn.
* ``user`` — used when the host does not send ``memory_user``.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

MEMORY_USER_KEY = "memory_user"

# User-maintained documents that follow the speaking user in user scope.
DOSSIER_FILES = ("USER.md", "MEMORY.md")


def normalize_memory_user(raw: Any) -> str | None:
    """Return the speaker id, or ``None`` when memory must stay closed.

    Hosts pass ``0`` for "no authenticated user". That must never open a
    shared ``user_0`` store, so non-positive integers count as missing.
    """
    text = str(raw).strip() if raw is not None else ""
    if not text:
        return None
    try:
        if int(text) <= 0:
            return None
    except ValueError:
        pass
    return text


def turn_memory_user(configurable: Mapping[str, Any] | None) -> str | None:
    """Speaker id for the current run, or ``None`` (fail-closed)."""
    values = configurable or {}
    if MEMORY_USER_KEY in values:
        return normalize_memory_user(values[MEMORY_USER_KEY])
    return normalize_memory_user(values.get("user"))


def current_turn_memory_user() -> str | None:
    """Speaker id from the live graph run config.

    Tools and tool-triggered callbacks run inside the graph run, so this sees
    the same ``configurable`` as the middleware hooks.
    """
    try:
        from langgraph.config import get_config

        configurable = (get_config() or {}).get("configurable") or {}
    except (RuntimeError, ImportError):  # pragma: no cover - outside a graph run
        return None
    return turn_memory_user(configurable if isinstance(configurable, Mapping) else {})


__all__ = [
    "DOSSIER_FILES",
    "MEMORY_USER_KEY",
    "current_turn_memory_user",
    "normalize_memory_user",
    "turn_memory_user",
]
