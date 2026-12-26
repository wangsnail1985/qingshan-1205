"""Account-scoped memory settings.

Under ``memory_scope=user`` the memory itself already belongs to the speaking
account (see :mod:`octop.infra.agents.memory.scope`). What used to live in an
expert's ``config_json["memory"]`` section — extraction timing, the aux model,
proactive-care push settings — is account data too, so it is stored next to
the account's own store::

    <OCTOP_HOME>/users/<uid>/memory_config.json

The file is written atomically (temp file + replace) because the dashboard may
save while conversations are running, and it is intentionally *not* a database
table: it belongs to the account directory, next to ``memory.sqlite`` and the
``USER.md`` / ``MEMORY.md`` dossier.
"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any

from octop.infra.agents.memory.scope import user_memory_dir

ACCOUNT_MEMORY_CONFIG_FILENAME = "memory_config.json"

# Extraction defaults. Mirrors ``octop.api.routers.memory._EXTRACT_DEFAULTS``:
# the expert-level section keeps its own copy because it is still what the
# harness reads at runtime, while this one is the account-level default the
# dashboard shows and edits.
EXTRACT_DEFAULTS: dict[str, Any] = {
    "memory_enabled": True,
    "memory_capture_enabled": True,
    "memory_recall_inject_enabled": True,
    "extract_on_session_end": True,
    "extract_trigger_mode": "idle",
    "extract_idle_seconds": 300.0,
    "extract_interval_seconds": 21600.0,
    "aux_model": None,
    "extract_light_timeout_s": None,
    "extract_heavy_timeout_s": None,
    "extract_max_tokens": None,
    "extract_extra_body": None,
    "extract_thinking": "auto",
    "extract_max_retries": 2,
    "extract_retry_backoff_s": 1.0,
}

# Proactive-care push defaults; mirrors the per-expert proactive_care_config
# rows (enabled + active window + push interval).
PROACTIVE_DEFAULTS: dict[str, Any] = {
    "enabled": True,
    "active_hours_start": "09:00",
    "active_hours_end": "22:00",
    "min_interval_hours": 5,
    "max_interval_hours": 24,
}

_EXTRACT_KEYS = tuple(EXTRACT_DEFAULTS)
_PROACTIVE_KEYS = tuple(PROACTIVE_DEFAULTS)


def account_memory_config_path(user_id: int, *, paths: Any = None) -> Path:
    """Path of one account's memory settings file."""
    return user_memory_dir(user_id, paths=paths) / ACCOUNT_MEMORY_CONFIG_FILENAME


def _read_raw(user_id: int, *, paths: Any = None) -> dict[str, Any]:
    path = account_memory_config_path(user_id, paths=paths)
    try:
        raw = path.read_text(encoding="utf-8")
    except (OSError, ValueError):
        return {}
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _write_raw(user_id: int, data: dict[str, Any], *, paths: Any = None) -> None:
    path = account_memory_config_path(user_id, paths=paths)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True)
    fd, tmp_name = tempfile.mkstemp(dir=str(path.parent), prefix=".memory_config-", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(payload)
        os.replace(tmp_name, path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def load_account_extract_config(user_id: int, *, paths: Any = None) -> dict[str, Any]:
    """Account-level extraction settings, defaults filled in."""
    stored = _read_raw(user_id, paths=paths).get("extract")
    stored = stored if isinstance(stored, dict) else {}
    merged = dict(EXTRACT_DEFAULTS)
    for key in _EXTRACT_KEYS:
        if key in stored:
            merged[key] = stored[key]
    return merged


def save_account_extract_config(
    user_id: int,
    patch: dict[str, Any],
    *,
    paths: Any = None,
) -> dict[str, Any]:
    """Merge ``patch`` into the account's extraction settings and persist."""
    data = _read_raw(user_id, paths=paths)
    extract = data.get("extract")
    extract = dict(extract) if isinstance(extract, dict) else {}
    for key in _EXTRACT_KEYS:
        if key in patch:
            extract[key] = patch[key]
    data["extract"] = extract
    _write_raw(user_id, data, paths=paths)
    return load_account_extract_config(user_id, paths=paths)


def load_account_proactive_config(user_id: int, *, paths: Any = None) -> dict[str, Any]:
    """Account-level proactive-care settings, defaults filled in."""
    stored = _read_raw(user_id, paths=paths).get("proactive")
    stored = stored if isinstance(stored, dict) else {}
    merged = dict(PROACTIVE_DEFAULTS)
    for key in _PROACTIVE_KEYS:
        if key in stored:
            merged[key] = stored[key]
    return merged


def save_account_proactive_config(
    user_id: int,
    patch: dict[str, Any],
    *,
    paths: Any = None,
) -> dict[str, Any]:
    """Merge ``patch`` into the account's proactive-care settings and persist."""
    data = _read_raw(user_id, paths=paths)
    proactive = data.get("proactive")
    proactive = dict(proactive) if isinstance(proactive, dict) else {}
    for key in _PROACTIVE_KEYS:
        if key in patch:
            proactive[key] = patch[key]
    data["proactive"] = proactive
    _write_raw(user_id, data, paths=paths)
    return load_account_proactive_config(user_id, paths=paths)


__all__ = [
    "ACCOUNT_MEMORY_CONFIG_FILENAME",
    "EXTRACT_DEFAULTS",
    "PROACTIVE_DEFAULTS",
    "account_memory_config_path",
    "load_account_extract_config",
    "load_account_proactive_config",
    "save_account_extract_config",
    "save_account_proactive_config",
]
