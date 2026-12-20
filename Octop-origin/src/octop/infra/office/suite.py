"""DeckCraft / GridCraft / PdfCraft backends (issue list §3.3 / §3.4).

Mirrors the WordCraft pattern for the other three document kinds:

- ``deck_edit_pptx``  — python-pptx slide/shape editing of ``.pptx``
- ``grid_edit_xlsx``  — openpyxl cell/sheet/style editing of ``.xlsx/.xlsm``
- ``pdf_edit_pdf``    — page ops + text replacement on ``.pdf``

The core ``*_apply_*`` helpers here are shared by the chat tools **and** the
dashboard's ``/api/office/document`` endpoint, so manual edits in the
DeckCraft / GridCraft / PdfCraft pages and AI edits converge on the same
workspace file — exactly like ``DocxDocConverter`` does for WordCraft.

All writes go through the same safety rails as the docx tools: ``base_sha256``
optimistic lock and a pre-edit snapshot in ``.office-history`` for undo.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import secrets
from copy import copy, deepcopy
from pathlib import Path
from typing import Any

from octop.infra.office.history import save_snapshot_async
from octop.infra.utils.paths import PathLayout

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
    if ext in ("xlsx", "xlsm", "xls"):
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


def suite_blank(kind: str) -> bytes:
    """Create a minimal valid document for a newly created suite file."""
    if kind == "deck":
        from pptx import Presentation

        presentation = Presentation()
        slide = presentation.slides.add_slide(presentation.slide_layouts[1])
        if slide.shapes.title is not None:
            slide.shapes.title.text = "新建演示文稿"
        buffer = io.BytesIO()
        presentation.save(buffer)
        return buffer.getvalue()
    if kind == "grid":
        import openpyxl

        workbook = openpyxl.Workbook()
        workbook.active.title = "Sheet1"
        buffer = io.BytesIO()
        workbook.save(buffer)
        return buffer.getvalue()
    if kind == "pdf":
        try:
            import pymupdf as fitz

            document = fitz.open()
            document.new_page(width=595, height=842)
            data = document.tobytes()
            document.close()
            return data
        except Exception:  # noqa: BLE001 - fall back to pypdf
            from pypdf import PdfWriter

            writer = PdfWriter()
            writer.add_blank_page(width=595, height=842)
            buffer = io.BytesIO()
            writer.write(buffer)
            return buffer.getvalue()
    raise ValueError(f"unknown suite kind {kind!r}")


# ---------------------------------------------------------------- deck (pptx)

_SHAPE_TAGS = ("p:sp", "p:pic", "p:graphicFrame", "p:grpSp", "p:cxnSp")


def _shape_kind(shape: Any, title_shape: Any) -> str:
    if title_shape is not None and shape == title_shape:
        return "title"
    if getattr(shape, "is_placeholder", False):
        try:
            idx = shape.placeholder_format.idx
        except Exception:  # noqa: BLE001
            idx = None
        return "title" if idx == 0 else "body"
    try:
        from pptx.enum.shapes import MSO_SHAPE_TYPE

        if shape.shape_type == MSO_SHAPE_TYPE.PICTURE:
            return "picture"
    except Exception:  # noqa: BLE001
        pass
    try:
        if getattr(shape, "has_table", False) and shape.has_table:
            return "table"
    except Exception:  # noqa: BLE001
        pass
    try:
        if getattr(shape, "has_chart", False) and shape.has_chart:
            return "chart"
    except Exception:  # noqa: BLE001
        pass
    if getattr(shape, "has_text_frame", False) and shape.has_text_frame:
        return "text"
    return "shape"


def _shape_text(shape: Any) -> str:
    if not (getattr(shape, "has_text_frame", False) and shape.has_text_frame):
        return ""
    return "\n".join(paragraph.text for paragraph in shape.text_frame.paragraphs).strip()


def _shape_geom(shape: Any) -> dict[str, int]:
    out: dict[str, int] = {}
    for key in ("left", "top", "width", "height"):
        try:
            value = getattr(shape, key)
        except Exception:  # noqa: BLE001
            value = None
        out[key] = int(value) if value is not None else 0
    return out


def _set_frame_text(frame: Any, text: Any) -> None:
    """Replace text while preserving paragraph/run formatting where possible."""
    raw = "" if text is None else str(text)
    lines = raw.split("\n")
    paragraphs = list(frame.paragraphs)
    while len(paragraphs) > len(lines):
        para = paragraphs.pop()
        para._p.getparent().remove(para._p)
    while len(paragraphs) < len(lines):
        paragraphs.append(frame.add_paragraph())
    for index, line in enumerate(lines):
        para = paragraphs[index]
        runs = list(para.runs)
        if runs:
            runs[0].text = line
            for run in runs[1:]:
                run._r.getparent().remove(run._r)
        else:
            para.add_run().text = line


def deck_inspect(data: bytes) -> dict[str, Any]:
    from pptx import Presentation

    try:
        presentation = Presentation(io.BytesIO(data))
    except Exception as exc:  # noqa: BLE001
        raise ValueError(
            f"cannot parse .pptx: {exc} (legacy .ppt is not supported; save as .pptx first)"
        ) from exc

    slide_width = int(presentation.slide_width or 9144000)
    slide_height = int(presentation.slide_height or 6858000)
    slides = []
    for index, slide in enumerate(presentation.slides, 1):
        title_shape = slide.shapes.title
        title = ""
        body: list[str] = []
        shapes = []
        for shape in slide.shapes:
            kind = _shape_kind(shape, title_shape)
            text = _shape_text(shape)
            if kind == "title" and text:
                title = text
            elif kind != "title" and text:
                body.append(text)
            geom = _shape_geom(shape)
            shapes.append(
                {
                    "id": int(shape.shape_id),
                    "name": str(getattr(shape, "name", "") or ""),
                    "kind": kind,
                    "text": text,
                    "has_text": bool(
                        getattr(shape, "has_text_frame", False) and shape.has_text_frame
                    ),
                    **geom,
                }
            )
        notes = ""
        if slide.has_notes_slide:
            notes = slide.notes_slide.notes_text_frame.text or ""
        slides.append(
            {
                "slide": index,
                "title": title,
                "body": body,
                "notes": notes,
                "shapes": shapes,
            }
        )
    return {
        "kind": "deck",
        "slides": slides,
        "count": len(slides),
        "width": slide_width,
        "height": slide_height,
    }


def _find_shape(slide: Any, edit: dict[str, Any]) -> Any:
    shapes = list(slide.shapes)
    if edit.get("shape_id") is not None:
        try:
            shape_id = int(edit["shape_id"])
        except (TypeError, ValueError):
            return None
        for shape in shapes:
            if int(shape.shape_id) == shape_id:
                return shape
        return None
    if edit.get("index") is not None:
        try:
            index = int(edit["index"])
        except (TypeError, ValueError):
            return None
        if 0 <= index < len(shapes):
            return shapes[index]
    return None


def _set_placeholder_texts(slide: Any, title: Any, body: Any) -> None:
    shapes = list(slide.shapes)
    title_shape = next(
        (
            s
            for s in shapes
            if s.has_text_frame and s.is_placeholder and s.placeholder_format.idx == 0
        ),
        None,
    )
    body_shape = next(
        (
            s
            for s in shapes
            if s.has_text_frame and s.is_placeholder and s.placeholder_format.idx != 0
        ),
        None,
    )
    if title_shape is None and shapes and getattr(shapes[0], "has_text_frame", False):
        title_shape = shapes[0]
    if (
        body_shape is None
        and len(shapes) > 1
        and getattr(shapes[1], "has_text_frame", False)
    ):
        body_shape = shapes[1]
    if title is not None and title_shape is not None:
        _set_frame_text(title_shape.text_frame, title)
    if body is not None and body_shape is not None:
        lines = body if isinstance(body, (list, tuple)) else [str(body)]
        _set_frame_text(body_shape.text_frame, "\n".join(str(line) for line in lines))


def _copy_slide(presentation: Any, slide: Any) -> Any:
    """Duplicate *slide* (layout + shapes + image relationships)."""
    from pptx.oxml.ns import qn

    new_slide = presentation.slides.add_slide(slide.slide_layout)
    sp_tree = new_slide.shapes._spTree
    for child in list(sp_tree):
        if child.tag in {qn(tag) for tag in _SHAPE_TAGS}:
            sp_tree.remove(child)
    for child in list(slide.shapes._spTree):
        if child.tag not in {qn(tag) for tag in _SHAPE_TAGS}:
            continue
        clone = deepcopy(child)
        for element in clone.iter():
            for attr_name in ("embed", "id", "link"):
                attr = qn(f"r:{attr_name}")
                rid = element.get(attr)
                if not rid:
                    continue
                try:
                    rel = slide.part.rels[rid]
                except KeyError:
                    continue
                if rel.is_external:
                    new_rid = new_slide.part.relate_to(
                        rel.target_ref, rel.reltype, is_external=True
                    )
                else:
                    new_rid = new_slide.part.relate_to(rel.target_part, rel.reltype)
                element.set(attr, new_rid)
        sp_tree.append(clone)
    if slide.has_notes_slide:
        try:
            new_slide.notes_slide.notes_text_frame.text = (
                slide.notes_slide.notes_text_frame.text or ""
            )
        except Exception:  # noqa: BLE001
            pass
    return new_slide


def deck_apply(data: bytes, edits: list[dict[str, Any]]) -> tuple[bytes, int, str | None]:
    """Apply deck edits; returns (bytes, applied, failure)."""
    from pptx import Presentation
    from pptx.util import Pt

    try:
        presentation = Presentation(io.BytesIO(data))
    except Exception as exc:  # noqa: BLE001
        return (
            b"",
            0,
            f"cannot parse .pptx: {exc} (legacy .ppt is not supported; save as .pptx first)",
        )

    slide_width = int(presentation.slide_width or 9144000)
    slide_height = int(presentation.slide_height or 6858000)

    def slide_at(number: int):
        slides = list(presentation.slides)
        if 1 <= number <= len(slides):
            return slides[number - 1]
        return None

    applied = 0
    for index, edit in enumerate(edits):
        op = str(edit.get("op") or "").strip().lower()
        try:
            if op == "add_slide":
                layouts = presentation.slide_layouts
                try:
                    layout_index = int(edit.get("layout", 1))
                except (TypeError, ValueError):
                    layout_index = 1
                if not 0 <= layout_index < len(layouts):
                    layout_index = 1 if len(layouts) > 1 else 0
                slide = presentation.slides.add_slide(layouts[layout_index])
                _set_placeholder_texts(
                    slide, str(edit.get("title") or ""), list(edit.get("body") or [])
                )
            elif op == "set_slide_text":
                slide = slide_at(int(edit.get("slide") or 0))
                if slide is None:
                    return b"", applied, f"edits[{index}]: no such slide {edit.get('slide')}"
                _set_placeholder_texts(
                    slide, str(edit.get("title") or ""), list(edit.get("body") or [])
                )
            elif op == "set_shape_text":
                slide = slide_at(int(edit.get("slide") or 0))
                if slide is None:
                    return b"", applied, f"edits[{index}]: no such slide {edit.get('slide')}"
                shape = _find_shape(slide, edit)
                if shape is None:
                    return b"", applied, f"edits[{index}]: no such shape {edit.get('shape_id')}"
                if not (getattr(shape, "has_text_frame", False) and shape.has_text_frame):
                    return b"", applied, f"edits[{index}]: shape {edit.get('shape_id')} has no text"
                _set_frame_text(shape.text_frame, edit.get("text", ""))
            elif op == "update_shape":
                slide = slide_at(int(edit.get("slide") or 0))
                if slide is None:
                    return b"", applied, f"edits[{index}]: no such slide {edit.get('slide')}"
                shape = _find_shape(slide, edit)
                if shape is None:
                    return b"", applied, f"edits[{index}]: no such shape {edit.get('shape_id')}"
                if "text" in edit and getattr(shape, "has_text_frame", False) and shape.has_text_frame:
                    _set_frame_text(shape.text_frame, edit.get("text", ""))
                for key in ("left", "top", "width", "height"):
                    if edit.get(key) is not None:
                        setattr(shape, key, int(round(float(edit[key]))))
            elif op == "add_textbox":
                slide = slide_at(int(edit.get("slide") or 0))
                if slide is None:
                    return b"", applied, f"edits[{index}]: no such slide {edit.get('slide')}"
                left = int(round(float(edit.get("left", slide_width * 0.15))))
                top = int(round(float(edit.get("top", slide_height * 0.4))))
                width = int(round(float(edit.get("width", slide_width * 0.7))))
                height = int(round(float(edit.get("height", slide_height * 0.12))))
                box = slide.shapes.add_textbox(left, top, width, height)
                box.text_frame.word_wrap = True
                _set_frame_text(box.text_frame, edit.get("text", ""))
                if edit.get("font_size"):
                    size = Pt(float(edit["font_size"]))
                    for para in box.text_frame.paragraphs:
                        for run in para.runs:
                            run.font.size = size
            elif op == "delete_shape":
                slide = slide_at(int(edit.get("slide") or 0))
                if slide is None:
                    return b"", applied, f"edits[{index}]: no such slide {edit.get('slide')}"
                shape = _find_shape(slide, edit)
                if shape is None:
                    return b"", applied, f"edits[{index}]: no such shape {edit.get('shape_id')}"
                element = shape._element
                element.getparent().remove(element)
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
                if len(list(id_list)) <= 1:
                    return b"", applied, f"edits[{index}]: cannot delete the only slide"
                id_list.remove(list(id_list)[number - 1])
            elif op == "duplicate_slide":
                number = int(edit.get("slide") or 0)
                slide = slide_at(number)
                if slide is None:
                    return b"", applied, f"edits[{index}]: no such slide {edit.get('slide')}"
                new_slide = _copy_slide(presentation, slide)
                # move the freshly appended slide right after the source
                id_list = presentation.slides._sldIdLst
                entries = list(id_list)
                new_entry = entries.pop()
                entries.insert(number, new_entry)
                for entry in list(id_list):
                    id_list.remove(entry)
                for entry in entries:
                    id_list.append(entry)
                if "title" in edit or "body" in edit:
                    _set_placeholder_texts(
                        new_slide, edit.get("title"), edit.get("body")
                    )
            elif op == "move_slide":
                number = int(edit.get("slide") or 0)
                to = int(edit.get("to") or number)
                id_list = presentation.slides._sldIdLst
                entries = list(id_list)
                if not 1 <= number <= len(entries):
                    return b"", applied, f"edits[{index}]: no such slide {edit.get('slide')}"
                entry = entries.pop(number - 1)
                target = max(1, min(to, len(entries) + 1))
                entries.insert(target - 1, entry)
                for item in list(id_list):
                    id_list.remove(item)
                for item in entries:
                    id_list.append(item)
            else:
                return b"", applied, (
                    f"edits[{index}]: unknown op {op!r} "
                    "(add_slide | set_slide_text | set_shape_text | update_shape | "
                    "add_textbox | delete_shape | set_notes | delete_slide | "
                    "duplicate_slide | move_slide)"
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


def _color_hex(color: Any) -> str | None:
    try:
        if color is None:
            return None
        rgb = getattr(color, "rgb", None)
        if isinstance(rgb, str) and len(rgb) >= 6:
            value = rgb[-6:].upper()
            return value
    except Exception:  # noqa: BLE001
        return None
    return None


def _cell_style(cell: Any) -> dict[str, Any] | None:
    style: dict[str, Any] = {}
    try:
        font = cell.font
        if font is not None:
            if font.bold:
                style["bold"] = True
            if font.italic:
                style["italic"] = True
            color = _color_hex(font.color)
            if color and color != "000000":
                style["color"] = color
    except Exception:  # noqa: BLE001
        pass
    try:
        fill = cell.fill
        if fill is not None and fill.fill_type == "solid":
            color = _color_hex(fill.start_color)
            if color and color != "FFFFFF":
                style["fill"] = color
    except Exception:  # noqa: BLE001
        pass
    try:
        alignment = cell.alignment
        if alignment is not None and alignment.horizontal in ("left", "center", "right"):
            style["align"] = alignment.horizontal
    except Exception:  # noqa: BLE001
        pass
    try:
        number_format = cell.number_format
        if number_format and number_format != "General":
            style["numberFormat"] = number_format
    except Exception:  # noqa: BLE001
        pass
    return style or None


def grid_inspect(data: bytes, max_rows: int = 200, max_cols: int = 60) -> dict[str, Any]:
    import openpyxl

    try:
        workbook = openpyxl.load_workbook(io.BytesIO(data), data_only=False)
    except Exception as exc:  # noqa: BLE001
        raise ValueError(
            f"cannot parse workbook: {exc} (legacy .xls is not supported; save as .xlsx first)"
        ) from exc
    sheets = []
    for name in workbook.sheetnames:
        sheet = workbook[name]
        last_row = min(sheet.max_row or 1, max_rows)
        last_col = min(sheet.max_column or 1, max_cols)
        rows: list[list[Any]] = []
        styles: dict[str, dict[str, Any]] = {}
        for row in sheet.iter_rows(min_row=1, max_row=last_row, max_col=last_col):
            values = []
            for cell in row:
                values.append("" if cell.value is None else cell.value)
                style = _cell_style(cell)
                if style:
                    styles[cell.coordinate] = style
            rows.append(values)
        sheets.append(
            {
                "name": name,
                "rows": rows,
                "maxRow": sheet.max_row or 0,
                "maxCol": sheet.max_column or 0,
                "styles": styles,
            }
        )
    return {
        "kind": "grid",
        "active": workbook.active.title if workbook.active else None,
        "sheets": sheets,
    }


def grid_apply(data: bytes, edits: list[dict[str, Any]]) -> tuple[bytes, int, str | None]:
    import openpyxl
    from openpyxl.styles import Alignment, Color, Font, PatternFill

    try:
        workbook = openpyxl.load_workbook(io.BytesIO(data), data_only=False)
    except Exception as exc:  # noqa: BLE001
        return (
            b"",
            0,
            f"cannot parse workbook: {exc} (legacy .xls is not supported; save as .xlsx first)",
        )

    def sheet_by_name(name: str):
        if name in workbook.sheetnames:
            return workbook[name]
        return None

    def coerce(value: Any):
        if value is None:
            return None
        if isinstance(value, bool):
            return value
        if isinstance(value, (int, float)):
            return value
        text = str(value)
        if text == "":
            return None
        if text.startswith("="):
            return text
        stripped = text.strip()
        if re.fullmatch(r"-?\d+", stripped):
            return int(stripped)
        if re.fullmatch(r"-?\d+\.\d+", stripped):
            return float(stripped)
        return value

    def hex6(raw: Any) -> str:
        text = str(raw or "").strip().lstrip("#").upper()
        return text if len(text) == 6 and re.fullmatch(r"[0-9A-F]{6}", text) else ""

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
            elif op == "insert_row":
                sheet = sheet_by_name(str(edit.get("sheet") or ""))
                if sheet is None:
                    return b"", applied, f"edits[{index}]: no such sheet"
                row_index = int(edit.get("index") or 1)
                if not 1 <= row_index <= 1_048_576:
                    return b"", applied, f"edits[{index}]: row out of range: {row_index}"
                sheet.insert_rows(row_index)
                values = list(edit.get("values") or [])
                for col_index, value in enumerate(values, 1):
                    sheet.cell(row=row_index, column=col_index, value=coerce(value))
            elif op == "delete_row":
                sheet = sheet_by_name(str(edit.get("sheet") or ""))
                if sheet is None:
                    return b"", applied, f"edits[{index}]: no such sheet"
                row_index = int(edit.get("index") or 0)
                if not 1 <= row_index <= (sheet.max_row or 0):
                    return b"", applied, f"edits[{index}]: row out of range: {row_index}"
                sheet.delete_rows(row_index, 1)
            elif op == "add_col":
                sheet = sheet_by_name(str(edit.get("sheet") or ""))
                if sheet is None:
                    return b"", applied, f"edits[{index}]: no such sheet"
                col_index = (sheet.max_column or 1) + 1
                values = list(edit.get("values") or [])
                for row_offset, value in enumerate(values, 1):
                    sheet.cell(row=row_offset, column=col_index, value=coerce(value))
            elif op == "delete_col":
                sheet = sheet_by_name(str(edit.get("sheet") or ""))
                if sheet is None:
                    return b"", applied, f"edits[{index}]: no such sheet"
                col_index = int(edit.get("index") or 0)
                if not 1 <= col_index <= (sheet.max_column or 0):
                    return b"", applied, f"edits[{index}]: column out of range: {col_index}"
                sheet.delete_cols(col_index, 1)
            elif op == "set_style":
                sheet = sheet_by_name(str(edit.get("sheet") or ""))
                if sheet is None:
                    return b"", applied, f"edits[{index}]: no such sheet"
                cells = edit.get("cells")
                if not isinstance(cells, dict) or not cells:
                    return b"", applied, f"edits[{index}]: cells must be a non-empty object"
                for address, raw_style in cells.items():
                    if not isinstance(raw_style, dict):
                        return b"", applied, f"edits[{index}]: style for {address} is not an object"
                    cell = sheet[address]
                    font_changed = False
                    font = copy(cell.font)
                    for key in ("bold", "italic"):
                        if key in raw_style:
                            setattr(font, key, bool(raw_style[key]))
                            font_changed = True
                    if raw_style.get("size"):
                        font.sz = float(raw_style["size"])
                        font_changed = True
                    if "color" in raw_style:
                        color = hex6(raw_style.get("color"))
                        font.color = Color(rgb=f"FF{color}") if color else None
                        font_changed = True
                    if font_changed:
                        cell.font = font
                    if "fill" in raw_style:
                        fill_color = hex6(raw_style.get("fill"))
                        if fill_color:
                            cell.fill = PatternFill(
                                fill_type="solid",
                                start_color=f"FF{fill_color}",
                                end_color=f"FF{fill_color}",
                            )
                        else:
                            cell.fill = PatternFill(fill_type=None)
                    if "align" in raw_style:
                        horizontal = str(raw_style.get("align") or "")
                        if horizontal in ("left", "center", "right"):
                            cell.alignment = Alignment(
                                horizontal=horizontal,
                                vertical=cell.alignment.vertical,
                                wrap_text=cell.alignment.wrap_text,
                            )
                    if "numberFormat" in raw_style:
                        cell.number_format = str(raw_style.get("numberFormat") or "General")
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
                target = str(edit.get("to") or "").strip()
                if not target:
                    return b"", applied, f"edits[{index}]: new sheet name is required"
                if target != source and target in workbook.sheetnames:
                    return b"", applied, f"edits[{index}]: sheet {target!r} already exists"
                sheet.title = target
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
                    "(set_cells | add_row | insert_row | delete_row | add_col | "
                    "delete_col | set_style | add_sheet | rename_sheet | delete_sheet)"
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
    # PyMuPDF extracts embedded-CJK text correctly (anydoc garbles the
    # non-embedded builtin CJK fonts); anydoc stays as the fallback for
    # scanned/OCR PDFs where PyMuPDF finds no text layer.
    text = ""
    try:
        import pymupdf as fitz

        document = fitz.open(stream=data, filetype="pdf")
        text = "\n\n".join(page.get_text() for page in document)
        document.close()
    except Exception:  # noqa: BLE001
        text = ""
    if not text.strip():
        try:
            import anydoc

            text = anydoc.to_markdown_bytes(data, "pdf") or ""
        except Exception:  # noqa: BLE001
            text = ""
        if not text.strip():
            pages_text = []
            for page in reader.pages[:20]:
                try:
                    pages_text.append(page.extract_text() or "")
                except Exception:  # noqa: BLE001
                    pages_text.append("")
            text = "\n\n".join(pages_text)
    page_details = []
    try:
        import pymupdf as fitz

        document = fitz.open(stream=data, filetype="pdf")
        for number, page in enumerate(document, 1):
            detail: dict[str, Any] = {
                "page": number,
                "width": round(float(page.rect.width), 1),
                "height": round(float(page.rect.height), 1),
                "rotation": int(page.rotation or 0),
            }
            # Drawn shapes/comments (e.g. a red box the user wants text in)
            # live in annotations; expose them so agents can locate them.
            annots = []
            try:
                for annot in page.annots() or []:
                    colors = annot.colors or {}
                    annots.append(
                        {
                            "rect": [round(v, 1) for v in annot.rect],
                            "type": annot.type[1] if annot.type else "",
                            "color": colors.get("stroke"),
                            "contents": (annot.info or {}).get("content", ""),
                        }
                    )
                    if len(annots) >= 50:
                        break
            except Exception:  # noqa: BLE001
                pass
            if annots:
                detail["annotations"] = annots
            page_details.append(detail)
        document.close()
    except Exception:  # noqa: BLE001
        page_details = [
            {"page": number, "width": 0, "height": 0, "rotation": 0}
            for number in range(1, len(reader.pages) + 1)
        ]
    truncated = len(text) > max_chars
    return {
        "kind": "pdf",
        "pages": len(reader.pages),
        "text": text[:max_chars],
        "truncated": truncated,
        "pageDetails": page_details,
    }


def _cjk_fontfile() -> str | None:
    """Locate a real CJK font file so inserted text embeds it.

    Non-embedded built-in CJK fonts (``china-s``) render in PyMuPDF but are
    extracted as mojibake by some readers and may not render in wasm viewers.
    An embedded subset renders and extracts everywhere.
    """
    global _CJK_FONT_CACHE
    if _CJK_FONT_CACHE is not None:
        return _CJK_FONT_CACHE or None
    candidates = [
        r"C:\Windows\Fonts\msyh.ttc",
        r"C:\Windows\Fonts\simsun.ttc",
        r"C:\Windows\Fonts\simhei.ttf",
        r"C:\Windows\Fonts\Deng.ttf",
        "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
        "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        # Server deployments: the WordCraft web assets (uploaded under
        # OCTOP_HOME/wordcraft-web) carry a Noto Sans SC copy — reuse it for
        # PDF text embedding.
        str(PathLayout.from_env().root / "wordcraft-web" / "fonts" / "NotoSansSC-VF.ttf"),
        str(
            Path(__file__).resolve().parents[4]
            / "vendor"
            / "wordcraft-web"
            / "fonts"
            / "NotoSansSC-VF.ttf"
        ),
        str(
            Path(__file__).resolve().parents[4]
            / "vendor"
            / "deckcraft-web"
            / "fonts"
            / "NotoSansSC-VF.ttf"
        ),
    ]
    found = next((c for c in candidates if os.path.isfile(c)), "")
    _CJK_FONT_CACHE = found or ""
    return _CJK_FONT_CACHE or None


_CJK_FONT_CACHE: str | None = None


def _insert_cjk_text(page: Any, point: tuple[float, float], text: str, *, fontsize: float, color: tuple[float, float, float]) -> None:
    """Insert *text* embedding a real CJK font when available.

    Each call registers a **unique** font alias: reusing an alias whose font
    was already subsetted makes new glyphs resolve to .notdef (□□). The caller
    must call ``document.subset_fonts()`` before saving to keep the file small
    (best effort — silently skipped without fontTools).
    """
    fontfile = _cjk_fontfile()
    if fontfile:
        alias = f"octop-cjk-{secrets.token_hex(4)}"
        page.insert_text(
            point,
            text,
            fontsize=fontsize,
            fontname=alias,
            fontfile=fontfile,
            color=color,
        )
    else:
        page.insert_text(
            point,
            text,
            fontsize=fontsize,
            fontname="china-s",
            color=color,
        )


def _pdf_op_replace_text(
    current: bytes, edit: dict[str, Any], index: int
) -> tuple[bytes | None, str | None]:
    try:
        import pymupdf as fitz
    except Exception as exc:  # noqa: BLE001
        return None, f"edits[{index}]: PyMuPDF is not available: {exc}"
    find = str(edit.get("find") or "")
    if not find:
        return None, f"edits[{index}]: find is required"
    replace = str(edit.get("replace") or "")
    document = fitz.open(stream=current, filetype="pdf")
    try:
        total = document.page_count
        which = edit.get("pages")
        if which == "all" or which is None:
            targets = list(range(1, total + 1))
        else:
            targets = sorted({int(p) for p in which})
        bad = [p for p in targets if not 1 <= p <= total]
        if bad:
            return None, f"edits[{index}]: pages out of range: {bad}"
        replaced = 0
        for page_number in targets:
            page = document[page_number - 1]
            rects = page.search_for(find)
            if not rects:
                continue
            for rect in rects:
                page.add_redact_annot(rect, fill=(1, 1, 1))
            page.apply_redactions()
            for rect in rects:
                if not replace:
                    continue
                fontsize = max(6.0, min(float(rect.height) * 0.8, 72.0))
                baseline = float(rect.y0) + fontsize * 0.9
                _insert_cjk_text(
                    page,
                    (float(rect.x0), baseline),
                    replace,
                    fontsize=fontsize,
                    color=(0, 0, 0),
                )
            replaced += len(rects)
        if replaced == 0:
            return None, f"edits[{index}]: text {find!r} was not found"
        try:
            document.subset_fonts()
        except Exception:  # noqa: BLE001 - fontTools missing: keep full font
            pass
        return document.tobytes(), None
    finally:
        document.close()


def _pdf_op_add_text(
    current: bytes, edit: dict[str, Any], index: int
) -> tuple[bytes | None, str | None]:
    try:
        import pymupdf as fitz
    except Exception as exc:  # noqa: BLE001
        return None, f"edits[{index}]: PyMuPDF is not available: {exc}"
    text = str(edit.get("text") or "")
    if not text:
        return None, f"edits[{index}]: text is required"
    document = fitz.open(stream=current, filetype="pdf")
    try:
        page_number = int(edit.get("page") or 1)
        if not 1 <= page_number <= document.page_count:
            return None, f"edits[{index}]: no such page {page_number}"
        page = document[page_number - 1]
        fontsize = float(edit.get("font_size") or 14)
        x = float(edit.get("x") if edit.get("x") is not None else 72)
        y = float(edit.get("y") if edit.get("y") is not None else 72 + fontsize)
        color = edit.get("color") or [0, 0, 0]
        if isinstance(color, str):
            hex_color = color.lstrip("#")
            color = (
                [int(hex_color[i : i + 2], 16) / 255 for i in (0, 2, 4)]
                if len(hex_color) == 6
                else [0, 0, 0]
            )
        _insert_cjk_text(
            page,
            (x, y),
            text,
            fontsize=fontsize,
            color=tuple(color),
        )
        try:
            document.subset_fonts()
        except Exception:  # noqa: BLE001 - fontTools missing: keep full font
            pass
        return document.tobytes(), None
    finally:
        document.close()


_NON_EMBEDDED_CJK_FONTS = {
    # Font names PdfCraft's web build (and some generators) reference without
    # embedding a font program: viewers without the named font render "?".
    "Heiti",
    "STSong-Light",
    "SimSun",
    "MSung",
    "Heiti-Bold",
    "STHeiti",
}


def _pdf_op_fix_fonts(current: bytes, index: int) -> tuple[bytes | None, str | None]:
    """Re-embed non-embedded CJK text spans (e.g. text typed in PdfCraft's own
    editor, stored as a bare ``Heiti`` reference) with a real embedded font so
    every viewer renders them instead of ``?``."""
    try:
        import pymupdf as fitz
    except Exception as exc:  # noqa: BLE001
        return None, f"edits[{index}]: PyMuPDF is not available: {exc}"
    fontfile = _cjk_fontfile()
    if not fontfile:
        return None, f"edits[{index}]: no CJK font file available to embed"

    document = fitz.open(stream=current, filetype="pdf")
    try:
        fixed = 0
        for page in document:
            jobs: list[tuple[str, float, tuple[float, float]]] = []
            td = page.get_text("dict")
            for block in td.get("blocks", []):
                for line in block.get("lines", []):
                    for span in line.get("spans", []):
                        if span.get("font") not in _NON_EMBEDDED_CJK_FONTS:
                            continue
                        text = str(span.get("text") or "").strip()
                        if not text:
                            continue
                        bbox = fitz.Rect(span["bbox"])
                        # baseline ≈ bbox bottom minus descender headroom
                        baseline = float(bbox.y1) - float(span["size"]) * 0.25
                        jobs.append(
                            (text, float(span["size"]), (float(bbox.x0), baseline))
                        )
                        page.add_redact_annot(bbox)
            if not jobs:
                continue
            page.apply_redactions()
            for text, size, point in jobs:
                _insert_cjk_text(
                    page,
                    point,
                    text,
                    fontsize=size,
                    color=(0, 0, 0),
                )
            fixed += len(jobs)
        if fixed == 0:
            return None, f"edits[{index}]: no non-embedded CJK text found to fix"
        try:
            document.subset_fonts()
        except Exception:  # noqa: BLE001 - fontTools missing: keep full font
            pass
        return document.tobytes(), None
    finally:
        document.close()


def _pdf_op_add_text_in_annot(
    current: bytes, edit: dict[str, Any], index: int
) -> tuple[bytes | None, str | None]:
    """Drop *text* centered inside an annotation the user drew (e.g. a red
    box) — no coordinate reasoning needed by the caller."""
    try:
        import pymupdf as fitz
    except Exception as exc:  # noqa: BLE001
        return None, f"edits[{index}]: PyMuPDF is not available: {exc}"
    text = str(edit.get("text") or "").strip()
    if not text:
        return None, f"edits[{index}]: text is required"
    page_number = int(edit.get("page") or 1)
    want_type = str(edit.get("annot_type") or "Square")
    want_color = edit.get("color")
    nth = int(edit.get("nth") or 1)
    document = fitz.open(stream=current, filetype="pdf")
    try:
        if not 1 <= page_number <= document.page_count:
            return None, f"edits[{index}]: no such page {page_number}"
        page = document[page_number - 1]
        matches = []
        for annot in page.annots() or []:
            if annot.type[1] != want_type:
                continue
            colors = annot.colors or {}
            stroke = colors.get("stroke")
            if want_color and (not stroke or max(abs(a - b) for a, b in zip(stroke, want_color)) > 0.05):
                continue
            matches.append(fitz.Rect(annot.rect))
        if not matches:
            return None, (
                f"edits[{index}]: no {want_type} annotation found on page {page_number}"
                + (" with the given color" if want_color else "")
            )
        nth = max(1, min(nth, len(matches)))
        rect = matches[nth - 1]

        fontfile = _cjk_fontfile()
        if not fontfile:
            return None, f"edits[{index}]: no CJK font file available to embed"
        font = fitz.Font(fontfile=fontfile)
        fontsize = float(edit.get("font_size") or 0)
        if fontsize <= 0:
            # Fit the text inside the rect with padding, capped so short text
            # doesn't blow up to the full box height.
            text_width = font.text_length(text, fontsize=100)
            scale_w = (rect.width - 12) / max(text_width, 1) * 100
            fontsize = max(8.0, min(scale_w, (rect.height - 10) * 0.8, 72.0))
        text_width = font.text_length(text, fontsize=fontsize)
        x = rect.x0 + (rect.width - text_width) / 2
        baseline = rect.y0 + (rect.height + fontsize * 0.7) / 2
        _insert_cjk_text(
            page,
            (x, baseline),
            text,
            fontsize=fontsize,
            color=(0, 0, 0),
        )
        try:
            document.subset_fonts()
        except Exception:  # noqa: BLE001 - fontTools missing: keep full font
            pass
        return document.tobytes(), None
    finally:
        document.close()


def pdf_apply(
    data: bytes, edits: list[dict[str, Any]], resolve_other: Any = None
) -> tuple[bytes, int, str | None]:
    """Page operations + text replacement via pypdf / PyMuPDF.

    ``resolve_other(path)`` returns bytes of a workspace file for merge ops.
    """
    from pypdf import PdfReader, PdfWriter

    applied = 0
    current = data
    for index, edit in enumerate(edits):
        op = str(edit.get("op") or "").strip().lower()
        try:
            if op == "replace_text":
                new_bytes, failure = _pdf_op_replace_text(current, edit, index)
                if failure:
                    return b"", applied, failure
                assert new_bytes is not None
                current = new_bytes
                applied += 1
                continue
            if op == "fix_fonts":
                new_bytes, failure = _pdf_op_fix_fonts(current, index)
                if failure:
                    return b"", applied, failure
                assert new_bytes is not None
                current = new_bytes
                applied += 1
                continue
            if op == "add_text_in_annot":
                new_bytes, failure = _pdf_op_add_text_in_annot(current, edit, index)
                if failure:
                    return b"", applied, failure
                assert new_bytes is not None
                current = new_bytes
                applied += 1
                continue
            if op == "add_text":
                new_bytes, failure = _pdf_op_add_text(current, edit, index)
                if failure:
                    return b"", applied, failure
                assert new_bytes is not None
                current = new_bytes
                applied += 1
                continue

            reader = PdfReader(io.BytesIO(current))
            writer = PdfWriter()
            if op == "delete_pages":
                pages = {int(p) for p in edit.get("pages") or []}
                total = len(reader.pages)
                bad = [p for p in pages if not 1 <= p <= total]
                if bad:
                    return b"", applied, f"edits[{index}]: pages out of range: {bad}"
                if len(pages) >= total:
                    return b"", applied, f"edits[{index}]: cannot delete every page"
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
            elif op == "reorder_pages":
                order = [int(p) for p in edit.get("order") or []]
                total = len(reader.pages)
                if sorted(order) != list(range(1, total + 1)):
                    return b"", applied, (
                        f"edits[{index}]: order must be a permutation of 1..{total}"
                    )
                for number in order:
                    writer.add_page(reader.pages[number - 1])
            elif op == "keep_pages":
                pages = list(dict.fromkeys(int(p) for p in edit.get("pages") or []))
                total = len(reader.pages)
                if not pages:
                    return b"", applied, f"edits[{index}]: pages is required"
                bad = [p for p in pages if not 1 <= p <= total]
                if bad:
                    return b"", applied, f"edits[{index}]: pages out of range: {bad}"
                for number in pages:
                    writer.add_page(reader.pages[number - 1])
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
                    f"edits[{index}]: unknown op {op!r} "
                    "(delete_pages | keep_pages | rotate | reorder_pages | merge | "
                    "replace_text | add_text | add_text_in_annot | fix_fonts)"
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
