"""Unit tests for the app-side Qwen decision scorer."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from octop.infra.agents.settings.decision_qwen import (
    QWEN_BASE_URL,
    QwenDecisionClient,
    build_qwen_decision_prompt,
    parse_qwen_decision_answer,
    register_qwen_decision_provider,
)


def _chat_response(content: str) -> dict[str, Any]:
    return {"choices": [{"message": {"content": content}}]}


def test_prompt_lists_every_statement() -> None:
    prompt = build_qwen_decision_prompt(
        state="连接测试",
        statements=[("a", "第一条"), ("b", "第二条")],
    )

    assert "- 1. a: 第一条" in prompt
    assert "- 2. b: 第二条" in prompt
    assert "连接测试" in prompt


def test_parse_reads_a_json_answer() -> None:
    probabilities = parse_qwen_decision_answer(
        _chat_response('{"a": "YES", "b": "NO"}'),
        ["a", "b"],
    )

    assert probabilities == {"a": 1.0, "b": 0.0}


def test_parse_reads_a_line_answer() -> None:
    probabilities = parse_qwen_decision_answer(
        _chat_response("a: YES\nb: NO"),
        ["a", "b"],
    )

    assert probabilities == {"a": 1.0, "b": 0.0}


def test_parse_reads_a_numeric_answer() -> None:
    probabilities = parse_qwen_decision_answer(
        _chat_response('{"a": 0.75, "b": 0.25}'),
        ["a", "b"],
    )

    assert probabilities == {"a": 0.75, "b": 0.25}


def test_parse_matches_ids_directly() -> None:
    probabilities = parse_qwen_decision_answer(
        _chat_response('{"a": "YES", "b": "NO"}'),
        ["a", "b"],
    )

    assert probabilities == {"a": 1.0, "b": 0.0}


def test_parse_accepts_one_based_indexes() -> None:
    # The gateway answers with the statement index rather than its id.
    probabilities = parse_qwen_decision_answer(
        _chat_response('{"1": "YES", "2": "NO"}'),
        ["a", "b"],
    )

    assert probabilities == {"a": 1.0, "b": 0.0}


def test_parse_falls_back_to_prompt_order() -> None:
    probabilities = parse_qwen_decision_answer(
        _chat_response('{"x": "NO", "y": "YES"}'),
        ["a", "b"],
    )

    assert probabilities == {"a": 0.0, "b": 1.0}


def test_parse_handles_a_missing_body() -> None:
    assert parse_qwen_decision_answer({}, ["a"]) == {}
    assert parse_qwen_decision_answer(_chat_response(""), ["a"]) == {}


@pytest.mark.asyncio
async def test_client_posts_to_chat_completions(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["auth"] = request.headers.get("Authorization")
        seen["body"] = json.loads(request.content.decode("utf-8"))
        return httpx.Response(200, json=_chat_response('{"ping": "YES"}'))

    original = httpx.AsyncClient

    def factory(**kwargs: Any) -> httpx.AsyncClient:
        kwargs["transport"] = httpx.MockTransport(handler)
        return original(**kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", factory)

    client = QwenDecisionClient(
        endpoint=QWEN_BASE_URL,
        api_key="qwen-secret-test",
        model="qwen3-omni-flash",
        provider="qwen",
    )
    probabilities = await client.score_async(
        state="连接测试",
        statements=[("ping", "这是一次连接测试。")],
    )

    assert probabilities == {"ping": 1.0}
    assert seen["url"] == f"{QWEN_BASE_URL}/chat/completions"
    assert seen["auth"] == "Bearer qwen-secret-test"
    assert seen["body"]["model"] == "qwen3-omni-flash"
    assert seen["body"]["temperature"] == 0


@pytest.mark.asyncio
async def test_client_raises_a_decision_error_on_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, text="not found")

    original = httpx.AsyncClient

    def factory(**kwargs: Any) -> httpx.AsyncClient:
        kwargs["transport"] = httpx.MockTransport(handler)
        return original(**kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", factory)

    from octop_harness.decision.client import DecisionRequestError

    client = QwenDecisionClient(endpoint=QWEN_BASE_URL, api_key="k", provider="qwen")
    with pytest.raises(DecisionRequestError):
        await client.score_async(state="s", statements=[("ping", "x")])


def test_registration_widens_the_harness_provider_list() -> None:
    from octop_harness.decision.config import DecisionConfig

    register_qwen_decision_provider()

    config = DecisionConfig(enabled=True, provider="qwen", endpoint=QWEN_BASE_URL)
    assert config.provider == "qwen"
