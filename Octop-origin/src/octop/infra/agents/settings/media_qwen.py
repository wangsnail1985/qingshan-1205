"""OpenAI-compatible image adapter for the Qwen MaaS gateway."""

from __future__ import annotations

import base64
from collections.abc import Mapping
from typing import Any

import httpx
from octop_harness.media.errors import MediaGenerationError
from octop_harness.media.http import BearerJsonMediaProvider, provider_payload_error
from octop_harness.media.models import (
    ImageGenerationRequest,
    MediaCapabilities,
    MediaJobUpdate,
    MediaSubmission,
    ProviderTask,
    RemoteArtifact,
    VideoGenerationRequest,
)

QWEN_BASE_URL = "https://maas.qianwenaiapi.com/compatible-mode/v1"
QWEN_API_KEY_ENV = "QWEN_API_KEY"
QWEN_IMAGE_MODELS: tuple[str, ...] = (
    "qwen-image-3.0-pro",
    "qwen-image-3.0",
    "qwen-image-2.1-pro",
    "qwen-image-2.0-pro",
)


class QwenMediaProvider(BearerJsonMediaProvider):
    """Call the OpenAI-compatible images API exposed by the Qwen gateway."""

    provider_id = "qwen"
    capabilities = MediaCapabilities(
        image_generation=True,
        video_generation=False,
    )

    async def _submit_image(
        self,
        client: httpx.AsyncClient,
        request: ImageGenerationRequest,
    ) -> MediaSubmission:
        if request.reference_images:
            raise MediaGenerationError(
                "The Qwen OpenAI-compatible endpoint does not accept reference images.",
                code="unsupported_request",
                category="validation",
                remediation="adjust_prompt",
                model_instruction="Do not retry. Ask the user for a text-only image prompt.",
            )
        # Only standard OpenAI images fields are sent; the gateway rejects unknown ones.
        body: dict[str, Any] = {
            "model": self.image_model,
            "prompt": request.prompt,
            "n": request.count,
        }
        if request.size:
            body["size"] = request.size.replace("*", "x").replace("X", "x")

        payload = await self._request_json(client, "POST", "/images/generations", json=body)
        error = payload.get("error")
        if isinstance(error, Mapping) and error:
            raise provider_payload_error(error, fallback="Qwen image generation failed")
        rows = payload.get("data")
        if not isinstance(rows, list) or not rows:
            raise MediaGenerationError("Qwen image generation returned no images")

        artifacts: list[RemoteArtifact] = []
        for row in rows:
            if not isinstance(row, Mapping):
                continue
            encoded = row.get("b64_json")
            if isinstance(encoded, str) and encoded:
                try:
                    data = base64.b64decode(encoded, validate=True)
                except ValueError as exc:
                    raise MediaGenerationError("Qwen returned invalid base64 image data") from exc
                artifacts.append(RemoteArtifact(data=data, media_type="image/png", extension="png"))
                continue
            url = row.get("url")
            if isinstance(url, str) and url:
                artifacts.append(RemoteArtifact(url=url, media_type="image/png", extension="png"))
        if not artifacts:
            raise MediaGenerationError("Qwen image generation returned no usable images")
        return MediaSubmission(artifacts=tuple(artifacts))

    async def _submit_video(
        self,
        client: httpx.AsyncClient,
        request: VideoGenerationRequest,
    ) -> MediaSubmission:
        del client, request
        raise MediaGenerationError(
            "The Qwen OpenAI-compatible endpoint does not expose video generation.",
            code="model_not_found",
            category="authorization",
            remediation="configure_model",
            model_instruction=(
                "Do not retry. Tell the user to route video generation to a provider that supports it."
            ),
        )

    async def _poll_task(
        self,
        client: httpx.AsyncClient,
        task: ProviderTask,
    ) -> MediaJobUpdate:
        del client, task
        raise MediaGenerationError(
            "Qwen image generation is synchronous and returns no task to poll.",
            code="unsupported_request",
            category="validation",
        )


def register_qwen_media_provider() -> None:
    """Teach the pinned harness about this app-side adapter.

    ``octop-harness`` keeps a closed provider table, so the app registers the
    Qwen adapter into it rather than forking the package.
    """
    from octop_harness import config as harness_config  # noqa: PLC0415
    from octop_harness.media import registry as harness_registry  # noqa: PLC0415

    harness_config._MEDIA_PROVIDER_DEFAULTS.setdefault(
        "qwen",
        (QWEN_API_KEY_ENV, QWEN_BASE_URL, QWEN_IMAGE_MODELS[0], ""),
    )
    harness_registry.BUILTIN_MEDIA_PROVIDERS.setdefault("qwen", QwenMediaProvider)


__all__ = [
    "QWEN_API_KEY_ENV",
    "QWEN_BASE_URL",
    "QWEN_IMAGE_MODELS",
    "QwenMediaProvider",
    "register_qwen_media_provider",
]
