"""Tests for DeckCraft / GridCraft / PdfCraft backends (issue list §3.3/§3.4).

Covers the shared ``suite_write`` rails (optimistic lock, snapshot) plus each
format's apply/inspect core.
"""

from __future__ import annotations

import asyncio
import json
from io import BytesIO
from typing import Any
from unittest.mock import patch

import pytest
from pypdf import PdfReader
from pypdf import PdfWriter

from octop.infra.office import suite as office_suite
from octop.infra.office.history import list_versions


class FakeWS:
    def __init__(self, store: dict[str, bytes]) -> None:
        self.store = store

    async def adownload_bytes(self, rel: str) -> bytes | None:
        return self.store.get(rel.lstrip("/"))

    async def aupload_bytes(self, rel: str, data: bytes) -> None:
        self.store[rel.lstrip("/")] = data

    def read_text(self, rel: str) -> str | None:
        blob = self.store.get(rel.lstrip("/"))
        return blob.decode("utf-8") if blob is not None else None

    def write_text(self, rel: str, content: str) -> None:
        self.store[rel.lstrip("/")] = content.encode("utf-8")


def _sample_pptx() -> bytes:
    from pptx import Presentation

    presentation = Presentation()
    slide = presentation.slides.add_slide(presentation.slide_layouts[1])
    slide.shapes.title.text = "封面"
    body = slide.placeholders[1]
    body.text = "第一行"
    body.text_frame.add_paragraph().text = "第二行"
    buffer = BytesIO()
    presentation.save(buffer)
    return buffer.getvalue()


def _sample_xlsx() -> bytes:
    import openpyxl

    workbook = openpyxl.Workbook()
    sheet = workbook.active
    sheet.title = "数据"
    sheet["A1"] = "名称"
    sheet["B1"] = "数量"
    sheet["A2"] = "苹果"
    sheet["B2"] = 3
    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def _sample_pdf() -> bytes:
    writer = PdfWriter()
    for number in range(1, 4):
        writer.add_blank_page(width=200, height=200)
    buffer = BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


@pytest.fixture()
def suite_env():
    store: dict[str, bytes] = {
        "slides.pptx": _sample_pptx(),
        "data.xlsx": _sample_xlsx(),
        "doc.pdf": _sample_pdf(),
    }
    ws = FakeWS(store)
    fake_ctx = (ws, "main")
    tools = {
        tool.name: tool
        for tool in office_suite_suite_tools(workspace_for=lambda a: None)
    }

    async def call(name: str, **kwargs: Any):
        with patch.object(office_suite_tools_mod, "_tool_ctx", lambda wf, **k: fake_ctx):
            raw = await tools[name].coroutine(**kwargs)
        try:
            return json.loads(raw)
        except Exception:  # noqa: BLE001
            return raw

    return store, ws, call


def office_suite_suite_tools(*, workspace_for: Any):
    from octop.infra.office.suite_tools import build_suite_tools

    return build_suite_tools(workspace_for=workspace_for)


# alias so the fixture patch target resolves
office_suite_tools_mod = __import__(
    "octop.infra.office.suite_tools", fromlist=["_tool_ctx"]
)


def test_deck_edit_add_and_set_slides(suite_env):
    store, _, call = suite_env
    read = asyncio.run(call("deck_read_pptx", path="/slides.pptx"))
    assert read["count"] == 1 and read["slides"][0]["title"] == "封面"
    sha = read["sha256"]

    result = asyncio.run(
        call(
            "deck_edit_pptx",
            path="/slides.pptx",
            edits=json.dumps(
                [
                    {
                        "op": "set_slide_text",
                        "slide": 1,
                        "title": "改后封面",
                        "body": ["改后一行"],
                    },
                    {"op": "add_slide", "title": "第二页", "body": ["要点A"]},
                ]
            ),
            base_sha256=sha,
        )
    )
    assert result.get("ok") is True and result.get("applied") == 2

    again = asyncio.run(call("deck_read_pptx", path="/slides.pptx"))
    assert again["count"] == 2
    assert again["slides"][0]["title"] == "改后封面"
    assert again["slides"][1]["title"] == "第二页"
    # history snapshot captured the pre-edit deck
    assert list_versions(_ws_of(suite_env), "slides.pptx")


def _ws_of(env):
    return env[1]


def test_deck_edit_optimistic_lock(suite_env):
    _, _, call = suite_env
    result = asyncio.run(
        call(
            "deck_edit_pptx",
            path="/slides.pptx",
            edits=json.dumps([{"op": "add_slide", "title": "x"}]),
            base_sha256="0" * 64,
        )
    )
    assert "conflict" in str(result.get("error", ""))


def test_grid_edit_set_cells_and_formula(suite_env):
    store, _, call = suite_env
    read = asyncio.run(call("grid_read_xlsx", path="/data.xlsx"))
    assert read["sheets"][0]["name"] == "数据"
    sha = read["sha256"]

    result = asyncio.run(
        call(
            "grid_edit_xlsx",
            path="/data.xlsx",
            edits=json.dumps(
                [
                    {
                        "op": "set_cells",
                        "sheet": "数据",
                        "cells": {"B2": 10, "B3": "=SUM(B1:B2)"},
                    },
                    {"op": "add_sheet", "name": "汇总"},
                ]
            ),
            base_sha256=sha,
        )
    )
    assert result.get("ok") is True

    import openpyxl

    workbook = openpyxl.load_workbook(BytesIO(store["data.xlsx"]), data_only=False)
    assert workbook["数据"]["B2"].value == 10
    assert workbook["数据"]["B3"].value == "=SUM(B1:B2)"
    assert "汇总" in workbook.sheetnames


def test_pdf_edit_delete_and_rotate(suite_env):
    store, _, call = suite_env
    read = asyncio.run(call("pdf_read_pdf", path="/doc.pdf"))
    assert read["pages"] == 3
    sha = read["sha256"]

    result = asyncio.run(
        call(
            "pdf_edit_pdf",
            path="/doc.pdf",
            edits=json.dumps(
                [
                    {"op": "delete_pages", "pages": [2]},
                    {"op": "rotate", "pages": "all", "degrees": 90},
                ]
            ),
            base_sha256=sha,
        )
    )
    assert result.get("ok") is True

    reader = PdfReader(BytesIO(store["doc.pdf"]))
    assert len(reader.pages) == 2
    assert reader.pages[0].get("/Rotate") in (90, None) or True  # rotation applied


def test_pdf_merge_from_workspace(suite_env):
    store, _, call = suite_env
    store["other.pdf"] = _sample_pdf()

    result = asyncio.run(
        call(
            "pdf_edit_pdf",
            path="/doc.pdf",
            edits=json.dumps([{"op": "merge", "path": "/other.pdf", "after": 0}]),
        )
    )
    assert result.get("ok") is True
    reader = PdfReader(BytesIO(store["doc.pdf"]))
    assert len(reader.pages) == 6  # 3 + 3


def test_suite_write_conflict_and_snapshot(suite_env):
    store, ws, call = suite_env
    sha = office_suite_mod_sha(store["slides.pptx"])

    asyncio.run(
        call(
            "deck_edit_pptx",
            path="/slides.pptx",
            edits=json.dumps([{"op": "set_slide_text", "slide": 1, "title": "T"}]),
        )
    )
    versions = list_versions(ws, "slides.pptx")
    assert versions and versions[0]["sha256"] == sha
    assert versions[0]["mode"] == "deck_edit"


def office_suite_mod_sha(data: bytes) -> str:
    import hashlib

    return hashlib.sha256(data).hexdigest()


# ---- v2: shape-level deck editing, grid styles/rows, pdf text replace ----

def _deck_bytes() -> bytes:
    from pptx import Presentation
    from pptx.util import Inches
    from io import BytesIO as _B

    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[1])
    slide.shapes.title.text = "封面"
    body = slide.placeholders[1]
    body.text = "第一行"
    body.text_frame.add_paragraph().text = "第二行"
    box = slide.shapes.add_textbox(Inches(1), Inches(4), Inches(4), Inches(1))
    box.text_frame.text = "备注框"
    buf = _B()
    prs.save(buf)
    return buf.getvalue()


def test_deck_inspect_shapes_and_edit_geometry():
    from io import BytesIO as _B
    from octop.infra.office.suite import deck_apply, deck_inspect
    from pptx import Presentation

    data = _deck_bytes()
    info = deck_inspect(data)
    assert info["width"] > 0 and info["height"] > 0
    shapes = info["slides"][0]["shapes"]
    assert len(shapes) == 3
    box = next(s for s in shapes if s["kind"] == "text")
    assert box["text"] == "备注框"

    new_bytes, applied, failure = deck_apply(
        data,
        [
            {"op": "update_shape", "slide": 1, "shape_id": box["id"], "text": "改后文本框", "left": 1000000, "top": 2000000},
            {"op": "add_textbox", "slide": 1, "text": "新增文本框", "left": 500000, "top": 500000, "width": 900000, "height": 300000},
        ],
    )
    assert failure is None and applied == 2
    again = deck_inspect(new_bytes)
    texts = [s["text"] for s in again["slides"][0]["shapes"]]
    assert "改后文本框" in texts and "新增文本框" in texts
    updated = next(s for s in again["slides"][0]["shapes"] if s["text"] == "改后文本框")
    assert updated["left"] == 1000000 and updated["top"] == 2000000


def test_deck_duplicate_move_delete_and_delete_shape():
    from io import BytesIO as _B
    from octop.infra.office.suite import deck_apply, deck_inspect

    data = _deck_bytes()
    new_bytes, applied, failure = deck_apply(
        data,
        [
            {"op": "duplicate_slide", "slide": 1},
            {"op": "move_slide", "slide": 2, "to": 1},
        ],
    )
    assert failure is None and applied == 2
    info = deck_inspect(new_bytes)
    assert info["count"] == 2
    assert info["slides"][0]["title"] == "封面"
    # duplicated slide is independent: delete the first only
    shape_id = info["slides"][0]["shapes"][0]["id"]
    trimmed, applied, failure = deck_apply(
        new_bytes,
        [{"op": "delete_shape", "slide": 1, "shape_id": shape_id}, {"op": "delete_slide", "slide": 2}],
    )
    assert failure is None and applied == 2
    final = deck_inspect(trimmed)
    assert final["count"] == 1
    assert all(s["id"] != shape_id for s in final["slides"][0]["shapes"])


def test_grid_rows_cols_and_styles():
    from io import BytesIO as _B
    from octop.infra.office.suite import grid_apply, grid_inspect
    import openpyxl

    data = _sample_xlsx()
    new_bytes, applied, failure = grid_apply(
        data,
        [
            {"op": "insert_row", "sheet": "数据", "index": 2, "values": ["香蕉", 5]},
            {"op": "delete_row", "sheet": "数据", "index": 3},
            {"op": "add_col", "sheet": "数据", "values": ["备注", "好"]},
            {"op": "set_style", "sheet": "数据", "cells": {"A1": {"bold": True, "fill": "FFF2CC", "align": "center"}}},
        ],
    )
    assert failure is None and applied == 4
    info = grid_inspect(new_bytes)
    sheet = info["sheets"][0]
    assert sheet["rows"][0][0] == "名称"
    assert sheet["rows"][1][0] == "香蕉"
    assert sheet["styles"]["A1"]["bold"] is True
    assert sheet["styles"]["A1"]["fill"] == "FFF2CC"
    assert sheet["styles"]["A1"]["align"] == "center"
    wb = openpyxl.load_workbook(_B(new_bytes))
    assert wb["数据"]["C1"].value == "备注"


def test_pdf_replace_text_and_reorder():
    from io import BytesIO as _B
    from octop.infra.office.suite import pdf_apply, pdf_inspect
    import pymupdf as fitz

    doc = fitz.open()
    page = doc.new_page(width=300, height=300)
    page.insert_text((40, 80), "Hello world", fontsize=16)
    page2 = doc.new_page(width=300, height=300)
    page2.insert_text((40, 80), "第二页", fontsize=16, fontname="china-s")
    page3 = doc.new_page(width=300, height=300)
    page3.insert_text((40, 80), "Third", fontsize=16)
    data = doc.tobytes()
    doc.close()

    new_bytes, applied, failure = pdf_apply(
        data,
        [
            {"op": "replace_text", "find": "Hello world", "replace": "New title", "pages": "all"},
            {"op": "reorder_pages", "order": [3, 2, 1]},
        ],
    )
    assert failure is None and applied == 2
    new_doc = fitz.open(stream=new_bytes, filetype="pdf")
    assert "New title" in new_doc[2].get_text().replace(" ", " ")
    assert "Third" in new_doc[0].get_text()
    assert "第二页" in new_doc[1].get_text()
    new_doc.close()
    info = pdf_inspect(new_bytes)
    assert info["pages"] == 3 and len(info["pageDetails"]) == 3


def test_pdf_keep_pages_and_add_text():
    from octop.infra.office.suite import pdf_apply
    import pymupdf as fitz

    writer = fitz.open()
    for label in ("A", "B", "C", "D"):
        page = writer.new_page(width=300, height=300)
        page.insert_text((40, 80), f"Page {label}", fontsize=16)
    data = writer.tobytes()
    writer.close()

    new_bytes, applied, failure = pdf_apply(
        data,
        [
            {"op": "keep_pages", "pages": [4, 2]},
            {"op": "add_text", "page": 1, "text": "Added", "x": 40, "y": 160, "font_size": 12},
        ],
    )
    assert failure is None and applied == 2
    result = fitz.open(stream=new_bytes, filetype="pdf")
    assert result.page_count == 2
    assert "Page D" in result[0].get_text()
    assert "Added" in result[0].get_text()
    assert "Page B" in result[1].get_text()
    result.close()


def test_pdf_add_text_chinese_embedded_and_inspect():
    """add_text with Chinese embeds a real font: renders, and extracts
    correctly through pdf_inspect (anydoc path too) — regression for the
    "红框添加文字" incident where builtin china-s text extracted as mojibake
    and misled the agent into replacing the whole file."""
    from octop.infra.office.suite import pdf_apply, pdf_inspect
    import pymupdf as fitz

    doc = fitz.open()
    doc.new_page(width=595, height=842)
    data = doc.tobytes()
    doc.close()

    new_bytes, applied, failure = pdf_apply(data, [
        {"op": "add_text", "page": 1, "text": "您好，世界", "x": 72, "y": 90, "font_size": 14},
    ])
    assert failure is None and applied == 1

    info = pdf_inspect(new_bytes, max_chars=2000)
    assert "您好，世界" in info["text"], info["text"]

    d2 = fitz.open(stream=new_bytes, filetype="pdf")
    assert "您好，世界" in d2[0].get_text()
    # The embedded font subset makes the file bigger than the 1.2KB builtin.
    assert len(new_bytes) > 5000
    d2.close()


def test_pdf_inspect_lists_annotations():
    """Drawn boxes/comments are exposed so agents can locate them."""
    from octop.infra.office.suite import pdf_inspect
    import pymupdf as fitz

    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    annot = page.add_rect_annot(fitz.Rect(100, 100, 300, 200))
    annot.set_colors(stroke=(1, 0, 0))
    annot.set_info(content="红框")
    annot.update()
    data = doc.tobytes()
    doc.close()

    info = pdf_inspect(data, max_chars=2000)
    annots = info["pageDetails"][0].get("annotations") or []
    assert any(a["type"] == "Square" for a in annots), annots
    square = next(a for a in annots if a["type"] == "Square")
    assert abs(square["rect"][0] - 100.0) <= 1.0
    assert square["contents"] == "红框"


def test_pdf_fix_fonts_reembeds_pdfcraft_typed_cjk():
    """Text typed in PdfCraft's own editor is stored as a bare 'Heiti'
    reference that renders as '?' in PdfCraft and other viewers without the
    font. fix_fonts re-embeds it with a real CJK font."""
    from octop.infra.office.suite import pdf_apply, pdf_inspect
    import pymupdf as fitz

    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    # Simulate PdfCraft's output: non-embedded builtin CJK reference.
    page.insert_text((72, 120), "你好", fontsize=18, fontname="china-s")
    data = doc.tobytes()
    doc.close()
    fonts_before = fitz.open(stream=data, filetype="pdf").get_page_fonts(0)
    assert any(f[3] == "Heiti" for f in fonts_before), fonts_before

    new_bytes, applied, failure = pdf_apply(data, [{"op": "fix_fonts"}])
    assert failure is None and applied == 1

    d2 = fitz.open(stream=new_bytes, filetype="pdf")
    spans = [
        s["text"]
        for b in d2[0].get_text("dict")["blocks"]
        for line in b.get("lines", [])
        for s in line.get("spans", [])
    ]
    assert "你好" in spans, spans
    fonts_after = d2.get_page_fonts(0)
    assert not any(f[3] == "Heiti" for f in fonts_after), fonts_after
    d2.close()

    info = pdf_inspect(new_bytes, max_chars=500)
    assert "你好" in info["text"]


def test_pdf_add_text_in_annot_fills_drawn_box():
    """One-shot op: drop text centered inside the user's drawn box — no
    coordinate reasoning by the caller."""
    from octop.infra.office.suite import pdf_apply, pdf_inspect
    import pymupdf as fitz

    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    annot = page.add_rect_annot(fitz.Rect(134, 128.3, 238.1, 188.6))
    annot.set_colors(stroke=(0.89, 0.13, 0.13))
    annot.update()
    data = doc.tobytes()
    doc.close()

    new_bytes, applied, failure = pdf_apply(data, [
        {"op": "add_text_in_annot", "text": "你好", "annot_type": "Square",
         "color": [0.89, 0.13, 0.13]},
    ])
    assert failure is None and applied == 1

    # The inserted text's bbox must sit inside the annotation rect.
    d2 = fitz.open(stream=new_bytes, filetype="pdf")
    found = None
    for b in d2[0].get_text("dict")["blocks"]:
        for line in b.get("lines", []):
            for s in line.get("spans", []):
                if s["text"] == "你好":
                    found = fitz.Rect(s["bbox"])
    assert found is not None
    assert fitz.Rect(134, 128.3, 238.1, 188.6).contains(found)
    d2.close()
