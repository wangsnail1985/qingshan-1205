"""Chat tools for DeckCraft (pptx) / GridCraft (xlsx) / PdfCraft (pdf).

Same safety rails as the WordCraft docx tools: ``base_sha256`` optimistic
lock, automatic ``.office-history`` snapshots, workspace-relative paths.
Text/structure reading is exposed so the model can plan edits before writing.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from typing import Annotated, Any

from langchain_core.tools import StructuredTool
from langgraph.config import get_config
from pydantic import Field

from octop.infra.office.history import is_history_path, save_snapshot_async
from octop.infra.office.suite import (
    deck_inspect,
    grid_inspect,
    parse_edits,
    pdf_inspect,
    suite_kind_of,
    suite_write,
)

DECK_READ = "deck_read_pptx"
DECK_EDIT = "deck_edit_pptx"
GRID_READ = "grid_read_xlsx"
GRID_EDIT = "grid_edit_xlsx"
PDF_READ = "pdf_read_pdf"
PDF_EDIT = "pdf_edit_pdf"

_MAX_TEXT_CHARS = 60_000


def _err(message: str) -> str:
    return json.dumps({"error": message}, ensure_ascii=False)


def _tool_ctx(workspace_for: Callable[[str], Any]) -> tuple[Any, str]:
    cfg = get_config().get("configurable") or {}
    agent_id = str(cfg.get("agent_id") or "").strip()
    if not agent_id:
        raise ValueError("missing configurable.agent_id")
    if cfg.get("user") is None:
        raise ValueError("missing configurable.user")
    ws = workspace_for(agent_id)
    if ws is None:
        raise ValueError("workspace is not available for this agent")
    return ws, agent_id


def _suite_rel_path(path: str, *, agent_id: str, expect: str) -> str:
    raw = (path or "").strip().replace("\\", "/")
    if raw.lower().startswith("file://"):
        raw = raw[7:]
    lower = raw.lower()
    for marker in (
        f"/.octop/agents/{agent_id.lower()}/",
        f".octop/agents/{agent_id.lower()}/",
    ):
        idx = lower.rfind(marker)
        if idx >= 0:
            raw = raw[idx + len(marker) :]
            break
    raw = raw.lstrip("/")
    parts = [part for part in raw.split("/") if part]
    if not parts:
        raise ValueError("path is required")
    if any(part == ".." for part in parts):
        raise ValueError("path must stay inside the workspace")
    rel = "/".join(parts)
    if is_history_path(rel):
        raise ValueError("cannot touch the office snapshot history directory")
    if suite_kind_of(rel) != expect:
        raise ValueError(f"{expect} tools only handle this app's file format; got {rel!r}")
    return rel


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def build_suite_tools(*, workspace_for: Callable[[str], Any]) -> list[StructuredTool]:
    async def deck_read_pptx(
        path: Annotated[
            str,
            Field(description="Path of the .pptx file in the workspace, e.g. '/slides.pptx'"),
        ],
    ) -> str:
        try:
            ws, agent_id = _tool_ctx(workspace_for)
            rel = _suite_rel_path(path, agent_id=agent_id, expect="deck")
            data = await ws.adownload_bytes(rel)
            if data is None:
                return _err(f"file not found: {path}")
            info = deck_inspect(data)
            info["path"] = f"/{rel}"
            info["sha256"] = _sha256(data)
            text = json.dumps(info, ensure_ascii=False)
            if len(text) > _MAX_TEXT_CHARS:
                return _err("deck too large to read in one call; ask for specific slides")
            return text
        except Exception as exc:  # noqa: BLE001
            return _err(str(exc))

    async def deck_edit_pptx(
        path: Annotated[
            str,
            Field(description="Path of the .pptx file in the workspace"),
        ],
        edits: Annotated[
            str,
            Field(
                description=(
                    "JSON array of slide ops applied in order: "
                    '{"op": "add_slide", "title": "...", "body": ["line", ...]}; '
                    '{"op": "set_slide_text", "slide": n, "title": "...", "body": [...]}; '
                    '{"op": "set_shape_text", "slide": n, "shape_id": id, "text": "..."}; '
                    '{"op": "update_shape", "slide": n, "shape_id": id, "text": "...", "left": emu, "top": emu, "width": emu, "height": emu}; '
                    '{"op": "add_textbox", "slide": n, "text": "...", "left": emu, "top": emu, "width": emu, "height": emu, "font_size": 24}; '
                    '{"op": "delete_shape", "slide": n, "shape_id": id}; '
                    '{"op": "set_notes", "slide": n, "text": "..."}; '
                    '{"op": "delete_slide", "slide": n}; '
                    '{"op": "duplicate_slide", "slide": n}; '
                    '{"op": "move_slide", "slide": n, "to": m}. '
                    "shape_id comes from deck_read_pptx shapes; geometry is in EMU. "
                    "Pass base_sha256 from deck_read_pptx to detect concurrent edits."
                )
            ),
        ],
        base_sha256: Annotated[str | None, Field(description="sha256 from deck_read_pptx")] = None,
    ) -> str:
        try:
            ws, agent_id = _tool_ctx(workspace_for)
            rel = _suite_rel_path(path, agent_id=agent_id, expect="deck")
            edits_list, failure = parse_edits(edits)
            if failure:
                return _err(failure)
            return await suite_write(
                ws, rel, edits_list, base_sha256=base_sha256, mode="deck_edit"
            )
        except Exception as exc:  # noqa: BLE001
            return _err(str(exc))

    async def grid_read_xlsx(
        path: Annotated[
            str,
            Field(description="Path of the workbook in the workspace, e.g. '/data.xlsx'"),
        ],
    ) -> str:
        try:
            ws, agent_id = _tool_ctx(workspace_for)
            rel = _suite_rel_path(path, agent_id=agent_id, expect="grid")
            data = await ws.adownload_bytes(rel)
            if data is None:
                return _err(f"file not found: {path}")
            info = grid_inspect(data, max_rows=100, max_cols=40)
            info["path"] = f"/{rel}"
            info["sha256"] = _sha256(data)
            text = json.dumps(info, ensure_ascii=False)
            if len(text) > _MAX_TEXT_CHARS:
                return _err("workbook too large to read in one call; target specific sheets")
            return text
        except Exception as exc:  # noqa: BLE001
            return _err(str(exc))

    async def grid_edit_xlsx(
        path: Annotated[
            str,
            Field(description="Path of the workbook in the workspace"),
        ],
        edits: Annotated[
            str,
            Field(
                description=(
                    "JSON array of sheet ops applied in order: "
                    '{"op": "set_cells", "sheet": "Sheet1", "cells": {"B3": "text", "C4": 42, "D5": "=SUM(A1:A5)"}}; '
                    '{"op": "add_row", "sheet": "Sheet1", "values": ["a", 2]}; '
                    '{"op": "insert_row", "sheet": "Sheet1", "index": 3, "values": [...]}; '
                    '{"op": "delete_row", "sheet": "Sheet1", "index": 3}; '
                    '{"op": "add_col", "sheet": "Sheet1", "values": ["header", ...]}; '
                    '{"op": "delete_col", "sheet": "Sheet1", "index": 2}; '
                    '{"op": "set_style", "sheet": "Sheet1", "cells": {"A1": {"bold": true, "italic": false, "align": "center", "fill": "FFF2CC", "color": "FF0000", "numberFormat": "0.00"}}}; '
                    '{"op": "add_sheet", "name": "New"}; '
                    '{"op": "rename_sheet", "from": "Old", "to": "New"}; '
                    '{"op": "delete_sheet", "name": "Old"}. '
                    "Pass base_sha256 from grid_read_xlsx to detect concurrent edits."
                )
            ),
        ],
        base_sha256: Annotated[str | None, Field(description="sha256 from grid_read_xlsx")] = None,
    ) -> str:
        try:
            ws, agent_id = _tool_ctx(workspace_for)
            rel = _suite_rel_path(path, agent_id=agent_id, expect="grid")
            edits_list, failure = parse_edits(edits)
            if failure:
                return _err(failure)
            return await suite_write(
                ws, rel, edits_list, base_sha256=base_sha256, mode="grid_edit"
            )
        except Exception as exc:  # noqa: BLE001
            return _err(str(exc))

    async def pdf_read_pdf(
        path: Annotated[
            str,
            Field(description="Path of the PDF in the workspace, e.g. '/doc.pdf'"),
        ],
    ) -> str:
        try:
            ws, agent_id = _tool_ctx(workspace_for)
            rel = _suite_rel_path(path, agent_id=agent_id, expect="pdf")
            data = await ws.adownload_bytes(rel)
            if data is None:
                return _err(f"file not found: {path}")
            info = pdf_inspect(data)
            info["path"] = f"/{rel}"
            info["sha256"] = _sha256(data)
            return json.dumps(info, ensure_ascii=False)
        except Exception as exc:  # noqa: BLE001
            return _err(str(exc))

    async def pdf_edit_pdf(
        path: Annotated[
            str,
            Field(description="Path of the PDF in the workspace"),
        ],
        edits: Annotated[
            str,
            Field(
                description=(
                    "JSON array of page ops applied in order (1-based pages): "
                    '{"op": "delete_pages", "pages": [2, 5]}; '
                    '{"op": "rotate", "pages": "all" | [1, 3], "degrees": 90}; '
                    '{"op": "reorder_pages", "order": [2, 1, 3]}; '
                    '{"op": "keep_pages", "pages": [1, 3]}; '
                    '{"op": "merge", "path": "/other.pdf", "after": 0 (insert other PDF after page n; 0 = front)}; '
                    '{"op": "replace_text", "find": "old", "replace": "new", "pages": "all" | [1]}; '
                    '{"op": "add_text", "page": 1, "text": "note", "x": 72, "y": 90, "font_size": 14}; '
                    '{"op": "fix_fonts"} (re-embed CJK text typed in PdfCraft that renders as "?"); '
                    '{"op": "add_text_in_annot", "text": "你好", "annot_type": "Square", "color": [0.89, 0.13, 0.13], "nth": 1} drops text centered inside an annotation the user drew — preferred over manual x/y for filling drawn boxes}. '
                    "add_text/replace_text embed a CJK font: Chinese text works directly and "
                    "pdf_read_pdf reads it back correctly. To fill text inside a box the user "
                    "drew, locate it first via pdf_read_pdf pageDetails.annotations (rect/type/"
                    "color per annotation), then aim x/y inside that rect. Verify with one "
                    "pdf_read_pdf after writing; if a write fails three times, stop and tell "
                    "the user instead of retrying further. "
                    "Pass base_sha256 from pdf_read_pdf to detect concurrent edits."
                )
            ),
        ],
        base_sha256: Annotated[str | None, Field(description="sha256 from pdf_read_pdf")] = None,
    ) -> str:
        try:
            ws, agent_id = _tool_ctx(workspace_for)
            rel = _suite_rel_path(path, agent_id=agent_id, expect="pdf")
            edits_list, failure = parse_edits(edits)
            if failure:
                return _err(failure)

            async def resolve_other(other: str) -> bytes | None:
                other_rel = _suite_rel_path(other, agent_id=agent_id, expect="pdf")
                return await ws.adownload_bytes(other_rel)

            return await suite_write(
                ws,
                rel,
                edits_list,
                base_sha256=base_sha256,
                mode="pdf_edit",
                resolve_other=resolve_other,
            )
        except Exception as exc:  # noqa: BLE001
            return _err(str(exc))

    return [
        StructuredTool.from_function(coroutine=deck_read_pptx, name=DECK_READ, description=(
            "Read a .pptx deck in the workspace: slides with title/body/notes plus "
            "sha256. Always read before deck_edit_pptx."
        )),
        StructuredTool.from_function(coroutine=deck_edit_pptx, name=DECK_EDIT, description=(
            "Edit a .pptx deck in the workspace (add/set/delete/duplicate slides, "
            "set notes). Format-preserving in-place edit with automatic snapshot "
            "(undo via office_list_versions / office_restore_docx)."
        )),
        StructuredTool.from_function(coroutine=grid_read_xlsx, name=GRID_READ, description=(
            "Read a workbook (.xlsx) in the workspace: sheets with a value grid "
            "(capped) plus sha256. Always read before grid_edit_xlsx."
        )),
        StructuredTool.from_function(coroutine=grid_edit_xlsx, name=GRID_EDIT, description=(
            "Edit a workbook (.xlsx) in the workspace: set cells (values and = "
            "formulas), add rows/sheets, rename/delete sheets. In-place edit with "
            "automatic snapshot. Note: charts/images inside the workbook may be "
            "dropped by the writer library."
        )),
        StructuredTool.from_function(coroutine=pdf_read_pdf, name=PDF_READ, description=(
            "Read a PDF in the workspace: page count + extracted text (capped) "
            "plus sha256. Always read before pdf_edit_pdf."
        )),
        StructuredTool.from_function(coroutine=pdf_edit_pdf, name=PDF_EDIT, description=(
            "Edit a workspace PDF: delete / rotate / reorder pages, merge another "
            "workspace PDF, find-and-replace text in the text layer, add text. "
            "In-place edit with automatic snapshot."
        )),
    ]
