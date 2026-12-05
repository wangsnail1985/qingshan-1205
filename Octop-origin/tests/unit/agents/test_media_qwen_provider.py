"""Tests for the app-side Qwen OpenAI-compatible media adapter."""

from __future__ import annotations

import base64
import json

import httpx
import pytest
from octop_harness import MediaProviderConfig
from octop_harness.media import ImageGenerationRequest, VideoGenerationRequest
from octop_harness.media.errors import MediaGenerationError

from octop.infra.agents.settings.media_qwen import (
    QWEN_BASE_URL,
    QwenMediaProvider,
    register_qwen_media_provider,
)

_PNG = b"\x89PNG\r\n\x1a\nfake-image-bytes"


def _config() -> MediaProviderConfig:
    register_qwen_media_provider()
    return MediaProviderConfig(
        id="qwen-default",
        provider="qwen",
        api_key="qwen-secret-test",
        base_url=QWEN_BASE_URL,
        image_model="qwen-image-3.0-pro",
        video_model="",
        image_enabled=True,
        video_enabled=False,
    )


@pytest.mark.asyncio
async def test_submit_image_posts_an_openai_images_request() -> None:
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["auth"] = request.headers.get("Authorization")
        seen["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={"data": [{"b64_json": base64.b64encode(_PNG).decode()}]},
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        provider = QwenMediaProvider(_config(), client=client)
        submission = await provider.submit_image(
            ImageGenerationRequest(prompt="a blue circle", count=2, size="1024*1024")
        )

    assert seen["url"] == f"{QWEN_BASE_URL}/images/generations"
    assert seen["auth"] == "Bearer qwen-secret-test"
    assert seen["body"] == {
        "model": "qwen-image-3.0-pro",
        "prompt": "a blue circle",
        "n": 2,
        "size": "1024x1024",
    }
    assert submission.task is None
    assert submission.artifacts[0].data == _PNG


@pytest.mark.asyncio
async def test_submit_image_accepts_url_artifacts() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"data": [{"url": "https://cdn.example.test/generated.png"}]},
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        provider = QwenMediaProvider(_config(), client=client)
        submission = await provider.submit_image(ImageGenerationRequest(prompt="a blue circle"))

    assert submission.artifacts[0].url == "https://cdn.example.test/generated.png"


@pytest.mark.asyncio
async def test_submit_image_surfaces_provider_errors() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            400,
            json={"error": {"message": 'Required parameter "model" missing from request.'}},
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        provider = QwenMediaProvider(_config(), client=client)
        with pytest.raises(MediaGenerationError):
            await provider.submit_image(ImageGenerationRequest(prompt="a blue circle"))


@pytest.mark.asyncio
async def test_submit_video_is_rejected() -> None:
    provider = QwenMediaProvider(_config())

    with pytest.raises(MediaGenerationError):
        await provider.submit_video(VideoGenerationRequest(prompt="a blue circle"))
