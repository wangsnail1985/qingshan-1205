"""Document inspect/edit endpoints for the DeckCraft / GridCraft / PdfCraft
suite pages (issue list §3.3 / §3.4).

Same contract as the WordCraft flow: the dashboard lists workspace documents
via ``GET /api/office/documents``, creates blank ones with
``POST /api/office/document/new``, reads a document through
``GET /api/office/document``, edits it manually in the suite editor, and saves
through ``POST /api/office/document`` — which applies the same core ops as the
chat tools, guarded by ``expected_sha256`` and a pre-edit snapshot so AI edits
and manual edits converge on one file.
"""

from __future__ import annotations

import hashlib
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from octop.api.common.workspace import file_info_to_dict, require_agent_workspace
from octop.api.deps import current_user, get_server
from octop.infra.office.history import is_history_path, save_snapshot_async
from octop.infra.office.suite import (
    deck_apply,
    deck_inspect,
    grid_apply,
    grid_inspect,
    parse_edits,
    pdf_apply,
    pdf_inspect,
    suite_blank,
    suite_kind_of,
)

router = APIRouter()

_KIND_PATTERNS: dict[str, tuple[str, ...]] = {
    "deck": ("**/*.pptx", "**/*.ppt"),
    "grid": ("**/*.xlsx", "**/*.xlsm", "**/*.xls"),
    "pdf": ("**/*.pdf",),
}


def _safe_rel(path: str) -> str:
    raw = (path or "").replace("\\", "/").strip()
    parts = [part for part in raw.split("/") if part and part != "."]
    if not parts:
        raise HTTPException(status_code=400, detail="path is required")
    if any(part == ".." for part in parts):
        raise HTTPException(status_code=400, detail="path must stay inside the workspace")
    rel = "/".join(parts)
    if is_history_path(rel):
        raise HTTPException(
            status_code=400, detail="cannot touch the office snapshot history directory"
        )
    return rel


def _require_suite_path(path: str) -> tuple[str, str]:
    rel = _safe_rel(path)
    kind = suite_kind_of(rel)
    if kind is None:
        raise HTTPException(
            status_code=400,
            detail="path must be a .pptx/.ppt, .xlsx/.xlsm/.xls or .pdf workspace file",
        )
    return rel, kind


def _normalize_match_path(item: Any, ws: Any) -> str | None:
    raw = item.get("path") if isinstance(item, dict) else getattr(item, "path", None)
    if not raw:
        return None
    storage = str(raw).replace("\\", "/").strip()
    root = str(getattr(ws, "workspace_dir", "") or "").replace("\\", "/").rstrip("/")
    if root and (storage == root or storage.startswith(root + "/")):
        storage = storage[len(root) :]
    storage = storage.lstrip("/")
    if not storage or storage.endswith("/"):
        return None
    parts = [part for part in storage.split("/") if part and part != "."]
    if not parts or any(part == ".." for part in parts):
        return None
    if any(part.startswith(".") for part in parts):
        return None
    return "/".join(parts)


@router.get("/api/office/documents", summary="List workspace documents for a suite app")
async def list_documents(
    agent_id: str,
    kind: str = Query(..., description="deck | grid | pdf"),
    as_user: int | None = None,
    user: Any = Depends(current_user),
    server: Any = Depends(get_server),
) -> dict[str, Any]:
    patterns = _KIND_PATTERNS.get(kind)
    if patterns is None:
        raise HTTPException(status_code=400, detail="kind must be deck | grid | pdf")
    ws = await require_agent_workspace(
        agent_id, user=user, as_user=as_user, server=server, owner_only=True
    )
    found: dict[str, dict[str, Any]] = {}
    for pattern in patterns:
        result = await ws.aglob(pattern, ".")
        for item in getattr(result, "matches", None) or []:
            rel = _normalize_match_path(item, ws)
            if rel is None or suite_kind_of(rel) != kind:
                continue
            row = file_info_to_dict(item)
            if row.get("is_dir"):
                continue
            found[rel] = {
                "path": f"/{rel}",
                "name": rel.rsplit("/", 1)[-1],
                "size": row.get("size"),
                "modified_at": row.get("modified_at"),
            }
    files = sorted(found.values(), key=lambda row: row["name"].lower())
    return {"kind": kind, "files": files}


@router.post("/api/office/document/new", summary="Create a blank suite document")
async def create_document(
    agent_id: str,
    path: str,
    as_user: int | None = None,
    user: Any = Depends(current_user),
    server: Any = Depends(get_server),
) -> dict[str, Any]:
    rel, kind = _require_suite_path(path)
    ws = await require_agent_workspace(
        agent_id, user=user, as_user=as_user, server=server, owner_only=True
    )
    existing = await ws.adownload_bytes(rel)
    if existing is not None:
        raise HTTPException(status_code=409, detail=f"file already exists: /{rel}")
    try:
        data = suite_blank(kind)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"cannot create blank document: {exc}") from exc
    await ws.aupload_bytes(rel, data)
    return {
        "ok": True,
        "kind": kind,
        "path": f"/{rel}",
        "sha256": hashlib.sha256(data).hexdigest(),
    }


@router.post("/api/office/word/new", summary="Create a blank Word document")
async def create_word_document(
    agent_id: str,
    path: str,
    as_user: int | None = None,
    user: Any = Depends(current_user),
    server: Any = Depends(get_server),
) -> dict[str, Any]:
    rel = _safe_rel(path)
    if not rel.lower().endswith(".docx"):
        raise HTTPException(status_code=400, detail="path must end with .docx")
    ws = await require_agent_workspace(
        agent_id, user=user, as_user=as_user, server=server, owner_only=True
    )
    existing = await ws.adownload_bytes(rel)
    if existing is not None:
        raise HTTPException(status_code=409, detail=f"file already exists: /{rel}")
    import io

    from docx import Document

    document = Document()
    buffer = io.BytesIO()
    document.save(buffer)
    data = buffer.getvalue()
    await ws.aupload_bytes(rel, data)
    return {
        "ok": True,
        "kind": "word",
        "path": f"/{rel}",
        "sha256": hashlib.sha256(data).hexdigest(),
    }


@router.get("/api/office/document", summary="Inspect a suite document")
async def inspect_document(
    agent_id: str,
    path: str,
    as_user: int | None = None,
    user: Any = Depends(current_user),
    server: Any = Depends(get_server),
) -> dict[str, Any]:
    io_path, kind = _require_suite_path(path)
    ws = await require_agent_workspace(
        agent_id, user=user, as_user=as_user, server=server, owner_only=True
    )
    blob = await ws.adownload_bytes(io_path)
    if blob is None:
        raise HTTPException(status_code=404, detail=f"file not found: /{io_path}")
    try:
        if kind == "deck":
            info = deck_inspect(blob)
        elif kind == "grid":
            info = grid_inspect(blob)
        else:
            info = pdf_inspect(blob, max_chars=8_000)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    info["path"] = f"/{io_path}"
    info["kind"] = kind
    info["sha256"] = hashlib.sha256(blob).hexdigest()
    return info


class SuiteEditBody(BaseModel):
    ops: list[dict[str, Any]]
    expected_sha256: str | None = None


@router.post("/api/office/document", summary="Apply suite document edits")
async def edit_document(
    body: SuiteEditBody,
    agent_id: str,
    path: str,
    as_user: int | None = None,
    user: Any = Depends(current_user),
    server: Any = Depends(get_server),
) -> dict[str, Any]:
    io_path, kind = _require_suite_path(path)
    ws = await require_agent_workspace(
        agent_id, user=user, as_user=as_user, server=server, owner_only=True
    )
    edits, failure = parse_edits(body.ops)
    if failure:
        raise HTTPException(status_code=400, detail=failure)

    current = await ws.adownload_bytes(io_path)
    if current is None:
        raise HTTPException(status_code=404, detail=f"file not found: /{io_path}")
    current_sha = hashlib.sha256(current).hexdigest()
    if body.expected_sha256 and body.expected_sha256 != current_sha:
        raise HTTPException(
            status_code=409,
            detail=(
                "文件已被 AI 或其他窗口修改，请刷新后重试 "
                f"(expected={body.expected_sha256!r}, current={current_sha!r})"
            ),
        )

    if kind == "deck":
        new_bytes, applied, failure = deck_apply(current, edits)
    elif kind == "grid":
        new_bytes, applied, failure = grid_apply(current, edits)
    else:
        new_bytes, applied, failure = pdf_apply(current, edits)
    if failure:
        raise HTTPException(status_code=422, detail=failure)

    await save_snapshot_async(ws, io_path, current, mode=f"{kind}_manual")
    await ws.aupload_bytes(io_path, new_bytes)
    return {
        "ok": True,
        "path": f"/{io_path}",
        "applied": applied,
        "sha256": hashlib.sha256(new_bytes).hexdigest(),
    }
