"""Unit tests for the DeepSeek voice adapter (multipart ASR)."""

from __future__ import annotations

from typing import Any

import httpx
import pytest

import octop.infra.voice.adapters as voice_adapters
from octop.infra.db.repos.voice_providers import VoiceProviderRow
from octop.infra.voice.adapters import (
    DEEPSEEK_ASR_URL,
    transcribe_deepseek,
)


@pytest.fixture(autouse=True)
def _skip_url_guard(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _fake_guard(_url: str) -> None:
        return None

    monkeypatch.setattr(voice_adapters, "validate_https_url_resolved", _fake_guard)


def _deepseek_row(*, api_key: str | None = "sk-test") -> VoiceProviderRow:
    return VoiceProviderRow(
        id=2,
        name="deepseek-stt",
        kind="deepseek",
        capability="stt",
        base_url=None,
        api_key=api_key,
        extra_json=None,
        note=None,
        enabled=1,
        created_at=0,
        updated_at=0,
    )


@pytest.fixture
def mock_deepseek_http(monkeypatch: pytest.MonkeyPatch) -> Any:
    """Install an httpx.MockTransport-backed AsyncClient inside adapters."""

    def install(handler: Any) -> None:
        original = httpx.AsyncClient

        def factory(**kwargs: Any) -> httpx.AsyncClient:
            kwargs["transport"] = httpx.MockTransport(handler)
            return original(**kwargs)

        monkeypatch.setattr(voice_adapters.httpx, "AsyncClient", factory)

    return install


async def test_transcribe_posts_multipart_audio(mock_deepseek_http: Any) -> None:
    seen: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["auth"] = request.headers.get("Authorization")
        seen["content_type"] = request.headers.get("Content-Type", "")
        seen["body"] = request.content
        return httpx.Response(200, json={"text": " 今天天气怎么样 "})

    mock_deepseek_http(handler)
    result = await transcribe_deepseek(
        _deepseek_row(), b"wav-bytes", mime="audio/wav", language="zh-CN"
    )

    assert result.text == "今天天气怎么样"
    assert seen["url"] == DEEPSEEK_ASR_URL
    assert seen["auth"] == "Bearer sk-test"
    assert seen["content_type"].startswith("multipart/form-data")
    assert b'name="file"' in seen["body"]
    assert b"audio.wav" in seen["body"]
    # The browser locale is reduced to its primary subtag.
    assert b'name="language"' in seen["body"]
    assert b"zh" in seen["body"]


async def test_transcribe_uses_a_configured_endpoint(mock_deepseek_http: Any) -> None:
    seen: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        return httpx.Response(200, json={"text": "ok"})

    mock_deepseek_http(handler)
    row = _deepseek_row()
    object.__setattr__(row, "base_url", "https://asr.example.test/v1/tools/asr")
    await transcribe_deepseek(row, b"wav", mime="audio/wav", language="en-US")

    assert seen["url"] == "https://asr.example.test/v1/tools/asr"


async def test_transcribe_surfaces_provider_errors(mock_deepseek_http: Any) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": {"message": "Authentication Fails"}})

    mock_deepseek_http(handler)
    with pytest.raises(httpx.HTTPStatusError):
        await transcribe_deepseek(_deepseek_row(), b"wav", mime="audio/wav", language="zh-CN")


async def test_transcribe_requires_api_key() -> None:
    with pytest.raises(ValueError):
        await transcribe_deepseek(
            _deepseek_row(api_key=None), b"wav", mime="audio/wav", language="zh-CN"
        )


async def test_probe_reports_missing_credentials() -> None:
    result = await voice_adapters.test_stt(_deepseek_row(api_key=None), "deepseek", locale="en")

    assert result["ok"] is False
    assert result["error"]


def test_preset_is_listed_for_stt() -> None:
    from octop.infra.voice.presets import load_voice_presets

    preset = next(item for item in load_voice_presets() if item["id"] == "deepseek-stt")

    assert preset["kind"] == "deepseek"
    assert preset["capability"] == "stt"
    assert preset["requires_key"] is True
