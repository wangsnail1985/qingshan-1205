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
import re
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
from octop.infra.office.history import (
    is_history_path,
    list_versions,
    restore_version_async,
    save_snapshot_async,
)

OFFICE_READ_DOCX = "office_read_docx"
OFFICE_UPDATE_DOCX = "office_update_docx"
OFFICE_APPLY_EDITS = "office_apply_edits"
OFFICE_LIST_VERSIONS = "office_list_versions"
OFFICE_RESTORE_DOCX = "office_restore_docx"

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
    if is_history_path(rel):
        raise ValueError("cannot touch the office snapshot history directory")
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


def _norm_text(value: str) -> str:
    """Whitespace-insensitive text for paragraph matching."""
    return re.sub(r"\s+", "", value or "")


def _iter_doc_paragraphs(document: Any) -> list[Any]:
    """All body paragraphs, including those inside tables (one level of nesting)."""
    paragraphs = list(document.paragraphs)
    for table in document.tables:
        for row in table.rows:
            for cell in row.cells:
                paragraphs.extend(cell.paragraphs)
    return paragraphs


def _strip_runs(paragraph: Any) -> Any:
    """Remove a paragraph's runs/hyperlinks, keeping its pPr (style, numbering)."""
    for child in list(paragraph._element):
        tag = child.tag.split("}")[-1]
        if tag in ("r", "hyperlink", "smartTag", "sdt", "ins", "del"):
            paragraph._element.remove(child)
    return paragraph


def _copy_run_format(source_run: Any, target_run: Any) -> None:
    """Carry the source run's rPr (font/size/bold...) onto the target run."""
    rpr = getattr(source_run._element, "rPr", None)
    if rpr is not None:
        target_run._element.insert(0, deepcopy(rpr))


def _apply_docx_edits(
    data: bytes, edits: list[Any]
) -> tuple[bytes, int, str | None]:
    """Apply paragraph-level edits in place; returns (bytes, applied, failure).

    A failure (unknown/ambiguous find, bad op) aborts the whole batch without
    writing, so the model can correct and retry against the original content.
    """
    from copy import deepcopy
    from io import BytesIO

    from docx import Document
    from docx.oxml.ns import qn

    try:
        document = Document(BytesIO(data))
    except Exception as exc:  # noqa: BLE001
        return b"", 0, f"cannot parse .docx: {exc}"

    paragraphs = _iter_doc_paragraphs(document)

    def find_unique(find: str) -> tuple[Any | None, str | None]:
        needle = _norm_text(find)
        if not needle:
            return None, "`find` is empty"
        hits = [para for para in paragraphs if needle in _norm_text(para.text)]
        if len(hits) == 0:
            return None, f"no paragraph matches find={find!r}"
        if len(hits) > 1:
            previews = " | ".join(h.text[:40] for h in hits[:3])
            return None, (
                f"find={find!r} matches {len(hits)} paragraphs (need unique): {previews}"
            )
        return hits[0], None

    applied = 0
    for index, edit in enumerate(edits):
        if not isinstance(edit, dict):
            return b"", applied, f"edits[{index}] is not an object"
        op = str(edit.get("op") or "").strip().lower()
        text = str(edit.get("text") or "")

        if op == "append":
            paragraph = document.add_paragraph()
            paragraph.add_run(text)
            applied += 1
            continue

        find = str(edit.get("find") or "")
        target, failure = find_unique(find)
        if failure:
            return b"", applied, f"edits[{index}]: {failure}"

        if op == "replace":
            first_run = target.runs[0] if target.runs else None
            _strip_runs(target)
            run = target.add_run(text)
            if first_run is not None:
                _copy_run_format(first_run, run)
            applied += 1
            continue

        if op == "insert_after":
            new_element = deepcopy(target._element)
            # keep pPr, drop content runs
            for child in list(new_element):
                tag = child.tag.split("}")[-1]
                if tag in ("r", "hyperlink", "smartTag", "sdt", "ins", "del"):
                    new_element.remove(child)
            run_element = new_element.makeelement(qn("w:r"), {})
            text_element = run_element.makeelement(qn("w:t"), {})
            text_element.set(qn("xml:space"), "preserve")
            text_element.text = text
            run_element.append(text_element)
            # copy formatting from the target's first run when present
            if target.runs:
                rpr = getattr(target.runs[0]._element, "rPr", None)
                if rpr is not None:
                    run_element.insert(0, deepcopy(rpr))
            new_element.append(run_element)
            target._element.addnext(new_element)
            applied += 1
            continue

        return b"", applied, (
            f"edits[{index}]: unknown op {op!r} (replace | insert_after | append)"
        )

    if applied == 0:
        return b"", 0, "no edits were applied"

    buffer = BytesIO()
    document.save(buffer)
    return buffer.getvalue(), applied, None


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

            # Pre-edit snapshot (issue 1.3): undo via office_list_versions +
            # office_restore_docx. Best effort; failures never block the write.
            if current:
                await save_snapshot_async(ws, rel, current, mode=picked)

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

    _APPLY_EDITS_DESC = (
        "Make surgical, format-preserving edits to a .docx in the workspace "
        "(issue list 3.1): unlike office_update_docx(rewrite), the original "
        "file is edited in place, so pictures, headers/footers, comments and "
        "tables are all preserved. `edits` is a JSON array of operations "
        "applied in order: "
        '{"op": "replace", "find": "<existing paragraph text (full text or a '
        'unique prefix)>", "text": "<new paragraph plain text>"} rewrites one '
        "paragraph; "
        '{"op": "insert_after", "find": "...", "text": "..."} inserts a new '
        "paragraph after the match; "
        '{"op": "append", "text": "..."} adds a paragraph at the end. '
        "Paragraph matches are whitespace-insensitive and must be unique (an "
        "ambiguous or missing `find` fails the whole call without writing). "
        "`find`/`text` are plain text (no Markdown syntax). Pass `base_sha256` "
        "from office_read_docx to detect concurrent user edits. A pre-edit "
        "snapshot is saved automatically (undo via office_list_versions + "
        "office_restore_docx). .docx only - other formats: use "
        "office_update_docx(append)."
    )

    async def office_apply_edits(
        path: Annotated[
            str,
            Field(description="Path of the .docx file in the workspace, e.g. '/report.docx'"),
        ],
        edits: Annotated[
            str,
            Field(description="JSON array of edit operations (see description)"),
        ],
        base_sha256: Annotated[
            str | None,
            Field(description="sha256 from office_read_docx; refuse on mismatch"),
        ] = None,
    ) -> str:
        try:
            ws, agent_id = _tool_ctx(workspace_for)
            rel = _office_rel_path(path, agent_id=agent_id)
            if extension_of(rel) != "docx":
                return _err(
                    "office_apply_edits works on .docx only (format-preserving). "
                    "For other formats use office_update_docx(append)."
                )
            try:
                parsed = json.loads(edits)
            except Exception as exc:  # noqa: BLE001
                return _err(f"edits is not valid JSON: {exc}")
            if not isinstance(parsed, list) or not parsed:
                return _err("edits must be a non-empty JSON array")

            current = await ws.adownload_bytes(rel)
            if current is None:
                return _err(f"file not found: {path}")
            current_sha = _sha256(current)
            if base_sha256 and base_sha256.strip() != current_sha:
                return _err(
                    "conflict: the file changed since your office_read_docx "
                    f"(base_sha256={base_sha256.strip()!r}, current={current_sha!r}). "
                    "Re-read it and rebuild the edits against the latest content."
                )

            new_bytes, applied, failure = _apply_docx_edits(current, parsed)
            if failure:
                return _err(failure)

            await save_snapshot_async(ws, rel, current, mode="apply_edits")
            await ws.aupload_bytes(rel, new_bytes)
            return _ok(
                {
                    "ok": True,
                    "path": f"/{rel}",
                    "applied": applied,
                    "base_sha256": current_sha,
                }
            )
        except Exception as exc:  # noqa: BLE001 - tool errors are returned to the model
            return _err(str(exc))

    async def office_list_versions(
        path: Annotated[
            str,
            Field(description="Path of the workspace document, e.g. '/report.docx'"),
        ],
    ) -> str:
        try:
            ws, agent_id = _tool_ctx(workspace_for)
            rel = _office_rel_path(path, agent_id=agent_id)
            versions = list_versions(ws, rel)
            return _ok(
                {
                    "path": f"/{rel}",
                    "versions": versions[:10],
                    "hint": "pass a version's `file` to office_restore_docx to undo; newest-first",
                }
            )
        except Exception as exc:  # noqa: BLE001
            return _err(str(exc))

    async def office_restore_docx(
        path: Annotated[
            str,
            Field(description="Path of the workspace document, e.g. '/report.docx'"),
        ],
        file: Annotated[
            str,
            Field(
                description=(
                    "Snapshot file name from office_list_versions "
                    "(e.g. '20261219-103015-ab12cd34.bin'); identifies the "
                    "version exactly even when two snapshots share a second"
                )
            ),
        ],
    ) -> str:
        try:
            ws, agent_id = _tool_ctx(workspace_for)
            rel = _office_rel_path(path, agent_id=agent_id)
            current = await ws.adownload_bytes(rel)
            if current:
                await save_snapshot_async(ws, rel, current, mode="pre_restore")
            restored = await restore_version_async(ws, rel, file)
            if restored is None:
                return _err(
                    f"no snapshot named {file!r}; call office_list_versions first"
                )
            return _ok({"ok": True, "path": f"/{rel}", **restored})
        except Exception as exc:  # noqa: BLE001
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
        StructuredTool.from_function(
            coroutine=office_apply_edits,
            name=OFFICE_APPLY_EDITS,
            description=_APPLY_EDITS_DESC,
        ),
        StructuredTool.from_function(
            coroutine=office_list_versions,
            name=OFFICE_LIST_VERSIONS,
            description=(
                "List the automatic pre-edit snapshots of a workspace document "
                "(newest first). Use office_restore_docx to roll one back."
            ),
        ),
        StructuredTool.from_function(
            coroutine=office_restore_docx,
            name=OFFICE_RESTORE_DOCX,
            description=(
                "Restore a workspace document to one of its automatic snapshots "
                "(undo an AI edit). Takes the snapshot `file` name from "
                "office_list_versions."
            ),
        ),
    ]
