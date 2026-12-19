"""Built-in LangChain tools for editing WordCraft documents in the workspace.

The dashboard's WordCraft editor reads/writes the same workspace files through
``/workspace/stat`` and ``/workspace/binary``. WordCraft opens/saves ``.docx``,
``.odt``, ``.rtf``, ``.html``, ``.md``, ``.tex`` and ``.txt`` (and imports
legacy ``.doc``); these tools expose any of those files to the chat agent as
Markdown so AI edits and manual edits converge on the same file.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Annotated, Any

from langchain_core.tools import StructuredTool
from langgraph.config import get_config
from pydantic import Field

from octop.infra.office.formats import (
    SUPPORTED_EXTENSIONS_LABEL,
    append_markdown,
    extension_of,
    from_markdown,
    is_wordcraft_document,
    to_markdown,
)

OFFICE_READ_DOCX = "office_read_docx"
OFFICE_UPDATE_DOCX = "office_update_docx"

_MAX_READ_CHARS = 200_000

_READ_DESC = (
    "Read a WordCraft-openable document in the workspace (.docx, .odt, .rtf, "
    ".html, .md, .tex, .txt; legacy .doc is read-only) and return its content as "
    "Markdown (headings, lists, tables, bold/italic where supported). Use this "
    "instead of read_file for those document formats. Always read a document "
    "before editing it, because the user may have changed it in the WordCraft "
    "editor."
)
_UPDATE_DESC = (
    "Edit a WordCraft document in the workspace (.docx, .odt, .rtf, .html, .md, "
    ".tex, .txt). `mode='replace'` rebuilds the document from Markdown `content` "
    "(simple formatting only; images/colors may be simplified). `mode='append'` "
    "adds the Markdown `content` to the end while keeping existing content. "
    "Legacy .doc is import-only in WordCraft: read works, but updating it is "
    "refused; ask the user to save it as .docx first. Read the document with "
    "office_read_docx first. When the system context names a WordCraft document "
    "that is currently open and the user asks you to write or revise a "
    "document/essay/report, write the result into that exact file path with this "
    "tool so the editor refreshes instead of only replying with the text."
)


def _ok(data: Any) -> str:
    return json.dumps(data, ensure_ascii=False, indent=2)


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


def _office_rel_path(path: str, *, agent_id: str) -> str:
    """Normalize a model-supplied path to a workspace-relative WordCraft document path."""
    raw = (path or "").strip().replace("\\", "/")
    if raw.lower().startswith("file://"):
        raw = raw[7:]
    # Collapse host-absolute agent paths to their workspace-relative suffix.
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
    if parts[0] == "_builtin_skills" or (
        len(parts) > 1 and parts[0] == ".octop" and parts[1] == "_builtin_skills"
    ):
        raise ValueError("cannot modify _builtin_skills")
    rel = "/".join(parts)
    if not is_wordcraft_document(rel):
        raise ValueError(
            "office tools only handle WordCraft document formats "
            f"({SUPPORTED_EXTENSIONS_LABEL}); use read_file/edit_file for other files"
        )
    return rel


def build_office_tools(*, workspace_for: Callable[[str], Any]) -> list[StructuredTool]:
    """Return WordCraft document read/update tools wired via ``HarnessAgentConfig.tools``."""

    async def office_read_docx(
        path: Annotated[
            str,
            Field(
                description=(
                    "Path of a WordCraft document in the workspace, e.g. "
                    "'/report.docx', '/notes.md', '/slides.odt'"
                )
            ),
        ],
    ) -> str:
        try:
            ws, agent_id = _tool_ctx(workspace_for)
            rel = _office_rel_path(path, agent_id=agent_id)
            data = await ws.adownload_bytes(rel)
            if data is None:
                return _err(f"file not found: {path}")
            markdown = to_markdown(rel, data)
            truncated = len(markdown) > _MAX_READ_CHARS
            if truncated:
                markdown = markdown[:_MAX_READ_CHARS]
            return _ok(
                {
                    "path": f"/{rel}",
                    "format": extension_of(rel),
                    "size": len(data),
                    "markdown": markdown,
                    "truncated": truncated,
                }
            )
        except Exception as exc:  # noqa: BLE001 - tool errors are returned to the model
            return _err(str(exc))

    async def office_update_docx(
        path: Annotated[
            str,
            Field(
                description=(
                    "Path of a WordCraft document in the workspace, e.g. "
                    "'/report.docx', '/notes.md', '/slides.odt'"
                )
            ),
        ],
        content: Annotated[
            str,
            Field(description="Markdown content to write into the document"),
        ],
        mode: Annotated[
            str,
            Field(
                description="'replace' rewrites the document from content; 'append' adds content to the end"
            ),
        ] = "replace",
    ) -> str:
        try:
            ws, agent_id = _tool_ctx(workspace_for)
            rel = _office_rel_path(path, agent_id=agent_id)
            picked = (mode or "replace").strip().lower()
            if picked == "replace":
                new_bytes = from_markdown(rel, content)
            elif picked == "append":
                existing = await ws.adownload_bytes(rel)
                new_bytes = append_markdown(rel, existing or b"", content)
            else:
                return _err("mode must be 'replace' or 'append'")
            await ws.aupload_bytes(rel, new_bytes)
            return _ok(
                {
                    "ok": True,
                    "path": f"/{rel}",
                    "format": extension_of(rel),
                    "mode": picked,
                    "size": len(new_bytes),
                }
            )
        except Exception as exc:  # noqa: BLE001 - tool errors are returned to the model
            return _err(str(exc))

    return [
        StructuredTool.from_function(
            coroutine=office_read_docx,
            name=OFFICE_READ_DOCX,
            description=_READ_DESC,
        ),
        StructuredTool.from_function(
            coroutine=office_update_docx,
            name=OFFICE_UPDATE_DOCX,
            description=_UPDATE_DESC,
        ),
    ]
