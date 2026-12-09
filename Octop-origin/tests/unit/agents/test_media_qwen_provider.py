"""Qwen gateway video adapter: DashScope-style async submit + poll."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from octop.infra.agents.settings.media_qwen import (
    QWEN_VIDEO_BASE_URL,
    QwenMediaProvider,
)


def _provider(transport: httpx.AsyncBaseTransport) -> QwenMediaProvider:
    from octop.infra.agents.settings.media_qwen import register_qwen_media_provider

    register_qwen_media_provider()
    from octop_harness.config import MediaProviderConfig

    config = MediaProviderConfig(
        id="qwen-default",
        provider="qwen",
        api_key="test-key",
        base_url="https://maas.qianwenaiapi.com/compatible-mode/v1",
        image_model="qwen-image-3.0",
        video_model="happywan-prime",
    )
    client = httpx.AsyncClient(transport=transport)
    return QwenMediaProvider(config, client=client)


class _FakeTransport(httpx.AsyncBaseTransport):
    """Scripted responses: list of (match_substring, status, payload)."""

    def __init__(self, scripted: list[tuple[str, int, dict[str, Any]]]):
        self._scripted = scripted
        self.requests: list[httpx.Request] = []

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        for needle, status, payload in self._scripted:
            if needle in str(request.url):
                return httpx.Response(status, json=payload)
        return httpx.Response(404, json={"error": "unmatched"})


def _video_request_kwargs() -> dict[str, Any]:
    return {
        "prompt": "一只小猫在屋顶奔跑",
        "duration": 5,
        "aspect_ratio": "16:9",
        "resolution": "1080p",
        "generate_audio": True,
    }


@pytest.mark.anyio
async def test_submit_video_posts_dashscope_async_task() -> None:
    transport = _FakeTransport(
        [
            (
                "video-synthesis",
                200,
                {"output": {"task_id": "task-123"}, "request_id": "req"},
            )
        ]
    )
    from octop_harness.media.models import VideoGenerationRequest

    provider = _provider(transport)
    request = VideoGenerationRequest(**_video_request_kwargs())
    submission = await provider.submit_video(request)

    assert submission.task.task_id == "task-123"
    sent = transport.requests[0]
    assert "video-synthesis" in str(sent.url)
    assert sent.headers["X-DashScope-Async"].lower() == "enable"
    body = json.loads(sent.content)
    assert body["model"] == "happywan-prime"
    assert body["input"]["prompt"] == "一只小猫在屋顶奔跑"
    assert body["parameters"]["audio"] is True


@pytest.mark.anyio
async def test_poll_video_task_succeeds_with_video_url() -> None:
    transport = _FakeTransport(
        [
            (
                "/tasks/",
                200,
                {
                    "output": {
                        "task_status": "SUCCEEDED",
                        "video_url": "https://cdn.example.com/out.mp4",
                    }
                },
            )
        ]
    )
    from octop_harness.media.models import ProviderTask

    provider = _provider(transport)
    update = await provider.poll(ProviderTask(task_id="task-123", kind="video", model="happywan-prime"))
    assert update.status == "succeeded"
    assert update.artifacts[0].url == "https://cdn.example.com/out.mp4"


@pytest.mark.asyncio
async def test_poll_video_task_failed_raises() -> None:
    transport = _FakeTransport(
        [
            (
                "/tasks/",
                200,
                {"output": {"task_status": "FAILED", "message": "content rejected"}},
            )
        ]
    )
    from octop_harness.media.errors import MediaGenerationError
    from octop_harness.media.models import ProviderTask

    provider = _provider(transport)
    with pytest.raises(MediaGenerationError):
        await provider.poll(ProviderTask(task_id="task-x", kind="video", model="happywan-prime"))
