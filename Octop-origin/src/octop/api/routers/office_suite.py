"""Document inspect/edit endpoints for the DeckCraft / GridCraft / PdfCraft
suite pages (issue list §3.3 / §3.4).

Same contract as the WordCraft flow: the dashboard reads a workspace document
via ``GET /api/office/document``, edits it manually in the suite editor, and
saves through ``POST /api/office/document`` — which applies the same core ops
as the chat tools, guarded by ``expected_sha256`` and a pre-edit snapshot so
AI edits and manual edits converge on one file.
"""

from __future__ import annotations

import hashlib
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from octop.api.common.workspace import require_agent_workspace
from octop.api.deps import current_user, get_server
from octop.infra.office.history import save_snapshot_async
from octop.infra.office.suite import (
    deck_apply,
    deck_inspect,
    grid_apply,
    grid_inspect,
    parse_edits,
    pdf_apply,
    pdf_inspect,
    suite_kind_of,
)

router = APIRouter()


def _require_suite_path(path: str) -> str:
    kind = suite_kind_of(path.replace("\\", "/"))
    if kind is None:
        raise HTTPException(
            status_code=400,
            detail="path must be a .pptx/.ppt, .xlsx/.xlsm/.xls or .pdf workspace file",
        )
    return kind


@router.get("/api/office/document", summary="Inspect a suite document")
async def inspect_document(
    agent_id: str,
    path: str,
    as_user: int | None = None,
    user: Any = Depends(current_user),
    server: Any = Depends(get_server),
) -> dict[str, Any]:
    kind = _require_suite_path(path)
    ws = await require_agent_workspace(
        agent_id, user=user, as_user=as_user, server=server, owner_only=True
    )
    io_path = path.replace("\\", "/").lstrip("/")
    blob = await ws.adownload_bytes(io_path)
    if blob is None:
        raise HTTPException(status_code=404, detail=f"file not found: {path}")
    try:
        if kind == "deck":
            info = deck_inspect(blob)
        elif kind == "grid":
            info = grid_inspect(blob)
        else:
            info = pdf_inspect(blob, max_chars=8_000)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=422, detail=f"cannot parse document: {exc}") from exc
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
    kind = _require_suite_path(path)
    ws = await require_agent_workspace(
        agent_id, user=user, as_user=as_user, server=server, owner_only=True
    )
    io_path = path.replace("\\", "/").lstrip("/")
    edits, failure = parse_edits(body.ops)
    if failure:
        raise HTTPException(status_code=400, detail=failure)

    current = await ws.adownload_bytes(io_path)
    if current is None:
        raise HTTPException(status_code=404, detail=f"file not found: {path}")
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
