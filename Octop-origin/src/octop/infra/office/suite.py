"""DeckCraft / GridCraft / PdfCraft backends (issue list §3.3 / §3.4).

Mirrors the WordCraft pattern for the other three document kinds:

- ``deck_edit_pptx``  — python-pptx outline editing of ``.pptx``
- ``grid_edit_xlsx``  — openpyxl cell/sheet editing of ``.xlsx/.xlsm/.xls*``
- ``pdf_edit_pdf``    — pypdf page operations on ``.pdf`` (text read via anydoc)

The core ``*_apply_*`` helpers here are shared by the chat tools **and** the
dashboard's ``/api/office/document`` endpoint, so manual edits in the
DeckCraft / GridCraft / PdfCraft pages and AI edits converge on the same
workspace file — exactly like ``DocxDocConverter`` does for WordCraft.

All writes go through the same safety rails as the docx tools: ``base_sha256``
optimistic lock and a pre-edit snapshot in ``.office-history`` for undo.
"""

from __future__ import annotations

import io
import json
import re
from typing import Any

from octop.infra.office.history import save_snapshot_async

_PPT = (".pptx", ".ppt")
_XLS = (".xlsx", ".xlsm", ".xls")
_PDF = (".pdf",)


def extension_of(path: str) -> str:
    name = (path or "").replace("\\", "/").rsplit("/", 1)[-1]
    dot = name.rfind(".")
    return name[dot + 1 :].lower() if dot >= 0 else ""


def suite_kind_of(path: str) -> str | None:
    """Map a workspace path to its suite app: deck | grid | pdf | None."""
    ext = extension_of(path)
    if ext in ("pptx", "ppt"):
        return "deck"
    if ext in ("xlsx", "xlsm", "xlsm", "xls"):
        return "grid"
    if ext == "pdf":
        return "pdf"
    return None


def _err(message: str) -> str:
    return json.dumps({"error": message}, ensure_ascii=False)


def _ok(data: Any) -> str:
    return json.dumps(data, ensure_ascii=False, indent=2)


def parse_edits(raw: str | list[Any]) -> tuple[list[dict[str, Any]], str | None]:
    if isinstance(raw, list):
        edits = raw
    else:
        try:
            edits = json.loads(raw or "[]")
        except Exception as exc:  # noqa: BLE001
            return [], f"edits is not valid JSON: {exc}"
    if not isinstance(edits, list) or not edits:
        return [], "edits must be a non-empty JSON array"
    for index, edit in enumerate(edits):
        if not isinstance(edit, dict):
            return [], f"edits[{index}] is not an object"
    return edits, None


# ---------------------------------------------------------------- deck (pptx)


def deck_inspect(data: bytes) -> dict[str, Any]:
    from pptx import Presentation

    presentation = Presentation(io.BytesIO(data))
    slides = []
    for index, slide in enumerate(presentation.slides, 1):
        title = ""
        body: list[str] = []
        for shape in slide.shapes:
            if not shape.has_text_frame:
                continue
            text = "\n".join(p.text for p in shape.text_frame.paragraphs).strip()
            if not text:
                continue
            if shape == getattr(slide.shapes, "title", None):
                title = text
            elif not body:
                body.append(text)
            else:
                body[-1] += "\n" + text
        notes = ""
        if slide.has_notes_slide:
            notes = slide.notes_slide.notes_text_frame.text or ""
        slides.append({"slide": index, "title": title, "body": body, "notes": notes})
    return {"kind": "deck", "slides": slides, "count": len(slides)}


def deck_apply(data: bytes, edits: list[dict[str, Any]]) -> tuple[bytes, int, str | None]:
    """Apply deck outline edits; returns (bytes, applied, failure)."""
    from copy import deepcopy

    from pptx import Presentation

    try:
        presentation = Presentation(io.BytesIO(data))
    except Exception as exc:  # noqa: BLE001
        return b"", 0, f"cannot parse .pptx: {exc}"

    def slide_at(number: int):
        slides = list(presentation.slides)
        if 1 <= number <= len(slides):
            return slides[number - 1]
        return None

    def set_shape_texts(slide: Any, title: str, body: list[str]) -> None:
        shapes = list(slide.shapes)
        title_shape = next(
            (s for s in shapes if s.has_text_frame and s.is_placeholder and s.placeholder_format.idx == 0),
            None,
        )
        body_shape = next(
            (
                s
                for s in shapes
                if s.has_text_frame
                and s.is_placeholder
                and s.placeholder_format.idx != 0
                and s != title_shape
            ),
            None,
        )
        if title_shape is None and shapes:
            title_shape = shapes[0]
        if body_shape is None and len(shapes) > 1:
            body_shape = shapes[1]

        def fill(shape: Any, text: str) -> None:
            frame = shape.text_frame
            lines = text.split("\n") if text else [""]
            frame.clear()
            frame.paragraphs[0].text = lines[0]
            for line in lines[1:]:
                frame.add_paragraph().text = line

        if title_shape is not None:
            fill(title_shape, title)
        if body_shape is not None:
            fill(body_shape, "\n".join(body))

    applied = 0
    for index, edit in enumerate(edits):
        op = str(edit.get("op") or "").strip().lower()
        try:
            if op == "add_slide":
                layouts = presentation.slide_layouts
                layout = layouts[1] if len(layouts) > 1 else layouts[0]
                slide = presentation.slides.add_slide(layout)
                set_shape_texts(
                    slide, str(edit.get("title") or ""), list(edit.get("body") or [])
                )
            elif op == "set_slide_text":
                slide = slide_at(int(edit.get("slide") or 0))
                if slide is None:
                    return b"", applied, f"edits[{index}]: no such slide {edit.get('slide')}"
                set_shape_texts(
                    slide, str(edit.get("title") or ""), list(edit.get("body") or [])
                )
            elif op == "set_notes":
                slide = slide_at(int(edit.get("slide") or 0))
                if slide is None:
                    return b"", applied, f"edits[{index}]: no such slide {edit.get('slide')}"
                slide.notes_slide.notes_text_frame.text = str(edit.get("text") or "")
            elif op == "delete_slide":
                number = int(edit.get("slide") or 0)
                slide = slide_at(number)
                if slide is None:
                    return b"", applied, f"edits[{index}]: no such slide {edit.get('slide')}"
                id_list = presentation.slides._sldIdLst
                id_list.remove(list(id_list)[number - 1])
            elif op == "duplicate_slide":
                number = int(edit.get("slide") or 0)
                slide = slide_at(number)
                if slide is None:
                    return b"", applied, f"edits[{index}]: no such slide {edit.get('slide')}"
                from pptx.oxml.ns import qn

                id_list = presentation.slides._sldIdLst
                entries = list(id_list)
                source = entries[number - 1]
                clone = deepcopy(source)
                id_list.insert(number, clone)
                # python-pptx cannot fully clone a slide part; text-level dup:
                new_index = number + 1
                dest = slide_at(new_index)
                if dest is not None:
                    set_shape_texts(
                        dest,
                        str(edit.get("title") or ""),
                        list(edit.get("body") or []),
                    )
            else:
                return b"", applied, (
                    f"edits[{index}]: unknown op {op!r} "
                    "(add_slide | set_slide_text | set_notes | delete_slide | duplicate_slide)"
                )
            applied += 1
        except Exception as exc:  # noqa: BLE001
            return b"", applied, f"edits[{index}]: {exc}"

    if applied == 0:
        return b"", 0, "no edits were applied"
    buffer = io.BytesIO()
    presentation.save(buffer)
    return buffer.getvalue(), applied, None


# ---------------------------------------------------------------- grid (xlsx)


def grid_inspect(data: bytes, max_rows: int = 200, max_cols: int = 60) -> dict[str, Any]:
    import openpyxl

    workbook = openpyxl.load_workbook(io.BytesIO(data), data_only=False)
    sheets = []
    for name in workbook.sheetnames:
        sheet = workbook[name]
        rows: list[list[Any]] = []
        for row in sheet.iter_rows(
            min_row=1, max_row=min(sheet.max_row or 1, max_rows), max_col=min(sheet.max_column or 1, max_cols)
        ):
            rows.append(
                [
                    "" if cell.value is None else cell.value
                    for cell in row
                ]
            )
        sheets.append({"name": name, "rows": rows, "maxRow": sheet.max_row or 0, "maxCol": sheet.max_column or 0})
    return {"kind": "grid", "active": workbook.active.title if workbook.active else None, "sheets": sheets}


def grid_apply(data: bytes, edits: list[dict[str, Any]]) -> tuple[bytes, int, str | None]:
    import openpyxl

    try:
        workbook = openpyxl.load_workbook(io.BytesIO(data), data_only=False)
    except Exception as exc:  # noqa: BLE001
        return b"", 0, f"cannot parse workbook: {exc}"

    def sheet_by_name(name: str):
        if name in workbook.sheetnames:
            return workbook[name]
        return None

    def coerce(value: Any):
        if isinstance(value, (int, float)):
            return value
        text = str(value)
        if text.startswith("="):
            return text
        if re.fullmatch(r"-?\d+(\.\d+)?", text.strip()):
            return float(text) if "." in text else int(text)
        return text

    applied = 0
    for index, edit in enumerate(edits):
        op = str(edit.get("op") or "").strip().lower()
        try:
            if op == "set_cells":
                sheet = sheet_by_name(str(edit.get("sheet") or ""))
                if sheet is None:
                    return b"", applied, f"edits[{index}]: no such sheet {edit.get('sheet')!r}"
                cells = edit.get("cells")
                if not isinstance(cells, dict) or not cells:
                    return b"", applied, f"edits[{index}]: cells must be a non-empty object"
                for address, value in cells.items():
                    sheet[address] = coerce(value)
            elif op == "add_row":
                sheet = sheet_by_name(str(edit.get("sheet") or ""))
                if sheet is None:
                    return b"", applied, f"edits[{index}]: no such sheet"
                values = list(edit.get("values") or [])
                sheet.append([coerce(v) for v in values])
            elif op == "add_sheet":
                name = str(edit.get("name") or "").strip()
                if not name or name in workbook.sheetnames:
                    return b"", applied, f"edits[{index}]: invalid or duplicate sheet name {name!r}"
                workbook.create_sheet(title=name)
            elif op == "rename_sheet":
                source = str(edit.get("from") or "")
                sheet = sheet_by_name(source)
                if sheet is None:
                    return b"", applied, f"edits[{index}]: no such sheet {source!r}"
                sheet.title = str(edit.get("to") or source)
            elif op == "delete_sheet":
                name = str(edit.get("name") or "")
                if name not in workbook.sheetnames:
                    return b"", applied, f"edits[{index}]: no such sheet {name!r}"
                if len(workbook.sheetnames) == 1:
                    return b"", applied, "edits[{index}]: cannot delete the only sheet"
                del workbook[name]
            else:
                return b"", applied, (
                    f"edits[{index}]: unknown op {op!r} "
                    "(set_cells | add_row | add_sheet | rename_sheet | delete_sheet)"
                )
            applied += 1
        except Exception as exc:  # noqa: BLE001
            return b"", applied, f"edits[{index}]: {exc}"

    if applied == 0:
        return b"", 0, "no edits were applied"
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue(), applied, None


# ---------------------------------------------------------------- pdf


def pdf_inspect(data: bytes, max_chars: int = 30_000) -> dict[str, Any]:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    text = ""
    try:
        import anydoc

        text = anydoc.to_markdown_bytes(data, "pdf") or ""
    except Exception:  # noqa: BLE001 - anydoc OCR-hosted failures fall back to pypdf
        pages_text = []
        for page in reader.pages[:20]:
            try:
                pages_text.append(page.extract_text() or "")
            except Exception:  # noqa: BLE001
                pages_text.append("")
        text = "\n\n".join(pages_text)
    truncated = len(text) > max_chars
    return {
        "kind": "pdf",
        "pages": len(reader.pages),
        "text": text[:max_chars],
        "truncated": truncated,
    }


def pdf_apply(
    data: bytes, edits: list[dict[str, Any]], resolve_other: Any = None
) -> tuple[bytes, int, str | None]:
    """Page operations via pypdf. ``resolve_other(path)`` returns bytes of a
    workspace file for the merge op."""
    from pypdf import PdfReader, PdfWriter

    applied = 0
    current = data
    for index, edit in enumerate(edits):
        op = str(edit.get("op") or "").strip().lower()
        try:
            reader = PdfReader(io.BytesIO(current))
            writer = PdfWriter()
            if op == "delete_pages":
                pages = {int(p) for p in edit.get("pages") or []}
                total = len(reader.pages)
                bad = [p for p in pages if not 1 <= p <= total]
                if bad:
                    return b"", applied, f"edits[{index}]: pages out of range: {bad}"
                for number, page in enumerate(reader.pages, 1):
                    if number not in pages:
                        writer.add_page(page)
            elif op == "rotate":
                degrees = int(edit.get("degrees") or 90)
                if degrees % 90 != 0:
                    return b"", applied, f"edits[{index}]: degrees must be a multiple of 90"
                which = edit.get("pages")
                total = len(reader.pages)
                targets = set(range(1, total + 1)) if which == "all" else {int(p) for p in which or []}
                bad = [p for p in targets if not 1 <= p <= total]
                if bad:
                    return b"", applied, f"edits[{index}]: pages out of range: {bad}"
                for number, page in enumerate(reader.pages, 1):
                    if number in targets:
                        page.rotate(degrees)
                    writer.add_page(page)
            elif op == "merge":
                other_path = str(edit.get("path") or "")
                other = edit.get("_resolved_bytes")
                if other is None:
                    return b"", applied, (
                        f"edits[{index}]: cannot read {other_path!r} "
                        "(merge requires pre-resolved bytes)"
                    )
                other_reader = PdfReader(io.BytesIO(other))
                at = int(edit.get("after") or len(reader.pages))
                at = max(0, min(at, len(reader.pages)))
                for page in reader.pages[:at]:
                    writer.add_page(page)
                for page in other_reader.pages:
                    writer.add_page(page)
                for page in reader.pages[at:]:
                    writer.add_page(page)
            else:
                return b"", applied, (
                    f"edits[{index}]: unknown op {op!r} (delete_pages | rotate | merge)"
                )
            buffer = io.BytesIO()
            writer.write(buffer)
            current = buffer.getvalue()
            applied += 1
        except Exception as exc:  # noqa: BLE001
            return b"", applied, f"edits[{index}]: {exc}"

    if applied == 0:
        return b"", 0, "no edits were applied"
    return current, applied, None


# ------------------------------------------------------------- shared wrapper


async def suite_write(
    ws: Any,
    rel: str,
    edits: list[dict[str, Any]],
    *,
    base_sha256: str | None,
    mode: str,
    resolve_other: Any = None,
) -> str:
    """Shared edit pipeline for the suite tools: lock → apply → snapshot → write."""
    kind = suite_kind_of(rel)
    current = await ws.adownload_bytes(rel)
    if current is None:
        return _err(f"file not found: {rel}")

    import hashlib

    current_sha = hashlib.sha256(current).hexdigest()
    if base_sha256 and base_sha256.strip() != current_sha:
        return _err(
            "conflict: the file changed since your last read "
            f"(base_sha256={base_sha256.strip()!r}, current={current_sha!r}). "
            "Re-read it and rebuild the edits against the latest content."
        )

    if kind == "deck":
        new_bytes, applied, failure = deck_apply(current, edits)
    elif kind == "grid":
        new_bytes, applied, failure = grid_apply(current, edits)
    else:
        # Pre-resolve merge sources (the apply step is sync).
        prepared: list[dict[str, Any]] = []
        for edit in edits:
            if edit.get("op") == "merge" and edit.get("path"):
                other_bytes = None
                if resolve_other is not None:
                    other_bytes = await resolve_other(str(edit.get("path")))
                prepared.append({**edit, "_resolved_bytes": other_bytes})
            else:
                prepared.append(edit)
        new_bytes, applied, failure = pdf_apply(current, prepared)
    if failure:
        return _err(failure)

    await save_snapshot_async(ws, rel, current, mode=mode)
    await ws.aupload_bytes(rel, new_bytes)
    return _ok({"ok": True, "path": f"/{rel}", "applied": applied, "size": len(new_bytes)})
