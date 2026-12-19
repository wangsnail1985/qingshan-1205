"""Built-in LangChain tools for editing WordCraft documents in the workspace.

The dashboard's WordCraft editor reads/writes the same workspace files through
``/workspace/stat`` and ``/workspace/binary``. WordCraft opens/saves ``.docx``,
``.odt``, ``.rtf``, ``.html``, ``.md``, ``.tex`` and ``.txt`` (and imports
legacy ``.doc``); these tools expose any of those files to the chat agent as
Markdown so AI edits and manual edits converge on the same file.

Safety (issue list §1.1 / §1.2):

- ``mode`` defaults to ``append`` — it never drops existing content.
- ``mode="rewrite"`` rebuilds the document from Markdown and loses pictures,
  headers/footers, comments and complex styling; the tool description warns
  about it and every rewrite result carries a ``warning`` field.
- ``base_sha256`` gives the update an optimistic lock: the tool re-downloads
  the file, compares the hash with the one ``office_read_docx`` reported, and
  refuses to write when the file changed in between (user saved meanwhile),
  so the model must re-read and merge instead of silently overwriting.
"""

from __future__ import annotations

import hashlib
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

_REWRITE_WARNING = (
    "rewrite rebuilt the document from Markdown: pictures, headers/footers, "
    "comments, tracked changes and complex styling that the Markdown form "
    "cannot express have been dropped."
)

_READ_DESC = (
    "Read a WordCraft-openable document in the workspace (.docx, .odt, .rtf, "
    ".html, .md, .tex, .txt; legacy .doc is read-only) and return its content as "
    "Markdown (headings, lists, tables, bold/italic where supported). Use this "
    "instead of read_file for those document formats. Always read a document "
    "before editing it, because the user may have changed it in the WordCraft "
    "editor. The result includes a `sha256` — pass it as `base_sha256` to "
    "office_update_docx so concurrent user edits are detected."
)
_UPDATE_DESC = (
    "Edit a WordCraft document in the workspace (.docx, .odt, .rtf, .html, .md, "
    ".tex, .txt). Modes: `append` (default) adds Markdown `content` to the end "
    "and keeps everything; `rewrite` rebuilds the whole document from `content` "
    "and LOSES pictures, headers/footers, comments and complex styling — use it "
    "only when the user explicitly asks to replace the entire content. Pass "
    "`base_sha256` from the office_read_docx result: when the file changed since "
    "the read (user saved in the editor), the write is refused and you must "
    "re-read and merge. When the system context names a WordCraft document that "
    "is currently open and the user asks you to write or revise a "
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


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _docx_rich_content(data: bytes) -> list[str]:
    """Names of rich features a Markdown rebuild cannot preserve (best effort)."""
    features: list[str] = []
    if extension_of("x.docx") != "docx":
        return features
    try:
        from docx import Document
        from io import BytesIO

        document = Document(BytesIO(data))
        if document.inline_shapes:
            features.append("pictures")
        if document.parts and any(
            part.partname.endswith(("/header1.xml", "/footer1.xml"))
            or "/header" in str(part.partname)
            or "/footer" in str(part.partname)
            for part in document.parts
        ):
            features.append("headers/footers")
        comments_part = getattr(document, "comments", None)
        if comments_part is not None and len(list(comments_part)) > 0:
            features.append("comments")
    except Exception:  # noqa: BLE001 - pre-check is best effort
        return features
    return features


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
                    "sha256": _sha256(data),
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
                description=(
                    "'append' (default) adds content to the end keeping everything; "
                    "'rewrite' rebuilds the whole document from content and loses "
                    "pictures/headers/comments — only on explicit user request"
                )
            ),
        ] = "append",
        base_sha256: Annotated[
            str | None,
            Field(
                description=(
                    "sha256 from the office_read_docx result; the write is refused "
                    "when the file changed since that read"
                )
            ),
        ] = None,
    ) -> str:
        try:
            ws, agent_id = _tool_ctx(workspace_for)
            rel = _office_rel_path(path, agent_id=agent_id)
            picked = (mode or "append").strip().lower()
            if picked == "replace":
                # Legacy alias from earlier prompts/models: same semantics as rewrite.
                picked = "rewrite"
            if picked not in ("append", "rewrite"):
                return _err("mode must be 'append' or 'rewrite'")

            # Optimistic lock (issue §1.2): compare against the current on-disk
            # bytes right before writing so a user save in the editor in between
            # is detected instead of silently overwritten.
            current = await ws.adownload_bytes(rel)
            current_sha = _sha256(current) if current is not None else ""
            if base_sha256 and current and base_sha256.strip() != current_sha:
                return _err(
                    "conflict: the file changed since your office_read_docx "
                    f"(base_sha256={base_sha256.strip()!r}, current={current_sha!r}). "
                    "Re-read it with office_read_docx and merge your changes into "
                    "the latest content instead of overwriting."
                )

            warning: str | None = None
            if picked == "rewrite":
                if current and extension_of(rel) == "docx":
                    lost = _docx_rich_content(current)
                    if lost:
                        warning = (
                            f"rewrite dropped {', '.join(lost)} present in the "
                            "original document. " + _REWRITE_WARNING
                        )
                    else:
                        warning = _REWRITE_WARNING
                else:
                    warning = _REWRITE_WARNING
                new_bytes = from_markdown(rel, content)
            else:
                new_bytes = append_markdown(rel, current or b"", content)
            await ws.aupload_bytes(rel, new_bytes)
            result: dict[str, Any] = {
                "ok": True,
                "path": f"/{rel}",
                "format": extension_of(rel),
                "mode": picked,
                "size": len(new_bytes),
            }
            if warning:
                result["warning"] = warning
            return _ok(result)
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
