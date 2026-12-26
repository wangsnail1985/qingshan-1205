"""tests/integration/test_memory_account_api.py — the account-scoped memory API.

Memory belongs to the signed-in account, so the dashboard talks to
``/api/memory/*`` without naming an expert. These tests cover that surface:
the store resolves to the caller's own account, the settings live next to the
account's store, and an instance that keeps expert-level memory refuses the
account endpoints instead of quietly answering with an expert's data.
"""

from __future__ import annotations

import json
from typing import Any

import pytest

pytest.importorskip("octop_memory.adapters.bridge.handlers")

from octop.infra.agents.memory.account_config import (  # noqa: PLC0415
    account_memory_config_path,
)


async def _account_id(client: Any, auth: dict[str, str]) -> int:
    r = await client.get("/api/auth/me", headers=auth)
    assert r.status_code == 200, r.text
    return int(r.json()["id"])


@pytest.mark.asyncio
async def test_account_stats_counts(env: tuple[Any, Any, dict[str, str]]) -> None:
    client, _srv, auth = env

    r = await client.get("/api/memory/stats/counts", headers=auth)
    assert r.status_code == 200, r.text
    body = r.json()
    assert "atoms" in body
    assert "candidates_pending" in body


@pytest.mark.asyncio
async def test_account_listings_answer_without_an_expert(
    env: tuple[Any, Any, dict[str, str]],
) -> None:
    client, _srv, auth = env

    for path in ("/api/memory/atoms/list", "/api/memory/entities/list"):
        r = await client.post(path, headers=auth, json={})
        assert r.status_code == 200, f"{path}: {r.text}"
        assert "items" in r.json()


@pytest.mark.asyncio
async def test_account_atlas_index_projects_the_listing(
    env: tuple[Any, Any, dict[str, str]],
) -> None:
    client, _srv, auth = env

    r = await client.post(
        "/api/memory/atlas/atoms/index", headers=auth, json={"offset": 0, "limit": 10}
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert set(body) >= {"items", "total", "has_more"}
    assert isinstance(body["items"], list)


@pytest.mark.asyncio
async def test_account_extract_config_round_trip(
    env: tuple[Any, Any, dict[str, str]],
) -> None:
    client, srv, auth = env
    uid = await _account_id(client, auth)

    r = await client.get("/api/memory/extract-config", headers=auth)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["extract_trigger_mode"] in ("idle", "interval")
    assert "supported_call_options" in body

    r = await client.put(
        "/api/memory/extract-config",
        headers=auth,
        json={"memory_enabled": False, "extract_idle_seconds": 120},
    )
    assert r.status_code == 200, r.text
    saved = r.json()
    assert saved["memory_enabled"] is False
    assert saved["extract_idle_seconds"] == 120

    path = account_memory_config_path(uid, paths=srv.services.paths)
    stored = json.loads(path.read_text(encoding="utf-8"))
    assert stored["extract"]["memory_enabled"] is False

    r = await client.get("/api/memory/extract-config", headers=auth)
    assert r.json()["memory_enabled"] is False


@pytest.mark.asyncio
async def test_account_proactive_care_round_trip(
    env: tuple[Any, Any, dict[str, str]],
) -> None:
    client, _srv, auth = env

    r = await client.get("/api/memory/proactive-care", headers=auth)
    assert r.status_code == 200, r.text
    assert r.json()["enabled"] is True

    r = await client.put(
        "/api/memory/proactive-care",
        headers=auth,
        json={
            "enabled": False,
            "active_hours_start": "08:00",
            "active_hours_end": "20:00",
            "min_interval_hours": 6,
            "max_interval_hours": 18,
        },
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["enabled"] is False
    assert body["active_hours_start"] == "08:00"

    r = await client.get("/api/memory/proactive-care", headers=auth)
    assert r.json()["enabled"] is False


@pytest.mark.asyncio
async def test_account_threads_list(
    env: tuple[Any, Any, dict[str, str]],
) -> None:
    client, _srv, auth = env

    r = await client.get("/api/memory/threads", headers=auth)
    assert r.status_code == 200, r.text
    assert isinstance(r.json(), list)


@pytest.mark.asyncio
async def test_account_dossier_reads_the_account_directory(
    env: tuple[Any, Any, dict[str, str]],
) -> None:
    client, srv, auth = env
    uid = await _account_id(client, auth)

    r = await client.get("/api/memory/strong", headers=auth)
    assert r.status_code == 200, r.text
    assert r.json()["exists"] is False

    dossier = srv.services.paths.root / "users" / str(uid) / "MEMORY.md"
    dossier.parent.mkdir(parents=True, exist_ok=True)
    dossier.write_text("记得我喝美式。", encoding="utf-8")

    r = await client.get("/api/memory/strong", headers=auth)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["exists"] is True
    assert "美式" in body["content"]


@pytest.mark.asyncio
async def test_expert_scope_instance_refuses_the_account_api(
    env: tuple[Any, Any, dict[str, str]],
) -> None:
    client, srv, auth = env
    srv.services.settings_repo.set("memory_scope", "agent")
    try:
        r = await client.get("/api/memory/stats/counts", headers=auth)
        assert r.status_code == 409, r.text
        assert r.json()["error"]["code"] == "MEMORY_EXPERT_SCOPE"
    finally:
        srv.services.settings_repo.set("memory_scope", "user")
