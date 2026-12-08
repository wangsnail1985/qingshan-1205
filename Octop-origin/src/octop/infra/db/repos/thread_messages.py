"""Projection rows used by the dashboard history API."""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from octop.infra.db.pool import DatabasePool
from octop.infra.db.repos._base import DbRow, now_ts


def _message_body_text(message_json: str) -> str:
    """Human-visible text of one projected LangChain message, '' when none."""
    try:
        payload = json.loads(message_json)
    except (json.JSONDecodeError, TypeError, ValueError):
        return ""
    if not isinstance(payload, dict):
        return ""
    data = payload.get("data")
    if not isinstance(data, dict):
        return ""
    content = data.get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict) and isinstance(block.get("text"), str):
                parts.append(block["text"])
        return "\n".join(parts)
    return ""


def _snippet_around(text: str, hit: int, needle: str, *, width: int = 60) -> str:
    """One-line fragment around the first match, ellipsised on both sides."""
    start = max(0, hit - width)
    end = min(len(text), hit + len(needle) + width)
    fragment = text[start:end].replace("\n", " ").strip()
    prefix = "…" if start > 0 else ""
    suffix = "…" if end < len(text) else ""
    return f"{prefix}{fragment}{suffix}"


@dataclass(frozen=True)
class ThreadMessageInput:
    message_id: str | None
    role: str
    message_json: str
    created_at: int


@dataclass(frozen=True)
class ThreadMessageRow:
    seq: int
    message_id: str | None
    role: str
    message_json: str
    created_at: int

    @classmethod
    def from_row(cls, row: DbRow) -> ThreadMessageRow:
        return cls(
            seq=int(row["seq"]),
            message_id=str(row["message_id"]) if row["message_id"] else None,
            role=str(row["role"]),
            message_json=str(row["message_json"]),
            created_at=int(row["created_at"]),
        )


@dataclass(frozen=True)
class ThreadProjectionCandidate:
    thread_id: str
    status: str


@dataclass(frozen=True)
class ThreadProjectionSummary:
    pending: int = 0
    queued: int = 0
    running: int = 0
    failed: int = 0

    @property
    def remaining(self) -> int:
        return self.pending + self.queued + self.running + self.failed


class ThreadMessageRepo:
    """Keep checkpoint-sized data out of normal dashboard history reads."""

    def __init__(self, db: DatabasePool) -> None:
        self._db = db

    def head(self, thread_id: str) -> int:
        with self._db.connect() as conn:
            row = conn.execute(
                "SELECT COALESCE(MAX(seq),0) FROM thread_messages WHERE thread_id=?", (thread_id,)
            ).fetchone()
        return int(row[0])

    def threads_with_messages(self, thread_ids: Sequence[str]) -> set[str]:
        """Which of *thread_ids* actually have projected messages.

        The dashboard used to infer this from ``title`` / ``last_active``,
        which marks threads that were created and named but never received a
        turn as "has messages" — clicking them opened an empty conversation.
        """
        ids = [tid for tid in thread_ids if tid]
        if not ids:
            return set()
        placeholders = ",".join("?" for _ in ids)
        with self._db.connect() as conn:
            rows = conn.execute(
                f"SELECT DISTINCT thread_id FROM thread_messages "  # noqa: S608 - placeholders only
                f"WHERE thread_id IN ({placeholders})",
                tuple(ids),
            ).fetchall()
        return {str(row[0]) for row in rows}

    def search_content(
        self,
        thread_ids: Sequence[str],
        query: str,
        *,
        limit: int = 30,
        scan_cap: int = 5000,
    ) -> list[dict[str, Any]]:
        """Full-text-ish search over projected message bodies.

        Returns at most *limit* entries, one per thread, each with the latest
        matching snippet. Only ``human`` / ``ai`` message bodies are searched —
        tool payloads and LangChain envelope fields (``additional_kwargs``,
        ``response_metadata``) are noise for a conversation search. Rows are
        scanned newest-first so the snippet reflects the most recent hit, and
        the scan stops after *scan_cap* rows to bound cost on large stores.
        """
        needle = query.strip().casefold()
        if not needle or not thread_ids:
            return []
        ids = [tid for tid in thread_ids if tid]
        if not ids:
            return []
        placeholders = ",".join("?" for _ in ids)
        sql = (
            "SELECT thread_id, seq, role, message_json FROM thread_messages "
            f"WHERE thread_id IN ({placeholders}) "  # noqa: S608 - placeholders only
            "ORDER BY created_at DESC, seq DESC, rowid DESC"
        )
        found: dict[str, dict[str, Any]] = {}
        scanned = 0
        with self._db.connect() as conn:
            cursor = conn.execute(sql, tuple(ids))
            for row in cursor:
                if len(found) >= limit or scanned >= scan_cap:
                    break
                scanned += 1
                if str(row["role"]) not in ("human", "ai"):
                    continue
                text = _message_body_text(str(row["message_json"]))
                if not text:
                    continue
                hit = text.casefold().find(needle)
                if hit < 0:
                    continue
                tid = str(row["thread_id"])
                if tid in found:
                    continue
                found[tid] = {
                    "thread_id": tid,
                    "seq": int(row["seq"]),
                    "snippet": _snippet_around(text, hit, needle),
                }
        return list(found.values())

    def range_rows(self, thread_id: str, start: int, end: int) -> list[ThreadMessageRow]:
        """Read an immutable legacy interval without triggering projection backfill."""
        with self._db.connect() as conn:
            rows = conn.execute(
                "SELECT seq,message_id,role,message_json,created_at FROM thread_messages "
                "WHERE thread_id=? AND seq>? AND seq<=? ORDER BY seq",
                (thread_id, start, end),
            ).fetchall()
        return [ThreadMessageRow.from_row(row) for row in rows]

    def projection_status(self, thread_id: str) -> str:
        with self._db.connect() as conn:
            row = conn.execute(
                "SELECT status FROM thread_history_projection WHERE thread_id = ?",
                (thread_id,),
            ).fetchone()
        return str(row["status"]) if row else "pending"

    def mark_projection(
        self,
        thread_id: str,
        status: str,
        *,
        error: str | None = None,
    ) -> None:
        with self._db.transaction() as conn:
            conn.execute(
                "INSERT INTO thread_history_projection(thread_id, status, updated_at, error) "
                "VALUES (?, ?, ?, ?) "
                "ON CONFLICT(thread_id) DO UPDATE SET "
                "status = excluded.status, updated_at = excluded.updated_at, error = excluded.error",
                (thread_id, status, now_ts(), error),
            )

    def migration_summary(self, *, agent_id: str, user_id: int) -> ThreadProjectionSummary:
        """Count legacy threads that still need a history projection."""
        counts = {"pending": 0, "queued": 0, "running": 0, "failed": 0}
        with self._db.connect() as conn:
            rows = conn.execute(
                "SELECT COALESCE(p.status, 'pending') AS status, COUNT(*) AS total "
                "FROM threads t LEFT JOIN thread_history_projection p "
                "ON p.thread_id = t.thread_id "
                "WHERE t.agent_id = ? AND t.user_id = ? "
                "AND COALESCE(p.status, 'pending') != 'ready' "
                "GROUP BY COALESCE(p.status, 'pending')",
                (agent_id, user_id),
            ).fetchall()
        for row in rows:
            status = str(row["status"])
            if status in counts:
                counts[status] = int(row["total"])
            else:
                counts["pending"] += int(row["total"])
        return ThreadProjectionSummary(**counts)

    def migration_candidates(
        self,
        *,
        agent_id: str,
        user_id: int,
        limit: int,
    ) -> list[ThreadProjectionCandidate]:
        """Return recent legacy threads first without reading checkpoint blobs."""
        if limit <= 0:
            return []
        with self._db.connect() as conn:
            rows = conn.execute(
                "SELECT t.thread_id, COALESCE(p.status, 'pending') AS status "
                "FROM threads t LEFT JOIN thread_history_projection p "
                "ON p.thread_id = t.thread_id "
                "WHERE t.agent_id = ? AND t.user_id = ? "
                "AND COALESCE(p.status, 'pending') != 'ready' "
                "ORDER BY t.last_active DESC, t.thread_id DESC LIMIT ?",
                (agent_id, user_id, limit),
            ).fetchall()
        return [
            ThreadProjectionCandidate(thread_id=str(row["thread_id"]), status=str(row["status"]))
            for row in rows
        ]

    def migration_active_thread_ids(self, *, agent_id: str, user_id: int) -> list[str]:
        """Persisted queued/running IDs, used to distinguish live work from restart residue."""
        with self._db.connect() as conn:
            rows = conn.execute(
                "SELECT t.thread_id FROM threads t "
                "JOIN thread_history_projection p ON p.thread_id = t.thread_id "
                "WHERE t.agent_id = ? AND t.user_id = ? "
                "AND p.status IN ('queued', 'running')",
                (agent_id, user_id),
            ).fetchall()
        return [str(row["thread_id"]) for row in rows]

    def page(
        self,
        thread_id: str,
        *,
        limit: int,
        offset: int = 0,
    ) -> tuple[list[ThreadMessageRow], bool]:
        with self._db.connect() as conn:
            rows = conn.execute(
                "SELECT seq, message_id, role, message_json, created_at "
                "FROM thread_messages WHERE thread_id = ? "
                "ORDER BY seq DESC LIMIT ? OFFSET ?",
                (thread_id, limit + 1, max(0, offset)),
            ).fetchall()
        has_more = len(rows) > limit
        page = [ThreadMessageRow.from_row(row) for row in rows[:limit]]
        page.reverse()
        return page, has_more

    def append_if_ready(
        self,
        thread_id: str,
        messages: Sequence[ThreadMessageInput],
    ) -> int:
        """Append one completed turn. Pending legacy threads wait for backfill."""
        if not messages:
            return 0
        inserted = 0
        with self._db.transaction() as conn:
            state = conn.execute(
                "SELECT status FROM thread_history_projection WHERE thread_id = ?",
                (thread_id,),
            ).fetchone()
            if state is None or str(state["status"]) != "ready":
                return 0
            if self._db.dialect == "postgresql":
                conn.execute(
                    "SELECT thread_id FROM threads WHERE thread_id = ? FOR UPDATE",
                    (thread_id,),
                ).fetchone()
            row = conn.execute(
                "SELECT COALESCE(MAX(seq), 0) AS max_seq FROM thread_messages WHERE thread_id = ?",
                (thread_id,),
            ).fetchone()
            seq = int(row["max_seq"]) if row else 0
            for message in messages:
                if message.message_id:
                    duplicate = conn.execute(
                        "SELECT 1 FROM thread_messages WHERE thread_id = ? AND message_id = ?",
                        (thread_id, message.message_id),
                    ).fetchone()
                    if duplicate is not None:
                        continue
                seq += 1
                conn.execute(
                    "INSERT INTO thread_messages("
                    "thread_id, seq, message_id, role, message_json, created_at"
                    ") VALUES (?, ?, ?, ?, ?, ?)",
                    (
                        thread_id,
                        seq,
                        message.message_id,
                        message.role,
                        message.message_json,
                        message.created_at,
                    ),
                )
                inserted += 1
        return inserted

    def replace_all(
        self,
        thread_id: str,
        messages: Sequence[ThreadMessageInput],
    ) -> int:
        """Publish a decoded legacy checkpoint using short write batches.

        Readers are gated by ``status != ready``, so the batches stay invisible
        without holding SQLite's writer lock for the entire transcript.
        """
        with self._db.transaction() as conn:
            if self._db.dialect == "postgresql":
                conn.execute(
                    "SELECT thread_id FROM threads WHERE thread_id = ? FOR UPDATE",
                    (thread_id,),
                ).fetchone()
            conn.execute("DELETE FROM thread_messages WHERE thread_id = ?", (thread_id,))
        batch_size = 200
        for start in range(0, len(messages), batch_size):
            with self._db.transaction() as conn:
                for index, message in enumerate(messages[start : start + batch_size], start=start):
                    conn.execute(
                        "INSERT INTO thread_messages("
                        "thread_id, seq, message_id, role, message_json, created_at"
                        ") VALUES (?, ?, ?, ?, ?, ?)",
                        (
                            thread_id,
                            index + 1,
                            message.message_id,
                            message.role,
                            message.message_json,
                            message.created_at,
                        ),
                    )
        self.mark_projection(thread_id, "ready")
        return len(messages)
