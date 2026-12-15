"""Shared experts are configurable from the Automation / Personalization pages.

A user who can access a published (shared) expert — with the module permission
required by each page — may configure that expert's tools, plugins, subagents
and channels. Non-shared cross-user access stays forbidden.
"""

from __future__ import annotations

from typing import Any

import pytest

from tests.support.auth import create_user


@pytest.fixture
async def env(env_with_provider):
    yield env_with_provider


async def _shared_agent(env: Any) -> tuple[Any, Any, dict[str, str], dict[str, str], str]:
    client, server, admin_auth = env
    owner_auth = await create_user(client, admin_auth, username="cfg_owner")
    peer_auth = await create_user(client, admin_auth, username="cfg_peer")
    created = await client.post(
        "/api/agents",
        headers=owner_auth,
        json={
            "name": "configurable-shared",
            "config": {"providers": ["openai"], "default_model": "openai:gpt-4o"},
        },
    )
    assert created.status_code == 201, created.text
    agent_id = created.json()["agent_id"]
    published = await client.post(
        f"/api/agents/{agent_id}/publish-expert",
        headers=owner_auth,
        json={"name": "configurable-shared"},
    )
    assert published.status_code == 201, published.text
    return client, server, owner_auth, peer_auth, agent_id


async def test_shared_viewer_can_configure_tools(env: Any) -> None:
    client, server, _owner_auth, peer_auth, agent_id = await _shared_agent(env)

    listed = await client.get(f"/api/agents/{agent_id}/tool-settings", headers=peer_auth)
    assert listed.status_code == 200, listed.text
    assert any(t["name"] == "web_fetch" for t in listed.json()["tools"])

    put = await client.put(
        f"/api/agents/{agent_id}/tool-settings",
        headers=peer_auth,
        json={"disabled_builtin": ["web_fetch"]},
    )
    assert put.status_code == 200, put.text
    cfg = server.app_runtime.agent_registry.get_config(agent_id)
    assert "web_fetch" in (cfg.get("tools_disabled") or [])

    patched = await client.patch(
        f"/api/agents/{agent_id}/tool-settings/execute",
        headers=peer_auth,
        json={"enabled": False, "source": "builtin"},
    )
    assert patched.status_code == 200, patched.text
    cfg = server.app_runtime.agent_registry.get_config(agent_id)
    assert "execute" in (cfg.get("tools_disabled") or [])


async def test_shared_viewer_can_configure_plugins(env: Any) -> None:
    client, _server, _owner_auth, peer_auth, agent_id = await _shared_agent(env)

    listed = await client.get(f"/api/plugins/agents/{agent_id}", headers=peer_auth)
    assert listed.status_code == 200, listed.text

    patched = await client.patch(
        f"/api/plugins/agents/{agent_id}",
        headers=peer_auth,
        json={"plugins": {}},
    )
    assert patched.status_code == 200, patched.text

    tools = await client.get(f"/api/plugins/agents/{agent_id}/tools", headers=peer_auth)
    assert tools.status_code == 200, tools.text

    tool_patch = await client.patch(
        f"/api/plugins/agents/{agent_id}/tools",
        headers=peer_auth,
        json={"plugins": {}},
    )
    assert tool_patch.status_code == 200, tool_patch.text


async def test_shared_viewer_can_manage_subagents(env: Any) -> None:
    client, _server, _owner_auth, peer_auth, agent_id = await _shared_agent(env)

    listed = await client.get(f"/api/agents/{agent_id}/subagents", headers=peer_auth)
    assert listed.status_code == 200, listed.text

    content = (
        "---\nname: Peer Helper\ndescription: Helps shared viewers\n---\n\n"
        "# Peer Helper\n\nBe useful.\n"
    )
    saved = await client.post(
        f"/api/agents/{agent_id}/subagents",
        headers=peer_auth,
        json={"slug": "peer-helper", "content": content},
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["path"] == "agents/peer-helper.md"

    listed = await client.get(f"/api/agents/{agent_id}/subagents", headers=peer_auth)
    assert listed.status_code == 200, listed.text
    assert "peer-helper" in {row["slug"] for row in listed.json()}

    removed = await client.delete(
        f"/api/agents/{agent_id}/subagents/peer-helper",
        headers=peer_auth,
    )
    assert removed.status_code == 204, removed.text

    listed = await client.get(f"/api/agents/{agent_id}/subagents", headers=peer_auth)
    assert listed.status_code == 200, listed.text
    assert "peer-helper" not in {row["slug"] for row in listed.json()}


async def test_shared_viewer_can_configure_channels(env: Any) -> None:
    client, _server, _owner_auth, peer_auth, agent_id = await _shared_agent(env)

    listed = await client.get(f"/api/agents/{agent_id}/channels", headers=peer_auth)
    assert listed.status_code == 200, listed.text

    created = await client.post(
        f"/api/agents/{agent_id}/channels",
        headers=peer_auth,
        json={"kind": "feishu", "name": "shared-viewer-channel", "config": {}},
    )
    assert created.status_code == 201, created.text
    channel_id = created.json()["id"]

    detail = await client.get(
        f"/api/agents/{agent_id}/channels/{channel_id}",
        headers=peer_auth,
    )
    assert detail.status_code == 200, detail.text

    patched = await client.patch(
        f"/api/agents/{agent_id}/channels/{channel_id}",
        headers=peer_auth,
        json={"name": "shared-viewer-channel-2"},
    )
    assert patched.status_code == 200, patched.text

    removed = await client.delete(
        f"/api/agents/{agent_id}/channels/{channel_id}",
        headers=peer_auth,
    )
    assert removed.status_code == 204, removed.text


async def test_private_expert_config_endpoints_stay_forbidden(env: Any) -> None:
    client, _server, admin_auth = env
    owner_auth = await create_user(client, admin_auth, username="private_cfg_owner")
    peer_auth = await create_user(client, admin_auth, username="private_cfg_peer")
    created = await client.post("/api/agents", headers=owner_auth, json={"name": "private-cfg"})
    assert created.status_code == 201, created.text
    agent_id = created.json()["agent_id"]

    checks = [
        ("GET", f"/api/agents/{agent_id}/tool-settings", None),
        ("GET", f"/api/agents/{agent_id}/subagents", None),
        ("GET", f"/api/agents/{agent_id}/channels", None),
        ("GET", f"/api/plugins/agents/{agent_id}", None),
    ]
    for method, url, body in checks:
        res = await client.request(method, url, headers=peer_auth, json=body)
        assert res.status_code == 403, (url, res.text)
