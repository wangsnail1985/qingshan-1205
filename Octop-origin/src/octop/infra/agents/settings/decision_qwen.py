"""Qwen decision scorer backed by the OpenAI-compatible chat endpoint.

The harness decision client speaks the OpenRouter/Jev ``questions`` +
``noul`` protocol, which the Qwen MaaS gateway does not expose. This module
provides an app-side scorer that asks the gateway to judge each statement and
returns the same ``id -> P(yes)`` mapping.
"""

from __future__ import annotations

import json
import re
from typing import Any

import httpx
from octop_harness.decision.client import DecisionRequestError

QWEN_BASE_URL = "https://maas.qianwenaiapi.com/compatible-mode/v1"
QWEN_DEFAULT_MODEL = "qwen3-omni-flash"

#: The harness accepts a closed set of provider names.
_DECISION_PROVIDERS = ("laya", "jev", "microsoft", "custom", "qwen")

_YES = re.compile(r"\byes\b|是|真|true|1", re.IGNORECASE)
_NO = re.compile(r"\bno\b|否|假|false|0", re.IGNORECASE)
_SCORE = re.compile(r"(-?\d+(?:\.\d+)?)")


def _probability(answer: str) -> float:
    """Map a free-form model answer onto P(yes) in ``[0, 1]``."""
    text = answer.strip()
    if not text:
        return 0.0
    number = _SCORE.search(text)
    if number:
        value = float(number.group(1))
        if 0.0 <= value <= 1.0:
            return value
        if 0.0 < value <= 100.0:
            return value / 100.0
    if _YES.search(text) and not _NO.search(text):
        return 1.0
    if _NO.search(text) and not _YES.search(text):
        return 0.0
    return 0.5


def build_qwen_decision_prompt(
    *,
    state: str,
    statements: list[tuple[str, str]],
) -> str:
    """Ask the model for one YES/NO verdict per statement, keyed by id."""
    lines = [f"- {index}. {item_id}: {text}" for index, (item_id, text) in enumerate(statements, 1)]
    return (
        "你是一个严格的判定器。对下列每一条陈述，独立判断它在当前状态下"
        "是否适用（YES 表示适用，NO 表示不适用）。\n"
        f"当前状态：{state}\n"
        "陈述：\n"
        + "\n".join(lines)
        + "\n\n仅输出 JSON 对象，键为陈述的序号（1、2、3…），值为该陈述的 YES 或 NO，"
        "不要输出其它内容。"
    )


def parse_qwen_decision_answer(payload: object, ids: list[str]) -> dict[str, float]:
    """Read ``id -> P(yes)`` out of a chat-completions response.

    Models answer with the statement id, its 1-based index, or both, so the
    parser accepts any of those and falls back to positional order.
    """
    if not isinstance(payload, dict):
        return {}
    choices = payload.get("choices") or []
    if not isinstance(choices, list) or not choices:
        return {}
    message = choices[0].get("message") if isinstance(choices[0], dict) else None
    content = str((message or {}).get("content") or "").strip()
    if not content:
        return {}

    answers: dict[str, str] = {}
    stripped = content.strip()
    if stripped.startswith("{"):
        try:
            parsed = json.loads(stripped)
        except json.JSONDecodeError:
            parsed = None
        if isinstance(parsed, dict):
            for key, value in parsed.items():
                answers[str(key)] = str(value)

    if not answers:
        # Fall back to one "<id>: YES" pair per line.
        for line in stripped.splitlines():
            if ":" not in line:
                continue
            key, _, value = line.partition(":")
            key = key.strip().lstrip("-* ").strip()
            if key:
                answers[key] = value.strip()

    out: dict[str, float] = {}
    for position, item_id in enumerate(ids, 1):
        answer = answers.get(item_id)
        if answer is None:
            # The model may answer with the 1-based index instead of the id.
            answer = answers.get(str(position))
        if answer is None and len(answers) == len(ids):
            # One verdict per statement, listed in the prompt order.
            answer = list(answers.values())[position - 1]
        if answer is not None:
            out[item_id] = _probability(answer)
    return out


class QwenDecisionClient:
    """Score yes/no statements through the gateway's chat completions API."""

    def __init__(
        self,
        *,
        endpoint: str,
        api_key: str = "",
        model: str = "",
        provider: str = "",
        timeout_seconds: float = 30.0,
    ) -> None:
        self._endpoint = endpoint.strip().rstrip("/")
        self._api_key = api_key
        self._model = model.strip() or QWEN_DEFAULT_MODEL
        self._provider = provider.strip()
        self._timeout = timeout_seconds

    def _url(self) -> str:
        base = self._endpoint or QWEN_BASE_URL
        if base.endswith("/chat/completions"):
            return base
        return f"{base}/chat/completions"

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        return headers

    def _body(self, state: str, statements: list[tuple[str, str]]) -> dict[str, Any]:
        return {
            "model": self._model,
            "messages": [
                {
                    "role": "user",
                    "content": build_qwen_decision_prompt(state=state, statements=statements),
                }
            ],
            "temperature": 0,
        }

    def score(
        self,
        *,
        state: str,
        statements: list[tuple[str, str]],
        strict: bool = False,
    ) -> dict[str, float]:
        if not statements:
            return {}
        try:
            response = httpx.post(
                self._url(),
                json=self._body(state, statements),
                headers=self._headers(),
                timeout=self._timeout,
            )
            response.raise_for_status()
            payload = response.json()
        except Exception as exc:
            detail = str(exc).strip() or exc.__class__.__name__
            raise DecisionRequestError(self._url(), detail[:240]) from exc
        return parse_qwen_decision_answer(payload, [item_id for item_id, _ in statements])

    async def score_async(
        self,
        *,
        state: str,
        statements: list[tuple[str, str]],
        strict: bool = False,
    ) -> dict[str, float]:
        if not statements:
            return {}
        try:
            async with httpx.AsyncClient(timeout=self._timeout) as client:
                response = await client.post(
                    self._url(),
                    json=self._body(state, statements),
                    headers=self._headers(),
                )
            response.raise_for_status()
            payload = response.json()
        except Exception as exc:
            detail = str(exc).strip() or exc.__class__.__name__
            raise DecisionRequestError(self._url(), detail[:240]) from exc
        return parse_qwen_decision_answer(payload, [item_id for item_id, _ in statements])


def register_qwen_decision_provider() -> None:
    """Teach the pinned harness about the app-side Qwen decision provider.

    ``octop-harness`` keeps a closed provider list, so the app widens it and
    swaps in a scorer that speaks the gateway's chat protocol.
    """
    from octop_harness.decision import config as decision_config  # noqa: PLC0415
    from octop_harness.middleware import decision as decision_middleware  # noqa: PLC0415

    decision_config._PROVIDERS = frozenset(set(decision_config._PROVIDERS) | {"qwen"})
    original = decision_middleware.HttpDecisionClient

    def _factory(**kwargs: Any) -> Any:
        if str(kwargs.get("provider") or "").strip().lower() == "qwen":
            return QwenDecisionClient(**kwargs)
        return original(**kwargs)

    decision_middleware.HttpDecisionClient = _factory


__all__ = [
    "QWEN_BASE_URL",
    "QWEN_DEFAULT_MODEL",
    "QwenDecisionClient",
    "build_qwen_decision_prompt",
    "parse_qwen_decision_answer",
    "register_qwen_decision_provider",
]
