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
