from __future__ import annotations

from pathlib import Path

from octop.infra.db.migrate import run_migrations
from octop.infra.db.pool import SqlitePool
from octop.infra.db.repos.agents import AgentRepo
from octop.infra.db.repos.thread_messages import ThreadMessageInput, ThreadMessageRepo
from octop.infra.db.repos.threads import ThreadRepo
from octop.infra.db.repos.users import UserRepo


def _repos(tmp_path: Path) -> tuple[SqlitePool, ThreadRepo, ThreadMessageRepo]:
    db = SqlitePool(tmp_path / "octop.db")
    run_migrations(db)
    user_id = UserRepo(db).create(username="u", password_hash="hash", role="user")
    AgentRepo(db).create(agent_id="agt", user_id=user_id, name="Agent")
    return db, ThreadRepo(db), ThreadMessageRepo(db)


def _message(mid: str | None, text: str) -> ThreadMessageInput:
    return ThreadMessageInput(
        message_id=mid,
        role="human",
        message_json=f'{{"text":"{text}"}}',
        created_at=1,
    )


def test_new_thread_projection_appends_and_pages(tmp_path: Path) -> None:
    _db, threads, messages = _repos(tmp_path)
    threads.insert(
        thread_id="thr",
        agent_id="agt",
        user_id=1,
        channel_type="dashboard",
        session_key="sk",
        last_active=0,
    )

    assert messages.projection_status("thr") == "ready"
    assert (
        messages.append_if_ready(
            "thr",
            [_message("m1", "one"), _message("m2", "two"), _message("m3", "three")],
        )
        == 3
    )
    assert messages.append_if_ready("thr", [_message("m3", "replay")]) == 0

    recent, more = messages.page("thr", limit=2)
    older, older_more = messages.page("thr", limit=2, offset=2)
    assert [row.message_id for row in recent] == ["m2", "m3"]
    assert more is True
    assert [row.message_id for row in older] == ["m1"]
    assert older_more is False


def test_pending_legacy_thread_only_publishes_after_replace(tmp_path: Path) -> None:
    _db, threads, messages = _repos(tmp_path)
    threads.insert(
        thread_id="legacy",
        agent_id="agt",
        user_id=1,
        channel_type="dashboard",
        session_key="legacy-sk",
        last_active=10,
    )
    messages.mark_projection("legacy", "pending")

    assert messages.append_if_ready("legacy", [_message("new", "new")]) == 0
    assert (
        messages.replace_all(
            "legacy",
            [_message("old", "old"), _message("new", "new")],
        )
        == 2
    )
    page, more = messages.page("legacy", limit=25)
    assert messages.projection_status("legacy") == "ready"
    assert [row.message_id for row in page] == ["old", "new"]
    assert more is False


def test_migration_summary_and_candidates_are_scoped(tmp_path: Path) -> None:
    _db, threads, messages = _repos(tmp_path)
    for thread_id, last_active in (("old-1", 10), ("old-2", 20), ("empty", 0)):
        threads.insert(
            thread_id=thread_id,
            agent_id="agt",
            user_id=1,
            channel_type="dashboard",
            session_key=thread_id,
            last_active=last_active,
        )
    messages.mark_projection("old-1", "pending")
    messages.mark_projection("old-2", "failed", error="boom")

    summary = messages.migration_summary(agent_id="agt", user_id=1)
    candidates = messages.migration_candidates(agent_id="agt", user_id=1, limit=10)

    assert summary.remaining == 2
    assert summary.pending == 1
    assert summary.failed == 1
    assert [(row.thread_id, row.status) for row in candidates] == [
        ("old-2", "failed"),
        ("old-1", "pending"),
    ]


def _lc_message(role: str, content: object) -> ThreadMessageInput:
    import json

    return ThreadMessageInput(
        message_id=None,
        role=role,
        message_json=json.dumps(
            {"type": role, "data": {"content": content}}, ensure_ascii=False
        ),
        created_at=1,
    )


def test_search_content_finds_body_and_builds_snippet(tmp_path: Path) -> None:
    _db, threads, messages = _repos(tmp_path)
    threads.insert(
        thread_id="thr_a",
        agent_id="agt",
        user_id=1,
        channel_type="dashboard",
        session_key="sk_a",
        last_active=0,
    )
    threads.insert(
        thread_id="thr_b",
        agent_id="agt",
        user_id=1,
        channel_type="dashboard",
        session_key="sk_b",
        last_active=0,
    )
    messages.append_if_ready(
        "thr_a",
        [
            _lc_message("human", "帮我查一下青山镇的天气情况"),
            _lc_message("ai", "青山镇今天晴，气温 12 度。"),
        ],
    )
    messages.append_if_ready(
        "thr_b",
        [
            _lc_message("tool", "青山镇 internal tool payload should be ignored"),
            _lc_message("ai", [{"type": "text", "text": "前半段\n"}, {"type": "text", "text": "青山镇 Block Text"}]),
        ],
    )

    hits = messages.search_content(["thr_a", "thr_b"], "青山镇")
    # Cross-thread ordering is the endpoint's job (thread last_active); the
    # repo only guarantees one entry per thread with a deterministic scan.
    assert {h["thread_id"] for h in hits} == {"thr_a", "thr_b"}
    snippets = {h["thread_id"]: h["snippet"] for h in hits}
    assert "青山镇" in snippets["thr_a"]
    assert "气温" in snippets["thr_a"] or "晴" in snippets["thr_a"]
    # List-of-blocks content is searchable and newlines are flattened.
    assert "Block Text" in snippets["thr_b"]
    # Case-insensitive matching.
    assert messages.search_content(["thr_a"], "QINGSHAN") == []
    hits_en = messages.search_content(["thr_b"], "block text")
    assert hits_en and hits_en[0]["thread_id"] == "thr_b"

    # Empty query / empty thread list short-circuit.
    assert messages.search_content(["thr_a"], "  ") == []
    assert messages.search_content([], "青山镇") == []


def test_search_content_returns_one_entry_per_thread(tmp_path: Path) -> None:
    _db, threads, messages = _repos(tmp_path)
    threads.insert(
        thread_id="thr_a",
        agent_id="agt",
        user_id=1,
        channel_type="dashboard",
        session_key="sk_a",
        last_active=0,
    )
    messages.append_if_ready(
        "thr_a",
        [
            _lc_message("human", "keyword early"),
            _lc_message("ai", "keyword again later"),
        ],
    )
    hits = messages.search_content(["thr_a"], "keyword")
    assert len(hits) == 1
    # Newest-first scan: the snippet comes from the latest matching message.
    assert hits[0]["snippet"].startswith("keyword again")
    assert messages.search_content(["thr_a"], "keyword", limit=0) == []
