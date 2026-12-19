"""Snapshot history for WordCraft workspace documents (issue list §1.3).

Before an AI write (``office_update_docx`` / ``office_apply_edits``) the
current on-disk bytes are copied to ``.office-history/<rel>/<ts>-<sha8>.bin``
with an ``index.json`` listing the kept versions (newest first, cap
``MAX_VERSIONS``). ``office_list_versions`` / ``office_restore_docx`` let the
user undo an AI edit by asking the agent in chat. Snapshot failures are best
effort and never block the actual write.
"""

from __future__ import annotations

import hashlib
import json
import time
from typing import Any

MAX_VERSIONS = 10
HISTORY_DIR = ".office-history"
_INDEX_NAME = "index.json"


def _safe_rel(rel: str) -> str:
    """Workspace-relative path → safe sub-path under the history dir."""
    cleaned = rel.replace("\\", "/").lstrip("/")
    parts = [part for part in cleaned.split("/") if part and part not in (".", "..")]
    return "/".join(parts) or "unknown"


def history_base(rel: str) -> str:
    return f"{HISTORY_DIR}/{_safe_rel(rel)}"


def is_history_path(rel: str) -> bool:
    """Whether *rel* lives inside the history dir (office tools refuse these)."""
    normalized = rel.replace("\\", "/").lstrip("/")
    return normalized == HISTORY_DIR or normalized.startswith(f"{HISTORY_DIR}/")


def _full_sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _load_index(ws: Any, base: str) -> list[dict[str, Any]]:
    try:
        raw = ws.read_text(f"{base}/{_INDEX_NAME}")
    except Exception:  # noqa: BLE001 - missing index starts fresh
        return []
    if not isinstance(raw, str) or not raw.strip():
        return []
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, list) else []
    except Exception:  # noqa: BLE001 - corrupt index starts fresh
        return []


async def save_snapshot_async(ws: Any, rel: str, data: bytes, *, mode: str) -> int:
    """Store *data* as a pre-edit snapshot of *rel*. Returns kept version count."""
    try:
        base = history_base(rel)
        sha = _full_sha(data)[:8]
        ts = time.strftime("%Y%m%d-%H%M%S")
        name = f"{ts}-{sha}.bin"

        versions = _load_index(ws, base)
        await ws.aupload_bytes(f"{base}/{name}", data)
        versions.insert(
            0,
            {"file": name, "ts": ts, "sha256": _full_sha(data), "mode": mode, "size": len(data)},
        )
        kept = versions[:MAX_VERSIONS]
        dropped = versions[MAX_VERSIONS:]
        ws.write_text(f"{base}/{_INDEX_NAME}", json.dumps(kept, ensure_ascii=False))
        for item in dropped:
            stale = str(item.get("file") or "")
            if stale:
                try:
                    await ws.adelete(f"{base}/{stale}")
                except Exception:  # noqa: BLE001 - orphan files are harmless
                    pass
        return len(kept)
    except Exception:  # noqa: BLE001 - snapshot is best effort
        return 0


def list_versions(ws: Any, rel: str) -> list[dict[str, Any]]:
    return _load_index(ws, history_base(rel))


async def restore_version_async(
    ws: Any, rel: str, file: str
) -> dict[str, Any] | None:
    """Restore the snapshot stored at ``file`` (an index entry name).

    Matches on the full snapshot file name rather than the second-resolution
    ``ts``: two snapshots taken within the same second (e.g. an append write
    immediately followed by a pre-restore snapshot) share a ts but never a
    file name.
    """
    base = history_base(rel)
    safe = file.replace("\\", "/").split("/")[-1]
    if not safe.endswith(".bin"):
        return None
    for item in list_versions(ws, rel):
        if item.get("file") != safe:
            continue
        blob = await ws.adownload_bytes(f"{base}/{safe}")
        if blob is None:
            return None
        await ws.aupload_bytes(rel, blob)
        return {"ts": item.get("ts"), "file": safe, "size": len(blob), "sha256": item.get("sha256")}
    return None
    return None


