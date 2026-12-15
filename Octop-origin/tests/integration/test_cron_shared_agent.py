"""Cron jobs on a shared expert: owner/admin see all; shared viewers manage their own."""

from __future__ import annotations

from tests.support.auth import create_agent, create_user, seed_openai_provider


async def test_shared_expert_cron_is_scoped_by_creator(env) -> None:
    client, _srv, admin_auth = env
    await seed_openai_provider(client, admin_auth)
    owner_auth = await create_user(client, admin_auth, username="cron_owner")
    peer_auth = await create_user(client, admin_auth, username="cron_peer")
    agent_id = await create_agent(client, owner_auth, name="shared-cron-bot")

    # §12.41: sharing is publish-driven (the legacy PATCH is_shared audience
    # field is ignored).
    response = await client.post(
        f"/api/agents/{agent_id}/publish-expert",
        headers=owner_auth,
        json={"name": "shared-cron-bot"},
    )
    assert response.status_code == 201, response.text

    response = await client.post(
        f"/api/agents/{agent_id}/cron",
        headers=owner_auth,
        json={
            "name": "Owner morning brief",
            "trigger": "cron:0 9 * * *",
            "prompt": "Summarize today's calendar",
            "enabled": False,
            "task_type": "agent",
        },
    )
    assert response.status_code == 201, response.text
    owner_job = response.json()

    # A shared viewer does not see the owner's jobs (nor can they open them).
    response = await client.get(f"/api/agents/{agent_id}/cron", headers=peer_auth)
    assert response.status_code == 200, response.text
    assert response.json() == []

    response = await client.get(
        f"/api/agents/{agent_id}/cron/{owner_job['id']}",
        headers=peer_auth,
    )
    assert response.status_code == 403

    # But a shared viewer can create and manage their own jobs on the expert.
    response = await client.post(
        f"/api/agents/{agent_id}/cron",
        headers=peer_auth,
        json={
            "name": "Peer morning brief",
            "trigger": "cron:0 10 * * *",
            "prompt": "Peer's own brief",
            "enabled": False,
            "task_type": "agent",
        },
    )
    assert response.status_code == 201, response.text
    peer_job = response.json()

    response = await client.get(f"/api/agents/{agent_id}/cron", headers=peer_auth)
    assert response.status_code == 200, response.text
    assert [row["id"] for row in response.json()] == [peer_job["id"]]

    response = await client.patch(
        f"/api/agents/{agent_id}/cron/{peer_job['id']}",
        headers=peer_auth,
        json={"name": "Peer morning brief v2"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["name"] == "Peer morning brief v2"

    response = await client.delete(
        f"/api/agents/{agent_id}/cron/{owner_job['id']}",
        headers=peer_auth,
    )
    assert response.status_code == 403

    # The expert owner sees every job on the expert.
    response = await client.get(f"/api/agents/{agent_id}/cron", headers=owner_auth)
    assert response.status_code == 200, response.text
    assert {row["id"] for row in response.json()} == {owner_job["id"], peer_job["id"]}

    # Admin bypass mirrors other agent-management endpoints.
    response = await client.get(f"/api/agents/{agent_id}/cron", headers=admin_auth)
    assert response.status_code == 200, response.text
    assert {row["id"] for row in response.json()} == {owner_job["id"], peer_job["id"]}

    response = await client.get(
        f"/api/agents/{agent_id}/cron/{owner_job['id']}",
        headers=admin_auth,
    )
    assert response.status_code == 200, response.text

    response = await client.post(
        f"/api/agents/{agent_id}/cron",
        headers=admin_auth,
        json={
            "name": "Admin morning brief",
            "trigger": "cron:0 11 * * *",
            "prompt": "Admin's own brief",
            "enabled": False,
            "task_type": "agent",
        },
    )
    assert response.status_code == 201, response.text

    # Peer still sees only their own job.
    response = await client.get(f"/api/agents/{agent_id}/cron", headers=peer_auth)
    assert response.status_code == 200, response.text
    assert [row["id"] for row in response.json()] == [peer_job["id"]]

    response = await client.delete(
        f"/api/agents/{agent_id}/cron/{peer_job['id']}",
        headers=peer_auth,
    )
    assert response.status_code == 204, response.text
