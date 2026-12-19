"""Tests for the office tool family (issue list §6.4).

Covers the third-tier additions: ``office_apply_edits`` (in-place,
format-preserving paragraph edits), the snapshot/undo chain
(``save_snapshot_async`` / list / restore) and the ``base_sha256`` optimistic
lock shared by ``office_update_docx`` / ``office_apply_edits``.
"""

from __future__ import annotations

import asyncio
import json
from io import BytesIO
from typing import Any
from unittest.mock import patch

import pytest
from docx import Document
from PIL import Image
from docx.shared import Inches

from octop.infra.office import tools as office_tools
from octop.infra.office.history import list_versions
from octop.infra.utils.doc_edit import DocxDocConverter


class FakeWS:
    """Minimal BackendWorkspace double backed by a dict."""

    def __init__(self, store: dict[str, bytes]) -> None:
        self.store = store

    async def adownload_bytes(self, rel: str) -> bytes | None:
        return self.store.get(rel.lstrip("/"))

    async def aupload_bytes(self, rel: str, data: bytes) -> None:
        self.store[rel.lstrip("/")] = data

    async def adelete(self, rel: str) -> None:
        self.store.pop(rel.lstrip("/"), None)

    def read_text(self, rel: str) -> str | None:
        blob = self.store.get(rel.lstrip("/"))
        return blob.decode("utf-8") if blob is not None else None

    def write_text(self, rel: str, content: str) -> None:
        self.store[rel.lstrip("/")] = content.encode("utf-8")


def _sample_docx(with_picture: bool = True) -> bytes:
    document = Document()
    document.add_paragraph("Original paragraph")
    if with_picture:
        image = BytesIO()
        Image.new("RGB", (30, 30), (200, 10, 10)).save(image, format="PNG")
        image.seek(0)
        document.add_picture(image, width=Inches(1))
    buffer = BytesIO()
    document.save(buffer)
    return buffer.getvalue()


@pytest.fixture()
def tool_bundle():
    store: dict[str, bytes] = {"report.docx": _sample_docx()}
    ws = FakeWS(store)
    fake_ctx = (ws, "main")
    tools = {
        tool.name: tool
        for tool in office_tools.build_office_tools(workspace_for=lambda a: None)
    }

    async def call(name: str, **kwargs: Any) -> dict[str, Any] | str:
        with patch.object(office_tools, "_tool_ctx", lambda wf, **k: fake_ctx):
            raw = await tools[name].coroutine(**kwargs)
        try:
            return json.loads(raw)
        except Exception:  # noqa: BLE001 - raw error strings stay strings
            return raw

    return store, ws, call


def test_apply_edits_replace_keeps_picture(tool_bundle):
    store, _, call = tool_bundle

    result = asyncio.run(
        call(
            "office_apply_edits",
            path="/report.docx",
            edits=json.dumps(
                [
                    {
                        "op": "replace",
                        "find": "Original paragraph",
                        "text": "Rewritten paragraph",
                    }
                ]
            ),
        )
    )
    assert result.get("ok") is True
    assert result.get("applied") == 1

    document = Document(BytesIO(store["report.docx"]))
    texts = [p.text for p in document.paragraphs]
    assert "Rewritten paragraph" in texts
    assert len(document.inline_shapes) == 1, "picture must survive in-place edit"


def test_apply_edits_insert_after_and_append(tool_bundle):
    store, _, call = tool_bundle
    result = asyncio.run(
        call(
            "office_apply_edits",
            path="/report.docx",
            edits=json.dumps(
                [
                    {"op": "insert_after", "find": "Original", "text": "Inserted"},
                    {"op": "append", "text": "Appended tail"},
                ]
            ),
        )
    )
    assert result.get("ok") is True and result.get("applied") == 2
    document = Document(BytesIO(store["report.docx"]))
    texts = [p.text for p in document.paragraphs]
    assert "Inserted" in texts and "Appended tail" in texts


def test_apply_edits_ambiguous_find_aborts_without_write(tool_bundle):
    store, _, call = tool_bundle
    # duplicate the paragraph so `find` matches twice
    document = Document(BytesIO(store["report.docx"]))
    document.add_paragraph("Original paragraph again")
    buffer = BytesIO()
    document.save(buffer)
    store["report.docx"] = buffer.getvalue()
    before = store["report.docx"]

    result = asyncio.run(
        call(
            "office_apply_edits",
            path="/report.docx",
            edits=json.dumps([{"op": "replace", "find": "Original", "text": "X"}]),
        )
    )
    assert "matches 2 paragraphs" in str(result.get("error", ""))
    assert store["report.docx"] == before, "failed batch must not write"


def test_apply_edits_optimistic_lock(tool_bundle):
    _, _, call = tool_bundle
    result = asyncio.run(
        call(
            "office_apply_edits",
            path="/report.docx",
            edits=json.dumps([{"op": "append", "text": "x"}]),
            base_sha256="0" * 64,
        )
    )
    assert "conflict" in str(result.get("error", ""))


def test_snapshot_and_restore_roundtrip(tool_bundle):
    store, ws, call = tool_bundle
    original_sha = office_tools._sha256(store["report.docx"])

    # an AI append triggers the automatic pre-edit snapshot
    asyncio.run(
        call(
            "office_update_docx",
            path="/report.docx",
            content="appended by ai",
            mode="append",
        )
    )
    versions = list_versions(ws, "report.docx")
    assert versions, "snapshot must exist after an AI write"
    assert versions[0]["sha256"] == original_sha

    # restore rolls the file back to the snapshot (by exact snapshot file name)
    result = asyncio.run(
        call(
            "office_restore_docx",
            path="/report.docx",
            file=versions[0]["file"],
        )
    )
    assert result.get("ok") is True
    document = Document(BytesIO(store["report.docx"]))
    assert "appended by ai" not in [p.text for p in document.paragraphs]
    assert len(document.inline_shapes) == 1

    # markdown round-trip of the restored content still matches
    markdown = DocxDocConverter.to_markdown(store["report.docx"])
    assert "Original paragraph" in markdown
