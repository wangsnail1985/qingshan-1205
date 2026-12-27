"""Tests for optional knowledge-base OCR configuration and routing."""

from __future__ import annotations

import logging
from pathlib import Path
from types import SimpleNamespace

import pytest
from pypdf import PdfWriter

from octop.infra.knowledge import ocr
from octop.infra.knowledge.parse import parse_document


def test_warns_when_enabled_local_ocr_deps_are_missing(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setattr(ocr, "local_ocr_deps_available", lambda: False)
    monkeypatch.setattr(ocr, "pdf_ocr_deps_available", lambda: False)
    values = {
        "knowledge_ocr_enabled": "true",
        "knowledge_ocr_backend": "onnx",
    }

    with caplog.at_level(logging.WARNING):
        ocr.warn_if_local_ocr_deps_missing(values.get)

    assert "knowledge-ocr" in caplog.text


def test_skips_ocr_dep_warning_when_runtime_is_present_or_unused(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setattr(ocr, "local_ocr_deps_available", lambda: True)
    enabled = {"knowledge_ocr_enabled": "true", "knowledge_ocr_backend": "onnx"}
    disabled = {"knowledge_ocr_enabled": "false", "knowledge_ocr_backend": "onnx"}
    remote = {
        "knowledge_ocr_enabled": "true",
        "knowledge_ocr_backend": "remote",
        "knowledge_ocr_model": "vision-1",
        "knowledge_ocr_provider_id": "7",
    }

    with caplog.at_level(logging.WARNING):
        ocr.warn_if_local_ocr_deps_missing(enabled.get)
        ocr.warn_if_local_ocr_deps_missing(disabled.get)
        monkeypatch.setattr(ocr, "local_ocr_deps_available", lambda: False)
        ocr.warn_if_local_ocr_deps_missing(remote.get)

    assert caplog.records == []


def test_ocr_disabled_by_default() -> None:
    capability = ocr.get_ocr_capability(lambda _key: None)

    assert capability["enabled"] is False
    assert capability["backend"] == "onnx"
    assert capability["usable"] is False


def test_set_local_ocr_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    values: dict[str, str] = {}
    monkeypatch.setattr(ocr, "local_ocr_deps_available", lambda: True)

    ocr.set_ocr_settings(
        values.__setitem__,
        enabled=True,
        backend="onnx",
        model=None,
        provider_id=None,
    )

    assert values == {
        "knowledge_ocr_enabled": "true",
        "knowledge_ocr_backend": "onnx",
        "knowledge_ocr_model": "rapidocr",
        "knowledge_ocr_provider_id": "",
    }


def test_remote_ocr_requires_image_capable_model() -> None:
    provider = SimpleNamespace(
        enabled=True,
        api_key="secret",
        base_url="https://example.test/v1",
        name="Remote",
        get_models=lambda: [
            {"id": "text-only", "input": ["text"]},
            {"id": "vision-1", "input": ["text", "image"]},
        ],
    )
    repo = SimpleNamespace(get=lambda provider_id: provider if provider_id == 7 else None)
    values: dict[str, str] = {}

    with pytest.raises(ValueError, match="provider is not ready"):
        ocr.set_ocr_settings(
            values.__setitem__,
            enabled=True,
            backend="remote",
            model="text-only",
            provider_id="7",
            provider_repo=repo,
        )

    ocr.set_ocr_settings(
        values.__setitem__,
        enabled=True,
        backend="remote",
        model="vision-1",
        provider_id="7",
        provider_repo=repo,
    )
    assert ocr.get_ocr_capability(values.get, repo)["usable"] is True


def test_image_and_blank_pdf_use_ocr(tmp_path: Path) -> None:
    image = tmp_path / "scan.png"
    image.write_bytes(b"not-decoded-by-the-fake")
    pdf = tmp_path / "scan.pdf"
    writer = PdfWriter()
    writer.add_blank_page(width=72, height=72)
    with pdf.open("wb") as output:
        writer.write(output)
    calls: list[Path] = []

    def fake_ocr(path: Path) -> str:
        calls.append(path)
        return "recognized text"

    assert parse_document(image, ocr=fake_ocr) == "recognized text"
    assert parse_document(pdf, ocr=fake_ocr) == "recognized text"
    assert calls == [image, pdf]


def test_text_pdf_does_not_require_ocr(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pdf = tmp_path / "text.pdf"
    pdf.write_bytes(b"placeholder")

    class Page:
        @staticmethod
        def extract_text() -> str:
            return "embedded text"

    monkeypatch.setattr(
        "pypdf.PdfReader",
        lambda _path: SimpleNamespace(pages=[Page()]),
    )

    def unexpected_ocr(_path: Path) -> str:
        raise AssertionError("OCR must not run for a text PDF")

    assert parse_document(pdf, ocr=unexpected_ocr) == "embedded text"


def test_image_requires_enabled_ocr(tmp_path: Path) -> None:
    image = tmp_path / "scan.jpg"
    image.write_bytes(b"image")

    with pytest.raises(RuntimeError, match="OCR is not enabled"):
        parse_document(image)


def test_local_ocr_joins_rapidocr_text_lines(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    image = tmp_path / "scan.png"
    image.write_bytes(b"image")

    def engine(_data: bytes) -> SimpleNamespace:
        return SimpleNamespace(txts=("第一行", "Second line"))

    monkeypatch.setattr(ocr, "_rapidocr_engine", lambda: engine)

    assert ocr._extract_local(image) == "第一行\nSecond line"


def test_remote_ocr_sends_image_block(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    image = tmp_path / "scan.png"
    image.write_bytes(b"image")
    messages: list[object] = []

    class Model:
        @staticmethod
        def invoke(value: list[object]) -> SimpleNamespace:
            messages.extend(value)
            return SimpleNamespace(content="remote text")

    monkeypatch.setattr(ocr, "build_probe_chat_model", lambda *_a, **_k: Model())
    extractor = ocr._RemoteOcr(SimpleNamespace(), "vision")

    assert extractor(image) == "remote text"
    content = messages[0].content
    assert content[1]["type"] == "image_url"
    assert content[1]["image_url"]["url"].startswith("data:image/png;base64,")


def _remote_extractor(monkeypatch: pytest.MonkeyPatch, reply: object) -> ocr._RemoteOcr:
    """Build a ``_RemoteOcr`` whose model returns *reply* (str or a per-call cycle)."""

    replies = list(reply) if isinstance(reply, list) else None

    class Model:
        calls = 0

        @staticmethod
        def invoke(_value: list[object]) -> SimpleNamespace:
            if replies is not None:
                text = replies[Model.calls % len(replies)]
                Model.calls += 1
                return SimpleNamespace(content=text)
            return SimpleNamespace(content=reply)

    monkeypatch.setattr(ocr, "build_probe_chat_model", lambda *_a, **_k: Model())
    return ocr._RemoteOcr(SimpleNamespace(), "vision")


@pytest.mark.parametrize(
    "refusal",
    [
        "No image was attached. Please upload an image.",
        "I don't see an image attached to your message. Please upload the image you'd "
        "like me to transcribe, and I'll provide the exact transcription.",
        "未收到图片，请上传图片后重试。",
    ],
)
def test_remote_ocr_ignores_no_image_refusal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, refusal: str
) -> None:
    """A refusal is not source text: indexing it would mark the document ready with junk."""
    image = tmp_path / "scan.png"
    image.write_bytes(b"image")

    assert _remote_extractor(monkeypatch, refusal)(image) == ""


def test_remote_ocr_keeps_long_page_that_mentions_uploading_an_image(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The refusal filter must not drop real transcriptions that happen to mention an image."""
    image = tmp_path / "scan.png"
    image.write_bytes(b"image")
    page = (
        "No image was attached. Please upload an image. "
        + "发票明细：办公用品 128.00 元，差旅费 340.00 元。" * 12
    )

    assert _remote_extractor(monkeypatch, page)(image) == page


def test_remote_ocr_skips_refusal_page_but_keeps_transcribed_page(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Refusals are dropped per page, so a partly readable document keeps its good pages."""
    pdf = tmp_path / "scan.pdf"
    pdf.write_bytes(b"%PDF-1.4")
    monkeypatch.setattr(
        ocr,
        "_image_inputs",
        lambda _path: iter(
            [
                (1, b"page-1", "image/png"),
                (2, b"page-2", "image/png"),
            ]
        ),
    )

    extractor = _remote_extractor(
        monkeypatch,
        ["No image was attached. Please upload an image.", "第二页正文"],
    )

    assert extractor(pdf) == "第二页正文"
    assert extractor.extract_pages(pdf) == [(2, "第二页正文")]


def test_remote_ocr_pages_keep_page_numbers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Scanned PDFs OCR page by page so citations can point at 第N页."""
    pdf = tmp_path / "scan.pdf"
    pdf.write_bytes(b"%PDF-1.4")
    monkeypatch.setattr(
        ocr,
        "_image_inputs",
        lambda _path: iter(
            [
                (1, b"page-1", "image/png"),
                (2, b"page-2", "image/png"),
                (3, b"page-3", "image/png"),
            ]
        ),
    )

    extractor = _remote_extractor(monkeypatch, ["第一页正文", "", "第三页正文"])

    assert extractor.extract_pages(pdf) == [(1, "第一页正文"), (3, "第三页正文")]


def test_qwen_ocr_specialized_model_gets_image_only_message(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """qwen-vl-ocr and friends do not take a transcription prompt: send image only."""
    image = tmp_path / "scan.png"
    image.write_bytes(b"image")
    messages: list[object] = []

    class Model:
        @staticmethod
        def invoke(value: list[object]) -> SimpleNamespace:
            messages.extend(value)
            return SimpleNamespace(content="发票抬头：青松科技有限公司")

    monkeypatch.setattr(ocr, "build_probe_chat_model", lambda *_a, **_k: Model())

    assert ocr._RemoteOcr(SimpleNamespace(), "qwen-vl-ocr")(image) == "发票抬头：青松科技有限公司"

    content = messages[0].content
    assert [part["type"] for part in content] == ["image_url"]
    assert content[0]["image_url"]["url"].startswith("data:image/png;base64,")


def test_generic_vision_model_gets_transcription_prompt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    image = tmp_path / "scan.png"
    image.write_bytes(b"image")
    messages: list[object] = []

    class Model:
        @staticmethod
        def invoke(value: list[object]) -> SimpleNamespace:
            messages.extend(value)
            return SimpleNamespace(content="text")

    monkeypatch.setattr(ocr, "build_probe_chat_model", lambda *_a, **_k: Model())

    assert ocr._RemoteOcr(SimpleNamespace(), "qwen-vl-max")(image) == "text"

    content = messages[0].content
    assert [part["type"] for part in content] == ["text", "image_url"]


def test_local_ocr_pages_keep_page_numbers(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pdf = tmp_path / "scan.pdf"
    pdf.write_bytes(b"%PDF-1.4")

    def engine(_data: bytes) -> SimpleNamespace:
        return SimpleNamespace(txts=("本地识别文本",))

    monkeypatch.setattr(ocr, "_rapidocr_engine", lambda: engine)
    monkeypatch.setattr(
        ocr,
        "_image_inputs",
        lambda _path: iter([(1, b"p1", "image/png"), (2, b"p2", "image/png")]),
    )

    assert ocr._extract_pages_local(pdf) == [(1, "本地识别文本"), (2, "本地识别文本")]
    assert ocr._extract_local(pdf) == "本地识别文本\n\n本地识别文本"


def test_is_vision_model_recognizes_ocr_named_models() -> None:
    from octop.infra.agents.providers.model_flags import is_vision_model

    assert is_vision_model({"id": "qwen-vl-ocr-latest"})
    assert is_vision_model({"id": "qwen3-ocr"})
    assert is_vision_model({"id": "qwen-vl-max"})
    assert not is_vision_model({"id": "qwen-turbo"})


def test_remote_ocr_skips_failed_page_but_keeps_good_pages(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A vision-model failure on one page must not fail the whole document."""
    pdf = tmp_path / "scan.pdf"
    pdf.write_bytes(b"%PDF-1.4")
    monkeypatch.setattr(
        ocr,
        "_image_inputs",
        lambda _path: iter(
            [
                (1, b"page-1", "image/png"),
                (2, b"page-2", "image/png"),
                (3, b"page-3", "image/png"),
            ]
        ),
    )

    class Model:
        calls = 0

        @staticmethod
        def invoke(_value: list[object]) -> SimpleNamespace:
            Model.calls += 1
            if Model.calls == 2:
                raise RuntimeError("gateway reset")
            return SimpleNamespace(content=f"第{Model.calls}页正文")

    monkeypatch.setattr(ocr, "build_probe_chat_model", lambda *_a, **_k: Model())
    extractor = ocr._RemoteOcr(SimpleNamespace(), "vision")

    assert extractor.extract_pages(pdf) == [(1, "第1页正文"), (3, "第3页正文")]


def _deepseek_provider(**overrides):
    row = {
        "id": 1,
        "name": "DeepSeek",
        "base_url": "https://api.deepseek.com/v1",
        "api_key": "sk-test",
        "enabled": True,
        "kind": "openai",
        "extra_json": "{}",
    }
    row.update(overrides)
    return SimpleNamespace(**row)


def test_detects_deepseek_ocr_provider_by_host() -> None:
    assert ocr.is_deepseek_ocr_provider(_deepseek_provider()) is True
    assert (
        ocr.is_deepseek_ocr_provider(
            _deepseek_provider(base_url="https://maas.qianwenaiapi.com/compatible-mode/v1")
        )
        is False
    )
    assert ocr.is_deepseek_ocr_provider(None) is False


def test_remote_ready_accepts_deepseek_without_vision_model() -> None:
    """DeepSeek's OCR endpoint needs no model id, so a reachable provider is enough."""
    assert ocr._remote_ready(_deepseek_provider(), "deepseek-ocr") is True
    # A non-DeepSeek provider still needs a vision-capable model.
    other = _deepseek_provider(base_url="https://example.test/v1")
    other.get_models = lambda: [{"id": "text-only", "enabled": True, "input": ["text"]}]
    assert ocr._remote_ready(other, "text-only") is False


def test_remote_ocr_extractor_routes_deepseek_to_tools_endpoint() -> None:
    extractor = ocr._remote_ocr_extractor(_deepseek_provider(), "deepseek-ocr")
    assert isinstance(extractor, ocr._DeepSeekToolsOcr)
    chat = ocr._remote_ocr_extractor(
        _deepseek_provider(base_url="https://example.test/v1"), "some-vl"
    )
    assert isinstance(chat, ocr._RemoteOcr)


class _FakeResponse:
    def __init__(self, status_code: int, text: str) -> None:
        self.status_code = status_code
        self.text = text


class _FakeClient:
    def __init__(self, response: _FakeResponse, recorder: dict) -> None:
        self._response = response
        self._recorder = recorder

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        return False

    def post(self, url, headers=None, data=None, files=None):
        self._recorder["url"] = url
        self._recorder["headers"] = headers
        self._recorder["data"] = data
        self._recorder["files"] = files
        return self._response


def test_deepseek_tools_ocr_parses_pages(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    payload = (
        "\n\n"
        '{"id":"ocr-1","object":"ocr.result","page_count":2,"pages":['
        '{"index":0,"text":"第一页","finish_reason":"stop"},'
        '{"index":1,"text":"第二页","finish_reason":"stop"}]}'
    )
    recorder: dict = {}

    def fake_client(timeout=None):
        return _FakeClient(_FakeResponse(200, payload), recorder)

    monkeypatch.setattr(ocr.httpx, "Client", fake_client)
    document = tmp_path / "scan.pdf"
    document.write_bytes(b"%PDF-1.4 fake")

    extractor = ocr._DeepSeekToolsOcr(_deepseek_provider())
    units = extractor.extract_pages(document)

    assert units == [(1, "第一页"), (2, "第二页")]
    assert recorder["url"] == "https://api.deepseek.com/v1/tools/ocr"
    assert recorder["data"] == {"purpose": "text_recognition"}
    assert recorder["files"]["file"][0] == "scan.pdf"
    assert recorder["headers"]["Authorization"] == "Bearer sk-test"


def test_deepseek_tools_ocr_maps_service_errors(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    document = tmp_path / "scan.pdf"
    document.write_bytes(b"%PDF-1.4 fake")

    cases = [
        (402, "{}", "余额不足"),
        (413, "{}", "100 MiB"),
        (429, "{}", "并发"),
        (400, '{"error":{"message":"The file is password-protected"}}', "password-protected"),
    ]
    for status, body, needle in cases:
        recorder: dict = {}

        def fake_client(timeout=None, _status=status, _body=body, _recorder=recorder):
            return _FakeClient(_FakeResponse(_status, _body), _recorder)

        monkeypatch.setattr(ocr.httpx, "Client", fake_client)
        extractor = ocr._DeepSeekToolsOcr(_deepseek_provider())
        with pytest.raises(RuntimeError) as excinfo:
            extractor.extract_pages(document)
        assert needle in str(excinfo.value)


def test_deepseek_tools_ocr_reports_error_object_inside_200(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    body = '{"error":{"message":"OCR did not finish in time"}}'
    recorder: dict = {}

    def fake_client(timeout=None):
        return _FakeClient(_FakeResponse(200, body), recorder)

    monkeypatch.setattr(ocr.httpx, "Client", fake_client)
    document = tmp_path / "scan.pdf"
    document.write_bytes(b"%PDF-1.4 fake")

    extractor = ocr._DeepSeekToolsOcr(_deepseek_provider())
    with pytest.raises(RuntimeError) as excinfo:
        extractor.extract_pages(document)
    assert "did not finish" in str(excinfo.value)


def test_deepseek_tools_ocr_retries_when_pages_are_missing(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    """A truncated upload yields fewer pages without any error; retry it."""
    partial = (
        '{"page_count":1,"pages":[{"index":0,"text":"只有一页","finish_reason":"stop"}]}'
    )
    complete = (
        '{"page_count":2,"pages":[{"index":0,"text":"第一页","finish_reason":"stop"},'
        '{"index":1,"text":"第二页","finish_reason":"stop"}]}'
    )
    calls: list[str] = []

    class _SequenceClient:
        def __init__(self, timeout=None):
            self._index = len(calls)

        def __enter__(self):
            return self

        def __exit__(self, *exc_info):
            return False

        def post(self, url, headers=None, data=None, files=None):
            body = partial if len(calls) == 0 else complete
            calls.append(body)
            return _FakeResponse(200, body)

    monkeypatch.setattr(ocr.httpx, "Client", _SequenceClient)
    document = tmp_path / "scan.pdf"
    document.write_bytes(b"%PDF-1.4 fake")

    extractor = ocr._DeepSeekToolsOcr(_deepseek_provider())
    # The fake PDF has no readable page count, so the check is skipped.
    assert extractor.extract_pages(document) == [(1, "只有一页")]
    assert len(calls) == 1


def test_deepseek_tools_ocr_reports_missing_pages(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    """When every attempt returns fewer pages than the document has, fail loudly."""
    document = tmp_path / "scan.pdf"
    document.write_bytes(b"%PDF-1.4 fake")
    monkeypatch.setattr(ocr, "_document_page_count", lambda path: 5)

    partial = '{"page_count":1,"pages":[{"index":0,"text":"一页"}]}'
    calls: list[int] = []

    class _PartialClient:
        def __init__(self, timeout=None):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *exc_info):
            return False

        def post(self, url, headers=None, data=None, files=None):
            calls.append(1)
            return _FakeResponse(200, partial)

    monkeypatch.setattr(ocr.httpx, "Client", _PartialClient)
    extractor = ocr._DeepSeekToolsOcr(_deepseek_provider())
    with pytest.raises(RuntimeError) as excinfo:
        extractor.extract_pages(document)
    assert "1/5" in str(excinfo.value)
    assert len(calls) == ocr._DEEPSEEK_OCR_ATTEMPTS
