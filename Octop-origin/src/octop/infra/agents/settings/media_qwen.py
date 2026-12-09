"""Adapters for the Qwen MaaS gateway (qianwenai).

Two protocol surfaces on the same platform:
- Images: OpenAI-compatible ``POST /images/generations`` (synchronous).
- Video (happywan-prime and later wan models): DashScope-style async tasks on
  ``cn-beijing.maas.qianwenaiapi.com/api/v1`` - submit via
  ``services/aigc/video-generation/video-synthesis`` with the
  ``X-DashScope-Async: enable`` header, then poll ``tasks/{task_id}``.
"""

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
    MediaJobStatus,
    MediaJobUpdate,
    MediaSubmission,
    ProviderTask,
    RemoteArtifact,
    VideoGenerationRequest,
)

QWEN_BASE_URL = "https://maas.qianwenaiapi.com/compatible-mode/v1"
QWEN_VIDEO_BASE_URL = "https://cn-beijing.maas.qianwenaiapi.com/api/v1"
QWEN_API_KEY_ENV = "QWEN_API_KEY"
QWEN_VIDEO_MODEL = "happywan-prime"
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
        video_generation=True,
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
        """Submit a happywan video task on the DashScope-compatible endpoint.

        The video surface lives on a different host than the image API, so
        this uses an absolute URL instead of ``self._config.base_url``.
        """
        parameters: dict[str, Any] = {
            "reference_task_type": "auto",
            "resolution": request.resolution.upper(),
            "ratio": request.aspect_ratio,
            "duration": request.duration,
            "audio": request.generate_audio,
        }
        if request.seed is not None:
            parameters["seed"] = request.seed
        input_payload: dict[str, Any] = {"prompt": request.prompt}
        media: list[dict[str, str]] = []
        if request.first_frame:
            media.append({"type": "first_frame", "url": request.first_frame})
        if request.last_frame:
            media.append({"type": "last_frame", "url": request.last_frame})
        for image in request.reference_images:
            media.append({"type": "reference_image", "url": image})
        if media:
            input_payload["media"] = media

        body = {
            "model": self.video_model or "happywan-prime",
            "input": input_payload,
            "parameters": parameters,
        }
        task_id = await self._post_video_task(client, body)
        return MediaSubmission(
            task=ProviderTask(task_id=task_id, kind="video", model=self.video_model)
        )

    async def _post_video_task(self, client: httpx.AsyncClient, body: dict[str, Any]) -> str:
        request_headers = self._auth_headers()
        request_headers["X-DashScope-Async"] = "enable"
        try:
            response = await client.post(
                f"{QWEN_VIDEO_BASE_URL}/services/aigc/video-generation/video-synthesis",
                headers=request_headers,
                json=body,
            )
        except httpx.TimeoutException as exc:
            raise MediaGenerationError(
                "The Qwen video request timed out.",
                code="provider_timeout",
                retryable=True,
                safe_to_resubmit=False,
                remediation="retry_later",
            ) from exc
        except httpx.RequestError as exc:
            raise MediaGenerationError(
                "The Qwen video endpoint could not be reached.",
                code="provider_unavailable",
                retryable=True,
                safe_to_resubmit=False,
                remediation="retry_later",
            ) from exc
        if response.is_error:
            raise provider_payload_error(
                _safe_json(response),
                fallback=f"Qwen video submission failed with HTTP {response.status_code}.",
                http_status=response.status_code,
            )
        payload = _safe_json_payload(response)
        task_id = (
            payload.get("output", {}).get("task_id")
            if isinstance(payload.get("output"), dict)
            else None
        ) or payload.get("task_id")
        if not isinstance(task_id, str) or not task_id:
            raise MediaGenerationError("Qwen video submission returned no task id")
        return task_id

    async def _poll_task(
        self,
        client: httpx.AsyncClient,
        task: ProviderTask,
    ) -> MediaJobUpdate:
        request_headers = self._auth_headers()
        try:
            response = await client.get(
                f"{QWEN_VIDEO_BASE_URL}/tasks/{task.task_id}",
                headers=request_headers,
            )
        except httpx.RequestError as exc:
            raise MediaGenerationError(
                "Polling the Qwen video task failed.",
                code="provider_unavailable",
                retryable=True,
                safe_to_resubmit=True,
                provider_task_id=task.task_id,
            ) from exc
        if response.is_error:
            raise provider_payload_error(
                _safe_json(response),
                fallback=f"Qwen video task polling failed with HTTP {response.status_code}.",
                provider_task_id=task.task_id,
                http_status=response.status_code,
            )
        payload = _safe_json_payload(response)
        output = payload.get("output")
        if not isinstance(output, dict):
            raise MediaGenerationError("Qwen video task response did not contain output")
        status = str(output.get("task_status", "")).upper()
        if status in ("PENDING", "RUNNING"):
            return MediaJobUpdate(status="running" if status == "RUNNING" else "pending")
        if status == "SUCCEEDED":
            video_url = output.get("video_url")
            if not isinstance(video_url, str) or not video_url:
                raise MediaGenerationError("Qwen video task succeeded but returned no video URL")
            return MediaJobUpdate(
                status="succeeded",
                artifacts=(RemoteArtifact(url=video_url, media_type="video/mp4", extension="mp4"),),
            )
        if status in ("FAILED", "CANCELED", "CANCELLED", "UNKNOWN"):
            message = str(output.get("message") or "Qwen video task failed")
            raise provider_payload_error(
                {"code": output.get("code"), "message": message},
                fallback=message,
                provider_task_id=task.task_id,
            )
        return MediaJobUpdate(status="pending")



def _safe_json(response: httpx.Response) -> dict[str, Any]:
    try:
        payload = response.json()
    except ValueError:
        return {}
    return payload if isinstance(payload, dict) else {}


def _safe_json_payload(response: httpx.Response) -> dict[str, Any]:
    try:
        payload = response.json()
    except ValueError:
        return {}
    return payload if isinstance(payload, dict) else {}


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
