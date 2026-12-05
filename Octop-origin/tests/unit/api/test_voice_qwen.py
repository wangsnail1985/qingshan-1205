"""Unit tests for the Qwen voice adapter (omni chat + realtime websocket ASR)."""

from __future__ import annotations

import base64
import json
from typing import Any

import httpx
import pytest

import octop.infra.voice.adapters as voice_adapters
from octop.infra.db.repos.voice_providers import VoiceProviderRow
from octop.infra.errors import ErrorCode, OctopError
from octop.infra.voice.adapters import (
    QWEN_DEFAULT_BASE_URL,
    QWEN_DEFAULT_MODEL,
    _qwen_audio_mime,
    transcribe_qwen,
)


@pytest.fixture(autouse=True)
def _skip_url_guard(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _fake_guard(_url: str) -> None:
        return None

    monkeypatch.setattr(voice_adapters, "validate_https_url_resolved", _fake_guard)


def _qwen_row(
    *,
    extra: dict[str, Any] | None = None,
    api_key: str | None = "sk-test",
    base_url: str | None = None,
) -> VoiceProviderRow:
    return VoiceProviderRow(
        id=1,
        name="qwen-stt",
        kind="qwen",
        capability="stt",
        base_url=base_url,
        api_key=api_key,
        extra_json=json.dumps(extra) if extra else None,
        note=None,
        enabled=1,
        created_at=0,
        updated_at=0,
    )


@pytest.fixture
def mock_qwen_http(monkeypatch: pytest.MonkeyPatch) -> Any:
    """Install an httpx.MockTransport-backed AsyncClient inside adapters."""

    def install(handler: Any) -> None:
        original = httpx.AsyncClient

        def factory(**kwargs: Any) -> httpx.AsyncClient:
            kwargs["transport"] = httpx.MockTransport(handler)
            return original(**kwargs)

        monkeypatch.setattr(voice_adapters.httpx, "AsyncClient", factory)

    return install


async def test_transcribe_posts_audio_and_instruction(mock_qwen_http: Any) -> None:
    seen: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["auth"] = request.headers.get("Authorization")
        seen["body"] = json.loads(request.content.decode("utf-8"))
        return httpx.Response(200, json={"choices": [{"message": {"content": " 你好 "}}]})

    mock_qwen_http(handler)
    result = await transcribe_qwen(_qwen_row(), b"wav-bytes", mime="audio/wav", language="zh-CN")

    assert result.text == "你好"
    assert seen["url"] == f"{QWEN_DEFAULT_BASE_URL}/chat/completions"
    assert seen["auth"] == "Bearer sk-test"
    body = seen["body"]
    assert body["model"] == QWEN_DEFAULT_MODEL
    content = body["messages"][0]["content"]
    assert content[0]["type"] == "input_audio"
    assert content[0]["input_audio"]["format"] == "wav"
    assert content[0]["input_audio"]["data"] == (
        "data:audio/wav;base64," + base64.b64encode(b"wav-bytes").decode("ascii")
    )
    assert "逐字转写" in content[1]["text"]


async def test_transcribe_uses_configured_model_and_english_instruction(
    mock_qwen_http: Any,
) -> None:
    seen: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(request.content.decode("utf-8"))
        return httpx.Response(200, json={"choices": [{"message": {"content": "hello"}}]})

    mock_qwen_http(handler)
    row = _qwen_row(extra={"model": "qwen3.5-omni-flash"})
    result = await transcribe_qwen(row, b"mp3-bytes", mime="audio/mpeg", language="en-US")

    assert result.text == "hello"
    body = seen["body"]
    assert body["model"] == "qwen3.5-omni-flash"
    content = body["messages"][0]["content"]
    assert content[0]["input_audio"]["format"] == "mp3"
    assert content[1]["text"].startswith("Transcribe this audio verbatim")


async def test_transcribe_rejects_empty_choices(mock_qwen_http: Any) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"choices": []})

    mock_qwen_http(handler)
    with pytest.raises(RuntimeError):
        await transcribe_qwen(_qwen_row(), b"wav", mime="audio/wav", language="zh-CN")


async def test_transcribe_requires_api_key() -> None:
    with pytest.raises(ValueError):
        await transcribe_qwen(_qwen_row(api_key=None), b"wav", mime="audio/wav", language="zh-CN")


async def test_probe_reports_missing_credentials() -> None:
    result = await voice_adapters.test_stt(_qwen_row(api_key=None), "qwen", locale="en")

    assert result["ok"] is False
    assert result["error"]


def test_qwen_mime_mapping() -> None:
    assert _qwen_audio_mime("audio/wav") == "audio/wav"
    assert _qwen_audio_mime("audio/mpeg") == "audio/mpeg"
    with pytest.raises(OctopError) as exc:
        _qwen_audio_mime("audio/webm")
    assert exc.value.code == ErrorCode.VOICE_KIND_UNSUPPORTED
