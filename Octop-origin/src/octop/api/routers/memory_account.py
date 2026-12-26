"""Account-scoped memory dashboard router.

Mounts at ``/api/memory/*`` and serves the **account's** memory — the store the
speaking user owns, not an expert's. Under ``memory_scope=user`` (the default)
the expert-scoped routes in :mod:`octop.api.routers.memory` already answer with
the caller's own store; these routes exist so the dashboard can talk about
memory without naming an expert at all:

* the URL carries no ``agent_id``, so no expert can be picked by accident;
* the settings that used to live in an expert's ``config_json["memory"]``
  (extraction timing, aux model) and in the per-expert proactive-care rows
  are stored per account instead (see
  :mod:`octop.infra.agents.memory.account_config`);
* the atlas projection used by the upstream memory canvas is served here too.

The expert-scoped routes stay in place for backwards compatibility; the
dashboard no longer calls them.
"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from octop.api.common.memory_client import call_memory_rpc_async
from octop.api.deps import current_user, get_server, require_permission
from octop.api.routers.agent_files import (
    ManualMemoryReview,
    StrongMemoryBody,
    StrongMemoryFile,
    UserProfileBody,
    UserProfileFile,
    get_manual_memory_review,
    get_strong_memory,
    get_user_profile,
    put_strong_memory,
    put_user_profile,
    review_manual_memory,
)
from octop.api.routers.memory import (
    _MAX_AUX_TOKENS,
    _MIN_IDLE_SECONDS,
    _MIN_INTERVAL_SECONDS,
    _CreateAtomBody,
    _DeprecateAtomBody,
    _ExtractConfigBody,
    _ListAtomsBody,
    _ListCandidatesBody,
    _ListEntitiesBody,
    _ListEpisodesBody,
    _ListJournalBody,
    _ListRawEventsBody,
    _RejectCandidateBody,
    _ReplaceAtomBody,
    _coerce_aux_extra_body,
    _coerce_aux_max_tokens,
    _coerce_aux_timeout,
    _coerce_seconds,
    _strip_none,
    _validated_aux_model,
)
from octop.api.routers.memory import (
    create_atom as _agent_create_atom,
)
from octop.api.routers.memory import (
    deprecate_atom as _agent_deprecate_atom,
)
from octop.api.routers.memory import (
    get_atom as _agent_get_atom,
)
from octop.api.routers.memory import (
    get_candidate as _agent_get_candidate,
)
from octop.api.routers.memory import (
    get_entity as _agent_get_entity,
)
from octop.api.routers.memory import (
    get_episode as _agent_get_episode,
)
from octop.api.routers.memory import (
    get_raw_event as _agent_get_raw_event,
)
from octop.api.routers.memory import (
    list_atoms as _agent_list_atoms,
)
from octop.api.routers.memory import (
    list_candidates as _agent_list_candidates,
)
from octop.api.routers.memory import (
    list_entities as _agent_list_entities,
)
from octop.api.routers.memory import (
    list_episodes as _agent_list_episodes,
)
from octop.api.routers.memory import (
    list_journal as _agent_list_journal,
)
from octop.api.routers.memory import (
    list_raw_events as _agent_list_raw_events,
)
from octop.api.routers.memory import (
    promote_candidate as _agent_promote_candidate,
)
from octop.api.routers.memory import (
    recent_journal as _agent_recent_journal,
)
from octop.api.routers.memory import (
    reject_candidate as _agent_reject_candidate,
)
from octop.api.routers.memory import (
    replace_atom as _agent_replace_atom,
)
from octop.api.routers.memory import (
    stats_atom_kinds as _agent_stats_atom_kinds,
)
from octop.api.routers.memory import (
    stats_counts as _agent_stats_counts,
)
from octop.api.routers.memory import (
    stats_growth as _agent_stats_growth,
)
from octop.infra.agents.manager import memory_extract_supported_options
from octop.infra.agents.memory.account_config import (
    load_account_extract_config,
    load_account_proactive_config,
    save_account_extract_config,
    save_account_proactive_config,
)
from octop.infra.agents.memory.scope import (
    MEMORY_SCOPE_USER,
    resolve_memory_scope,
)
from octop.infra.errors import ErrorCode, OctopError

router = APIRouter(dependencies=[Depends(require_permission("memory"))])

# The expert id is required by the shared RPC plumbing, but under account
# scope it selects nothing: the store comes from the speaking user. The
# sentinel keeps the call sites honest — no real expert is implied.
ACCOUNT_MEMORY_SCOPE_ID = "current-user"


def _require_account_scope(server: Any) -> None:
    """Refuse the account-level surface when the instance keeps expert memory."""
    settings_repo = getattr(getattr(server, "services", None), "settings_repo", None)
    if settings_repo is None:
        return
    if resolve_memory_scope(settings_repo.get) != MEMORY_SCOPE_USER:
        raise OctopError.localized(ErrorCode.MEMORY_EXPERT_SCOPE)


# ---------------------------------------------------------------------------
# Listings
# ---------------------------------------------------------------------------


@router.post("/memory/atoms/list")
async def account_list_atoms(
    body: _ListAtomsBody = Body(...),
    as_user: int | None = None,
    user: Any = Depends(current_user),
    server: Any = Depends(get_server),
) -> dict[str, Any]:
    """List the account's atomic memories."""
    _require_account_scope(server)
    return await _agent_list_atoms(
        agent_id=ACCOUNT_MEMORY_SCOPE_ID,
        body=body,
        as_user=as_user,
        user=user,
        server=server,
    )


@router.post("/memory/raw_events/list")
async def account_list_raw_events(
    body: _ListRawEventsBody = Body(...),
    as_user: int | None = None,
    user: Any = Depends(current_user),
    server: Any = Depends(get_server),
) -> dict[str, Any]:
    """List the raw conversation material behind the account's memories."""
    _require_account_scope(server)
    return await _agent_list_raw_events(
        agent_id=ACCOUNT_MEMORY_SCOPE_ID,
        body=body,
        as_user=as_user,
        user=user,
        server=server,
    )


@router.post("/memory/entities/list")
async def account_list_entities(
    body: _ListEntitiesBody = Body(...),
    as_user: int | None = None,
    user: Any = Depends(current_user),
    server: Any = Depends(get_server),
) -> dict[str, Any]:
    """List the topics the account's memories are filed under."""
    _require_account_scope(server)
    return await _agent_list_entities(
        agent_id=ACCOUNT_MEMORY_SCOPE_ID,
        body=body,
        as_user=as_user,
        user=user,
        server=server,
    )


@router.post("/memory/episodes/list")
async def account_list_episodes(
    body: _ListEpisodesBody = Body(...),
    as_user: int | None = None,
    user: Any = Depends(current_user),
    server: Any = Depends(get_server),
) -> dict[str, Any]:
    """List the account's episodes."""
    _require_account_scope(server)
    return await _agent_list_episodes(
        agent_id=ACCOUNT_MEMORY_SCOPE_ID,
        body=body,
        as_user=as_user,
        user=user,
        server=server,
    )


@router.post("/memory/journal/list")
async def account_list_journal(
    body: _ListJournalBody = Body(...),
    as_user: int | None = None,
    user: Any = Depends(current_user),
    server: Any = Depends(get_server),
) -> dict[str, Any]:
    """List the account's consolidation journal."""
    _require_account_scope(server)
    return await _agent_list_journal(
        agent_id=ACCOUNT_MEMORY_SCOPE_ID,
        body=body,
        as_user=as_user,
        user=user,
        server=server,
    )


@router.post("/memory/candidates/list")
async def account_list_candidates(
    body: _ListCandidatesBody = Body(...),
    as_user: int | None = None,
    user: Any = Depends(current_user),
    server: Any = Depends(get_server),
) -> dict[str, Any]:
    """List the account's pending memory drafts."""
    _require_account_scope(server)
    return await _agent_list_candidates(
        agent_id=ACCOUNT_MEMORY_SCOPE_ID,
        body=body,
        as_user=as_user,
        user=user,
        server=server,
    )


# ---------------------------------------------------------------------------
# Single records
# ---------------------------------------------------------------------------


@router.get("/memory/raw_events/{event_id}")
async def account_get_raw_event(
    event_id: str,
    as_user: int | None = None,
    user: Any = Depends(current_user),
    server: Any = Depends(get_server),
) -> dict[str, Any]:
    """Read one raw conversation event."""
    _require_account_scope(server)
    return await _agent_get_raw_event(
        agent_id=ACCOUNT_MEMORY_SCOPE_ID,
        event_id=event_id,
        as_user=as_user,
        user=user,
        server=server,
    )


@router.get("/memory/candidates/{candidate_id}")
async def account_get_candidate(
    candidate_id: str,
    as_user: int | None = None,
    user: Any = Depends(current_user),
    server: Any = Depends(get_server),
) -> dict[str, Any]:
    """Read one pending memory draft."""
    _require_account_scope(server)
    return await _agent_get_candidate(
        agent_id=ACCOUNT_MEMORY_SCOPE_ID,
        candidate_id=candidate_id,
        as_user=as_user,
        user=user,
        server=server,
    )


@router.get("/memory/atoms/{atom_id}")
async def account_get_atom(
    atom_id: str,
    as_user: int | None = None,
    user: Any = Depends(current_user),
    server: Any = Depends(get_server),
) -> dict[str, Any]:
    """Read one atomic memory."""
    _require_account_scope(server)
    return await _agent_get_atom(
        agent_id=ACCOUNT_MEMORY_SCOPE_ID,
        atom_id=atom_id,
        as_user=as_user,
        user=user,
        server=server,
    )


@router.get("/memory/entities/{entity_id}")
async def account_get_entity(
    entity_id: str,
    as_user: int | None = None,
    user: Any = Depends(current_user),
    server: Any = Depends(get_server),
) -> dict[str, Any]:
    """Read one topic."""
    _require_account_scope(server)
    return await _agent_get_entity(
        agent_id=ACCOUNT_MEMORY_SCOPE_ID,
        entity_id=entity_id,
        as_user=as_user,
        user=user,
        server=server,
    )


@router.get("/memory/episodes/{episode_id}")
async def account_get_episode(
    episode_id: str,
    as_user: int | None = None,
    user: Any = Depends(current_user),
    server: Any = Depends(get_server),
) -> dict[str, Any]:
    """Read one episode."""
    _require_account_scope(server)
    return await _agent_get_episode(
        agent_id=ACCOUNT_MEMORY_SCOPE_ID,
        episode_id=episode_id,
        as_user=as_user,
        user=user,
        server=server,
    )


# ---------------------------------------------------------------------------
# Stats and journal
# ---------------------------------------------------------------------------


@router.get("/memory/stats/counts")
async def account_stats_counts(
    as_user: int | None = None,
    user: Any = Depends(current_user),
    server: Any = Depends(get_server),
) -> dict[str, Any]:
    """Count the account's memories."""
    _require_account_scope(server)
    return await _agent_stats_counts(
        agent_id=ACCOUNT_MEMORY_SCOPE_ID,
        as_user=as_user,
        user=user,
        server=server,
    )


@router.get("/memory/stats/growth")
async def account_stats_growth(
    days: int = Query(default=7, ge=1, le=90),
    as_user: int | None = None,
    user: Any = Depends(current_user),
    server: Any = Depends(get_server),
) -> dict[str, Any]:
    """Growth curve of the account's memories."""
    _require_account_scope(server)
    return await _agent_stats_growth(
        agent_id=ACCOUNT_MEMORY_SCOPE_ID,
        days=days,
        as_user=as_user,
        user=user,
        server=server,
    )


@router.get("/memory/stats/atom_kinds")
async def account_stats_atom_kinds(
    as_user: int | None = None,
    user: Any = Depends(current_user),
    server: Any = Depends(get_server),
) -> dict[str, Any]:
    """Distribution of the account's memories by kind."""
    _require_account_scope(server)
    return await _agent_stats_atom_kinds(
        agent_id=ACCOUNT_MEMORY_SCOPE_ID,
        as_user=as_user,
        user=user,
        server=server,
    )


@router.get("/memory/journal/recent")
async def account_recent_journal(
    limit: int = Query(default=20, ge=1, le=200),
    as_user: int | None = None,
    user: Any = Depends(current_user),
    server: Any = Depends(get_server),
) -> dict[str, Any]:
    """Most recent consolidation runs."""
    _require_account_scope(server)
    return await _agent_recent_journal(
        agent_id=ACCOUNT_MEMORY_SCOPE_ID,
        limit=limit,
        as_user=as_user,
        user=user,
        server=server,
    )


# ---------------------------------------------------------------------------
# Writes
# ---------------------------------------------------------------------------


@router.post("/memory/candidates/{candidate_id}:promote")
async def account_promote_candidate(
    candidate_id: str,
    as_user: int | None = None,
    user: Any = Depends(current_user),
    server: Any = Depends(get_server),
) -> dict[str, Any]:
    """Accept a draft as a memory of the account."""
    _require_account_scope(server)
    return await _agent_promote_candidate(
        agent_id=ACCOUNT_MEMORY_SCOPE_ID,
        candidate_id=candidate_id,
        as_user=as_user,
        user=user,
        server=server,
    )


@router.post("/memory/candidates/{candidate_id}:reject")
async def account_reject_candidate(
    candidate_id: str,
    body: _RejectCandidateBody = Body(...),
    as_user: int | None = None,
    user: Any = Depends(current_user),
    server: Any = Depends(get_server),
) -> dict[str, Any]:
    """Reject a draft of the account."""
    _require_account_scope(server)
    return await _agent_reject_candidate(
        agent_id=ACCOUNT_MEMORY_SCOPE_ID,
        candidate_id=candidate_id,
        body=body,
        as_user=as_user,
        user=user,
        server=server,
    )


@router.post("/memory/atoms/{atom_id}:deprecate")
async def account_deprecate_atom(
    atom_id: str,
    body: _DeprecateAtomBody = Body(...),
    as_user: int | None = None,
    user: Any = Depends(current_user),
    server: Any = Depends(get_server),
) -> dict[str, Any]:
    """Retire one of the account's memories."""
    _require_account_scope(server)
    return await _agent_deprecate_atom(
        agent_id=ACCOUNT_MEMORY_SCOPE_ID,
        atom_id=atom_id,
        body=body,
        as_user=as_user,
        user=user,
        server=server,
    )


@router.post("/memory/atoms")
async def account_create_atom(
    body: _CreateAtomBody = Body(...),
    as_user: int | None = None,
    user: Any = Depends(current_user),
    server: Any = Depends(get_server),
) -> dict[str, Any]:
    """Write a memory for the account."""
    _require_account_scope(server)
    return await _agent_create_atom(
        agent_id=ACCOUNT_MEMORY_SCOPE_ID,
        body=body,
        as_user=as_user,
        user=user,
        server=server,
    )


@router.post("/memory/atoms/{atom_id}:replace")
async def account_replace_atom(
    atom_id: str,
    body: _ReplaceAtomBody = Body(...),
    as_user: int | None = None,
    user: Any = Depends(current_user),
    server: Any = Depends(get_server),
) -> dict[str, Any]:
    """Correct one of the account's memories."""
    _require_account_scope(server)
    return await _agent_replace_atom(
        agent_id=ACCOUNT_MEMORY_SCOPE_ID,
        atom_id=atom_id,
        body=body,
        as_user=as_user,
        user=user,
        server=server,
    )


# ---------------------------------------------------------------------------
# Terminal (portrait) views
# ---------------------------------------------------------------------------


def _account_terminal_endpoint(method_name: str) -> Any:
    """Build a no-body terminal_* endpoint for the account's own memory."""

    async def _handler(
        limit: int = Query(default=5, ge=1, le=20),
        as_user: int | None = None,
        user: Any = Depends(current_user),
        server: Any = Depends(get_server),
    ) -> dict[str, Any]:
        _require_account_scope(server)
        return await call_memory_rpc_async(
            agent_id=ACCOUNT_MEMORY_SCOPE_ID,
            method=method_name,
            params={"limit": limit},
            user=user,
            as_user=as_user,
            server=server,
        )

    _handler.__name__ = method_name
    return _handler


for _terminal_method in (
    "about_me",
    "current_focus",
    "things_you_told_me",
    "recent_stories",
    "entities",
):
    router.add_api_route(
        f"/memory/terminal/{_terminal_method}",
        _account_terminal_endpoint(f"terminal_{_terminal_method}"),
        methods=["GET"],
        summary=f"Account memory: terminal_{_terminal_method}",
    )


# ---------------------------------------------------------------------------
# Atlas (memory canvas)
# ---------------------------------------------------------------------------


class _AtlasIndexBody(BaseModel):
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=200, ge=1, le=500)
    query: str | None = None


@router.post("/memory/atlas/{source}/index")
async def account_list_atlas_index(
    source: Literal["atoms", "candidates"],
    body: _AtlasIndexBody = Body(...),
    as_user: int | None = None,
    user: Any = Depends(current_user),
    server: Any = Depends(get_server),
) -> dict[str, Any]:
    """Project the account's memories into canvas layout metadata.

    Mirrors the upstream ``/agents/{agent_id}/memory/atlas/{source}/index``
    endpoint: the canvas draws from the same listings, only with the heavy
    fields dropped. Details are fetched per record.
    """
    _require_account_scope(server)
    page = await call_memory_rpc_async(
        agent_id=ACCOUNT_MEMORY_SCOPE_ID,
        method="list_atoms" if source == "atoms" else "list_candidates",
        params=_strip_none(body.model_dump()),
        user=user,
        as_user=as_user,
        server=server,
    )
    fields: tuple[str, ...] = ("id", "importance", "confidence")
    if source == "atoms":
        fields += ("entity_id", "candidate_id", "kind")
    else:
        fields += (
            "target_entity_id",
            "candidate_type",
            "status",
            "subject_name",
            "subject_entity_type",
        )
    items = []
    for row in page["items"]:
        item = {field: row.get(field) for field in fields}
        if source == "candidates":
            # Review adapters sometimes copy the assertion into the subject as a
            # placeholder; that would draw every draft with the same label.
            subject = (row.get("subject_name") or "").strip()
            assertion = (row.get("assertion") or "").strip()
            item["subject_name"] = "" if subject in (assertion, assertion[:80]) else subject
        items.append(item)
    return {"items": items, "total": page["total"], "has_more": page["has_more"]}


# ---------------------------------------------------------------------------
# Dossier (manual documents)
# ---------------------------------------------------------------------------


@router.get("/memory/strong", response_model=StrongMemoryFile)
async def account_get_strong_memory(
    as_user: int | None = None,
    user: Any = Depends(current_user),
    server: Any = Depends(get_server),
) -> StrongMemoryFile:
    """Read the account's MEMORY.md."""
    _require_account_scope(server)
    return await get_strong_memory(
        agent_id=ACCOUNT_MEMORY_SCOPE_ID,
        as_user=as_user,
        user=user,
        server=server,
    )


@router.put("/memory/strong", response_model=StrongMemoryFile)
async def account_put_strong_memory(
    body: StrongMemoryBody = Body(...),
    as_user: int | None = None,
    user: Any = Depends(current_user),
    server: Any = Depends(get_server),
) -> StrongMemoryFile:
    """Replace the account's MEMORY.md."""
    _require_account_scope(server)
    return await put_strong_memory(
        agent_id=ACCOUNT_MEMORY_SCOPE_ID,
        body=body,
        as_user=as_user,
        user=user,
        server=server,
    )


@router.get("/memory/user", response_model=UserProfileFile)
async def account_get_user_profile(
    as_user: int | None = None,
    user: Any = Depends(current_user),
    server: Any = Depends(get_server),
) -> UserProfileFile:
    """Read the account's USER.md."""
    _require_account_scope(server)
    return await get_user_profile(
        agent_id=ACCOUNT_MEMORY_SCOPE_ID,
        as_user=as_user,
        user=user,
        server=server,
    )


@router.put("/memory/user", response_model=UserProfileFile)
async def account_put_user_profile(
    body: UserProfileBody = Body(...),
    as_user: int | None = None,
    user: Any = Depends(current_user),
    server: Any = Depends(get_server),
) -> UserProfileFile:
    """Replace the account's USER.md."""
    _require_account_scope(server)
    return await put_user_profile(
        agent_id=ACCOUNT_MEMORY_SCOPE_ID,
        body=body,
        as_user=as_user,
        user=user,
        server=server,
    )


@router.get("/memory/manual-review", response_model=ManualMemoryReview)
async def account_get_manual_memory_review(
    as_user: int | None = None,
    user: Any = Depends(current_user),
    server: Any = Depends(get_server),
) -> ManualMemoryReview:
    """Read the last reconciliation status of the account's documents."""
    _require_account_scope(server)
    return await get_manual_memory_review(
        agent_id=ACCOUNT_MEMORY_SCOPE_ID,
        as_user=as_user,
        user=user,
        server=server,
    )


@router.post("/memory/manual-review", response_model=ManualMemoryReview)
async def account_review_manual_memory(
    as_user: int | None = None,
    user: Any = Depends(current_user),
    server: Any = Depends(get_server),
) -> ManualMemoryReview:
    """Reconcile the account's documents with its ordinary memories."""
    _require_account_scope(server)
    return await review_manual_memory(
        agent_id=ACCOUNT_MEMORY_SCOPE_ID,
        as_user=as_user,
        user=user,
        server=server,
    )


# ---------------------------------------------------------------------------
# Conversations
# ---------------------------------------------------------------------------


@router.get("/memory/threads")
async def account_list_threads(
    limit: int = Query(default=100, ge=1, le=500),
    user: Any = Depends(current_user),
    server: Any = Depends(get_server),
) -> list[dict[str, Any]]:
    """List the account's conversations across every expert.

    The expert each conversation belongs to is part of the row: memory is the
    account's, and so are its conversations.
    """
    _require_account_scope(server)
    registry = server.app_runtime.gateway.thread_registry
    rows = registry.list_threads_for_user(user_id=int(user.id), limit=limit)
    message_repo = server.services.thread_message_repo
    with_messages = message_repo.threads_with_messages([r.thread_id for r in rows])
    return [
        {
            "thread_id": r.thread_id,
            "agent_id": r.agent_id,
            "title": r.title,
            "channel_type": r.channel_type,
            "session_key": r.session_key,
            "last_active": r.last_active,
            "created_at": r.created_at,
            "has_messages": r.thread_id in with_messages,
            "pinned": r.pinned,
            "owned": True,
            "model_ref": r.model_ref,
            "conversation_mode": r.conversation_mode or "craft",
        }
        for r in rows
    ]


# ---------------------------------------------------------------------------
# Account-level settings
# ---------------------------------------------------------------------------


@router.get("/memory/extract-config")
async def account_get_extract_config(
    user: Any = Depends(current_user),
    server: Any = Depends(get_server),
) -> dict[str, Any]:
    """Read the account's memory extraction settings."""
    _require_account_scope(server)
    config = load_account_extract_config(int(user.id), paths=server.services.paths)
    return {**config, "supported_call_options": memory_extract_supported_options()}


@router.put("/memory/extract-config")
async def account_put_extract_config(
    body: _ExtractConfigBody = Body(default_factory=_ExtractConfigBody),
    user: Any = Depends(current_user),
    server: Any = Depends(get_server),
) -> dict[str, Any]:
    """Persist the account's memory extraction settings.

    Unknown or omitted fields keep their stored value; seconds are clamped to
    the same bounds the expert-level endpoint uses.
    """
    _require_account_scope(server)
    registry = server.app_runtime.agent_registry
    patch = body.model_dump(exclude_none=True)

    if "memory_enabled" in patch:
        patch["memory_enabled"] = bool(patch["memory_enabled"])
    if "memory_capture_enabled" in patch:
        patch["memory_capture_enabled"] = bool(patch["memory_capture_enabled"])
    if "memory_recall_inject_enabled" in patch:
        patch["memory_recall_inject_enabled"] = bool(patch["memory_recall_inject_enabled"])
    if "extract_on_session_end" in patch:
        patch["extract_on_session_end"] = bool(patch["extract_on_session_end"])
    if "extract_trigger_mode" in patch:
        mode = str(patch["extract_trigger_mode"])
        if mode not in ("idle", "interval"):
            raise HTTPException(
                status_code=400, detail="extract_trigger_mode must be 'idle' or 'interval'"
            )
        patch["extract_trigger_mode"] = mode
    if "extract_idle_seconds" in patch:
        patch["extract_idle_seconds"] = _coerce_seconds(
            patch["extract_idle_seconds"], minimum=_MIN_IDLE_SECONDS
        )
    if "extract_interval_seconds" in patch:
        patch["extract_interval_seconds"] = _coerce_seconds(
            patch["extract_interval_seconds"], minimum=_MIN_INTERVAL_SECONDS
        )
    if "aux_model" in patch:
        patch["aux_model"] = _validated_aux_model(patch["aux_model"], registry.providers)
    if "extract_light_timeout_s" in patch:
        patch["extract_light_timeout_s"] = _coerce_aux_timeout(patch["extract_light_timeout_s"])
    if "extract_heavy_timeout_s" in patch:
        patch["extract_heavy_timeout_s"] = _coerce_aux_timeout(patch["extract_heavy_timeout_s"])
    if "extract_max_tokens" in patch:
        patch["extract_max_tokens"] = _coerce_aux_max_tokens(patch["extract_max_tokens"])
    if "extract_extra_body" in patch:
        patch["extract_extra_body"] = _coerce_aux_extra_body(patch["extract_extra_body"])

    config = save_account_extract_config(
        int(user.id), patch, paths=server.services.paths
    )
    return {**config, "supported_call_options": memory_extract_supported_options()}


class _AccountProactiveCareBody(BaseModel):
    enabled: bool = True
    active_hours_start: str = "09:00"
    active_hours_end: str = "22:00"
    min_interval_hours: int = 5
    max_interval_hours: int = 24

    @classmethod
    def _validate(cls, value: Any) -> "_AccountProactiveCareBody":
        from octop.infra.proactive.scheduler import _parse_hhmm  # noqa: PLC0415

        for raw in (value.active_hours_start, value.active_hours_end):
            parts = raw.split(":")
            if len(parts) != 2:
                raise ValueError(f"时间格式必须为 HH:MM，收到: {raw!r}")
            hour, minute = int(parts[0]), int(parts[1])
            if not (0 <= hour <= 23 and 0 <= minute <= 59):
                raise ValueError(f"时间超出范围: {raw!r}")
        if _parse_hhmm(value.active_hours_start) == _parse_hhmm(value.active_hours_end):
            raise ValueError("active_hours_start 与 active_hours_end 不能相同")
        if value.min_interval_hours < 1:
            raise ValueError("min_interval_hours 不能小于 1 小时（防止频繁打扰）")
        if value.min_interval_hours > value.max_interval_hours:
            raise ValueError("min_interval_hours 不能大于 max_interval_hours")
        return value


@router.get("/memory/proactive-care")
async def account_get_proactive_care(
    user: Any = Depends(current_user),
    server: Any = Depends(get_server),
) -> dict[str, Any]:
    """Read the account's proactive-care push settings."""
    _require_account_scope(server)
    return load_account_proactive_config(int(user.id), paths=server.services.paths)


@router.put("/memory/proactive-care")
async def account_put_proactive_care(
    body: _AccountProactiveCareBody = Body(...),
    user: Any = Depends(current_user),
    server: Any = Depends(get_server),
) -> dict[str, Any]:
    """Save the account's proactive-care push settings."""
    _require_account_scope(server)
    try:
        body = _AccountProactiveCareBody._validate(body)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return save_account_proactive_config(
        int(user.id), body.model_dump(), paths=server.services.paths
    )


__all__ = ["ACCOUNT_MEMORY_SCOPE_ID", "router"]
