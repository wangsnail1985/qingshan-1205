"""Shared agent list and ownership behavior.

§12.41: expert sharing is publish-driven — publishing a template makes the
source expert visible to everyone; unpublishing revokes it back to
owner-only. The legacy audience fields on create/patch bodies are ignored.
"""

from __future__ import annotations

import pytest

from octop.infra.gateway.threads import ThreadRegistry
from tests.support.auth import create_user, resolve_user_id


@pytest.fixture
async def env(env_with_provider):
    yield env_with_provider


async def _shared_agent(env) -> tuple[object, dict[str, str], dict[str, str], str, str]:
    """Create an agent and publish it, i.e. share it with everyone."""
    client, _srv, admin_auth = env
    owner_auth = await create_user(client, admin_auth, username="share_owner")
    peer_auth = await create_user(client, admin_auth, username="share_peer")
    response = await client.post(
        "/api/agents/from-expert/default",
        headers=owner_auth,
        json={"name": "shared-bot"},
    )
    assert response.status_code == 201, response.text
    agent_id = response.json()["agent_id"]
    published = await client.post(
        f"/api/agents/{agent_id}/publish-expert",
        headers=owner_auth,
        json={"name": "shared-bot"},
    )
    assert published.status_code == 201, published.text
    return client, owner_auth, peer_auth, agent_id, published.json()["id"]


async def test_published_agent_appears_for_other_user(env) -> None:
    client, owner_auth, peer_auth, agent_id, _expert_id = await _shared_agent(env)

    response = await client.get("/api/agents", headers=owner_auth)
    assert response.status_code == 200
    owned = {row["agent_id"]: row for row in response.json()}
    assert owned[agent_id]["is_shared"] is True
    assert owned[agent_id]["is_owner"] is True

    response = await client.get("/api/agents", headers=peer_auth)
    assert response.status_code == 200
    agents = {row["agent_id"]: row for row in response.json()}
    assert agent_id in agents
    assert agents[agent_id]["is_shared"] is True
    assert agents[agent_id]["is_owner"] is False
    assert agents[agent_id]["owner_username"] == "share_owner"

    response = await client.get(f"/api/agents/{agent_id}", headers=peer_auth)
    assert response.status_code == 200
    assert response.json()["is_shared"] is True
    assert response.json()["is_owner"] is False


async def test_create_agent_ignores_share_request(env) -> None:
    """§12.41: audience fields on create bodies are ignored — an expert is
    owner-only until it is published."""
    client, _srv, admin_auth = env
    owner_auth = await create_user(client, admin_auth, username="shared_create_owner")
    peer_auth = await create_user(client, admin_auth, username="shared_create_peer")

    response = await client.post(
        "/api/agents",
        headers=owner_auth,
        json={"name": "created-shared-bot", "config": {}, "is_shared": True},
    )
    assert response.status_code == 201, response.text
    agent_id = response.json()["agent_id"]
    assert response.json()["is_shared"] is False

    response = await client.get("/api/agents", headers=peer_auth)
    assert response.status_code == 200
    assert agent_id not in {row["agent_id"] for row in response.json()}


async def test_peer_cannot_patch_shared_agent(env) -> None:
    client, owner_auth, peer_auth, agent_id, _expert_id = await _shared_agent(env)

    response = await client.patch(
        f"/api/agents/{agent_id}",
        headers=peer_auth,
        json={"name": "hijack"},
    )
    assert response.status_code == 403


async def test_peer_cannot_mutate_shared_agent_workspace_or_skills(env) -> None:
    client, _owner_auth, peer_auth, agent_id, _expert_id = await _shared_agent(env)

    response = await client.put(
        f"/api/agents/{agent_id}/workspace/file",
        headers=peer_auth,
        params={"path": "SOUL.md"},
        json={"content": "peer mutation"},
    )
    assert response.status_code == 403

    response = await client.put(
        f"/api/agents/{agent_id}/workspace/doc",
        headers=peer_auth,
        params={"path": "/report.docx"},
        json={"content": "# peer mutation\n"},
    )
    assert response.status_code == 403

    response = await client.post(
        f"/api/agents/{agent_id}/skills/example/disable",
        headers=peer_auth,
    )
    assert response.status_code == 403

    response = await client.get(
        f"/api/agents/{agent_id}/skills",
        headers=peer_auth,
    )
    assert response.status_code == 200, response.text

    response = await client.post(
        "/api/mbti/apply",
        headers={**peer_auth, "X-Octop-Agent-Id": agent_id},
        json={"code": "INTJ"},
    )
    assert response.status_code == 403

    response = await client.get(
        f"/api/agents/{agent_id}/terminal/context",
        headers=peer_auth,
    )
    assert response.status_code == 403

    response = await client.get(
        f"/api/agents/{agent_id}/chat/welcome",
        headers=peer_auth,
    )
    assert response.status_code == 200, response.text
    assert "welcome_message" in response.json()

    response = await client.get(f"/api/agents/{agent_id}/threads", headers=peer_auth)
    assert response.status_code == 200


async def test_peer_can_read_shared_agent_inbound_attachment(env) -> None:
    client, owner_auth, peer_auth, agent_id, _expert_id = await _shared_agent(env)

    response = await client.put(
        f"/api/agents/{agent_id}/workspace/file",
        headers=owner_auth,
        params={"path": "inbound/shared-attachment.txt"},
        json={"content": "shared attachment"},
    )
    assert response.status_code == 200, response.text

    response = await client.get(
        f"/api/agents/{agent_id}/workspace/file",
        headers=peer_auth,
        params={"path": "inbound/shared-attachment.txt"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["content"] == "shared attachment"

    response = await client.get(
        f"/api/agents/{agent_id}/workspace/download",
        headers=peer_auth,
        params={"path": "inbound/shared-attachment.txt"},
    )
    assert response.status_code == 200, response.text
    assert response.content == b"shared attachment"


async def test_unpublish_hides_agent_from_peer(env) -> None:
    """§12.41: unpublishing revokes the share — the source expert is
    owner-only again."""
    client, owner_auth, peer_auth, agent_id, expert_id = await _shared_agent(env)

    response = await client.get("/api/agents", headers=peer_auth)
    assert response.status_code == 200
    assert agent_id in {row["agent_id"] for row in response.json()}

    unpublished = await client.delete(
        f"/api/experts/published/{expert_id}",
        headers=owner_auth,
    )
    assert unpublished.status_code == 204, unpublished.text

    response = await client.get("/api/agents", headers=peer_auth)
    assert response.status_code == 200
    assert agent_id not in {row["agent_id"] for row in response.json()}

    response = await client.get(f"/api/agents/{agent_id}", headers=peer_auth)
    assert response.status_code == 403


async def test_shared_agent_threads_are_private(env) -> None:
    client, owner_auth, peer_auth, agent_id, _expert_id = await _shared_agent(env)

    response = await client.post(f"/api/agents/{agent_id}/threads", headers=owner_auth)
    assert response.status_code == 201, response.text
    owner_thread_id = response.json()["thread_id"]

    response = await client.post(f"/api/agents/{agent_id}/threads", headers=peer_auth)
    assert response.status_code == 201, response.text
    peer_thread_id = response.json()["thread_id"]

    response = await client.get(f"/api/agents/{agent_id}/threads", headers=peer_auth)
    assert response.status_code == 200, response.text
    assert {thread["thread_id"] for thread in response.json()} == {peer_thread_id}

    response = await client.get(
        f"/api/agents/{agent_id}/threads/{owner_thread_id}/history",
        headers=peer_auth,
    )
    assert response.status_code == 403


async def test_shared_viewer_marks_own_unread_read(env) -> None:
    client, srv, admin_auth = env
    owner_auth = await create_user(client, admin_auth, username="read_owner")
    peer_auth = await create_user(client, admin_auth, username="read_peer")
    response = await client.post(
        "/api/agents/from-expert/default",
        headers=owner_auth,
        json={"name": "read-bot"},
    )
    assert response.status_code == 201, response.text
    agent_id = response.json()["agent_id"]
    owner_id = await resolve_user_id(client, admin_auth, "read_owner")
    peer_id = await resolve_user_id(client, admin_auth, "read_peer")
    sessions = srv.services.session_repo
    for user_id, label in ((owner_id, "owner"), (peer_id, "peer")):
        session_key = ThreadRegistry.dashboard_key(agent_id=agent_id, user_id=user_id)
        sessions.upsert(
            session_key=session_key,
            agent_id=agent_id,
            user_id=user_id,
            channel_type="dashboard",
            chat_type="dm",
            thread_id=f"thr_{label}",
        )
        sessions.increment_unread(session_key, delta=2)

    denied = await client.post(f"/api/agents/{agent_id}/read", headers=peer_auth)
    assert denied.status_code == 403

    published = await client.post(
        f"/api/agents/{agent_id}/publish-expert",
        headers=owner_auth,
        json={"name": "read-bot"},
    )
    assert published.status_code == 201, published.text

    cleared = await client.post(f"/api/agents/{agent_id}/read", headers=peer_auth)
    assert cleared.status_code == 204, cleared.text

    response = await client.get("/api/agents", headers=peer_auth)
    assert response.status_code == 200
    peer_row = next(row for row in response.json() if row["agent_id"] == agent_id)
    assert peer_row["unread_count"] == 0

    response = await client.get("/api/agents", headers=owner_auth)
    assert response.status_code == 200
    owner_row = next(row for row in response.json() if row["agent_id"] == agent_id)
    assert owner_row["unread_count"] == 2


async def test_peer_cannot_rebind_session_to_owner_thread(env) -> None:
    client, owner_auth, peer_auth, agent_id, _expert_id = await _shared_agent(env)

    response = await client.post(f"/api/agents/{agent_id}/threads", headers=owner_auth)
    assert response.status_code == 201, response.text
    owner_thread_id = response.json()["thread_id"]

    response = await client.patch(
        f"/api/agents/{agent_id}/session",
        headers=peer_auth,
        json={"thread_id": owner_thread_id},
    )
    assert response.status_code == 403
