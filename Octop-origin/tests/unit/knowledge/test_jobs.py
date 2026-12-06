"""Unit tests for in-process document indexing jobs."""

from __future__ import annotations

import asyncio
import threading
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from octop.infra.db.migrate import run_migrations
from octop.infra.db.pool import SqlitePool
from octop.infra.db.repos.knowledge import KnowledgeRepo
from octop.infra.db.repos.settings import SettingsRepo
from octop.infra.db.repos.users import UserRepo
from octop.infra.knowledge import jobs
from octop.infra.knowledge.files import write_document
from octop.infra.knowledge.index import KnowledgeIndex


def test_enqueue_index_document_limits_concurrency(monkeypatch: pytest.MonkeyPatch) -> None:
    jobs.reset_index_semaphore_for_tests()

    lock = threading.Lock()
    active = 0
    peak = 0
    entered = threading.Event()
    hold = threading.Event()

    def blocking(_services: object, _kb: str, _doc: str) -> None:
        nonlocal active, peak
        with lock:
            active += 1
            peak = max(peak, active)
        entered.set()
        assert hold.wait(timeout=2)
        with lock:
            active -= 1

    monkeypatch.setattr(jobs, "process_document", blocking)

    async def run() -> None:
        first = jobs.enqueue_index_document(object(), "kb", "d1")
        second = jobs.enqueue_index_document(object(), "kb", "d2")
        for _ in range(100):
            if entered.is_set():
                break
            await asyncio.sleep(0.01)
        await asyncio.sleep(0.05)
        assert peak == 1
        hold.set()
        await asyncio.gather(first, second)

    asyncio.run(run())
    assert peak == 1


def test_process_document_marks_empty_extract_as_failed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OCTOP_HOME", str(tmp_path / "home"))
    pool = SqlitePool(tmp_path / "octop.db")
    run_migrations(pool)
    repo = KnowledgeRepo(pool)
    owner_id = UserRepo(pool).create(username="owner", password_hash="h", role="user")
    kb = repo.create_base(
        owner_user_id=owner_id, name="Docs", embedding_model="BAAI/bge-small-zh-v1.5"
    )
    doc = repo.create_document(
        kb_id=kb.id, filename="blank.md", content_type="text/markdown", byte_size=0
    )
    write_document(kb.id, doc.id, doc.filename, b"   \n")
    services = SimpleNamespace(knowledge_repo=repo, settings_repo=SettingsRepo(pool))
    monkeypatch.setattr(jobs, "assert_knowledge_usable", lambda *_args: None)
    monkeypatch.setattr(
        jobs, "embed_knowledge_texts", lambda *_a, **_k: (_ for _ in ()).throw(AssertionError())
    )

    with pytest.raises(ValueError, match="no extractable text"):
        jobs.process_document(services, kb.id, doc.id)

    updated = repo.get_document(doc.id)
    assert updated is not None
    assert updated.status == "failed"
    assert updated.chunk_count == 0


def test_process_document_indexes_chunks_and_marks_ready(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OCTOP_HOME", str(tmp_path / "home"))
    pool = SqlitePool(tmp_path / "octop.db")
    run_migrations(pool)
    repo = KnowledgeRepo(pool)
    owner_id = UserRepo(pool).create(username="owner", password_hash="h", role="user")
    kb = repo.create_base(
        owner_user_id=owner_id, name="Docs", embedding_model="BAAI/bge-small-zh-v1.5"
    )
    doc = repo.create_document(
        kb_id=kb.id, filename="notes.md", content_type="text/markdown", byte_size=5
    )
    write_document(kb.id, doc.id, doc.filename, b"hello")
    services = SimpleNamespace(knowledge_repo=repo, settings_repo=SettingsRepo(pool))
    monkeypatch.setattr(jobs, "assert_knowledge_usable", lambda *_args: None)
    monkeypatch.setattr(
        jobs, "embed_knowledge_texts", lambda _services, texts: [[1.0, 0.0] for _ in texts]
    )

    jobs.process_document(services, kb.id, doc.id)

    updated = repo.get_document(doc.id)
    assert updated is not None
    assert updated.status == "ready"
    assert updated.chunk_count == 1
    assert KnowledgeIndex(kb.id).search([1.0, 0.0], 1)[0].doc_id == doc.id


def test_process_document_writes_anchored_chunks_and_tree(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from octop.infra.knowledge.page_index import SqlitePageIndex

    monkeypatch.setenv("OCTOP_HOME", str(tmp_path / "home"))
    pool = SqlitePool(tmp_path / "octop.db")
    run_migrations(pool)
    repo = KnowledgeRepo(pool)
    owner_id = UserRepo(pool).create(username="owner", password_hash="h", role="user")
    kb = repo.create_base(owner_user_id=owner_id, name="Docs", embedding_model="m")
    doc = repo.create_document(
        kb_id=kb.id, filename="policy.md", content_type="text/markdown", byte_size=10
    )
    write_document(kb.id, doc.id, doc.filename, "前言\n\n## 6 报销\n\n票据三日内提交".encode())
    services = SimpleNamespace(knowledge_repo=repo, settings_repo=SettingsRepo(pool))
    monkeypatch.setattr(jobs, "assert_knowledge_usable", lambda *_args: None)
    monkeypatch.setattr(
        jobs, "embed_knowledge_texts", lambda _services, texts: [[1.0, 0.0] for _ in texts]
    )

    jobs.process_document(services, kb.id, doc.id)

    hit = KnowledgeIndex(kb.id).search([1.0, 0.0], 1)[0]
    assert hit.anchor in {"¶0", "§6 报销"}
    nodes = SqlitePageIndex(kb.id).doc_node_rows(doc.id)
    assert [node.anchor for node in nodes] == ["¶0", "§6 报销"]


def test_process_document_succeeds_when_tree_write_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OCTOP_HOME", str(tmp_path / "home"))
    pool = SqlitePool(tmp_path / "octop.db")
    run_migrations(pool)
    repo = KnowledgeRepo(pool)
    owner_id = UserRepo(pool).create(username="owner", password_hash="h", role="user")
    kb = repo.create_base(owner_user_id=owner_id, name="Docs", embedding_model="m")
    doc = repo.create_document(
        kb_id=kb.id, filename="notes.md", content_type="text/markdown", byte_size=5
    )
    write_document(kb.id, doc.id, doc.filename, b"hello")
    services = SimpleNamespace(knowledge_repo=repo, settings_repo=SettingsRepo(pool))
    monkeypatch.setattr(jobs, "assert_knowledge_usable", lambda *_args: None)
    monkeypatch.setattr(
        jobs, "embed_knowledge_texts", lambda _services, texts: [[1.0, 0.0] for _ in texts]
    )

    def boom(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError("page tree storage is unavailable")

    monkeypatch.setattr(jobs, "build_nodes", boom)

    jobs.process_document(services, kb.id, doc.id)

    updated = repo.get_document(doc.id)
    assert updated is not None
    assert updated.status == "ready"


def test_process_document_skips_a_document_moved_to_another_base(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OCTOP_HOME", str(tmp_path / "home"))
    pool = SqlitePool(tmp_path / "octop.db")
    run_migrations(pool)
    repo = KnowledgeRepo(pool)
    owner_id = UserRepo(pool).create(username="owner", password_hash="h", role="user")
    old = repo.create_base(owner_user_id=owner_id, name="Old")
    new = repo.create_base(owner_user_id=owner_id, name="New")
    doc = repo.create_document(
        kb_id=old.id, filename="notes.md", content_type="text/markdown", byte_size=5
    )
    repo.move_to_base(doc, target_kb_id=new.id, target_folder="", max_documents=0)
    services = SimpleNamespace(knowledge_repo=repo, settings_repo=SettingsRepo(pool))
    monkeypatch.setattr(jobs, "assert_knowledge_usable", lambda *_args: None)

    jobs.process_document(services, old.id, doc.id)

    moved = repo.get_document(doc.id)
    assert moved is not None
    assert (moved.kb_id, moved.status) == (new.id, "pending")


def test_process_document_indexes_ocr_text(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OCTOP_HOME", str(tmp_path / "home"))
    pool = SqlitePool(tmp_path / "octop.db")
    run_migrations(pool)
    repo = KnowledgeRepo(pool)
    owner_id = UserRepo(pool).create(username="owner", password_hash="h", role="user")
    kb = repo.create_base(owner_user_id=owner_id, name="Scans", embedding_model="model")
    doc = repo.create_document(
        kb_id=kb.id, filename="scan.png", content_type="image/png", byte_size=5
    )
    write_document(kb.id, doc.id, doc.filename, b"image")
    services = SimpleNamespace(knowledge_repo=repo, settings_repo=SettingsRepo(pool))
    monkeypatch.setattr(jobs, "assert_knowledge_usable", lambda *_args: None)
    monkeypatch.setattr(
        jobs, "optional_ocr_page_extractor", lambda _services: lambda _path: [(1, "发票")]
    )
    monkeypatch.setattr(jobs, "embed_knowledge_texts", lambda _services, _texts: [[1.0, 0.0]])

    jobs.process_document(services, kb.id, doc.id)

    updated = repo.get_document(doc.id)
    assert updated is not None
    assert updated.status == "ready"
    assert KnowledgeIndex(kb.id).search([1.0, 0.0], 1)[0].text == "发票"


def test_reindex_all_updates_base_model_marks_documents_pending_and_enqueues(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pool = SqlitePool(tmp_path / "octop.db")
    run_migrations(pool)
    repo = KnowledgeRepo(pool)
    owner_id = UserRepo(pool).create(username="owner", password_hash="h", role="user")
    kb = repo.create_base(owner_user_id=owner_id, name="Docs", embedding_model="old-model")
    doc = repo.create_document(
        kb_id=kb.id, filename="notes.md", content_type="text/markdown", byte_size=5
    )
    repo.update_document(doc.id, status="ready", chunk_count=1)
    services = SimpleNamespace(knowledge_repo=repo)
    enqueued: list[tuple[str, str]] = []
    monkeypatch.setattr(
        jobs,
        "enqueue_index_document",
        lambda _services, kb_id, doc_id: enqueued.append((kb_id, doc_id)),
    )

    jobs.reindex_all_documents(services, "new-model")

    assert repo.get_base(kb.id).embedding_model == "new-model"
    assert repo.get_base(kb.id).embedding_dim == 0
    assert repo.get_document(doc.id).status == "pending"
    assert enqueued == [(kb.id, doc.id)]


def test_resume_pending_index_jobs_resets_processing_and_enqueues(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pool = SqlitePool(tmp_path / "octop.db")
    run_migrations(pool)
    repo = KnowledgeRepo(pool)
    owner_id = UserRepo(pool).create(username="owner", password_hash="h", role="user")
    kb = repo.create_base(owner_user_id=owner_id, name="Docs")
    doc = repo.create_document(
        kb_id=kb.id, filename="notes.md", content_type="text/markdown", byte_size=5
    )
    repo.update_document(doc.id, status="processing")
    services = SimpleNamespace(knowledge_repo=repo)
    enqueued: list[tuple[str, str]] = []
    monkeypatch.setattr(
        jobs,
        "enqueue_index_document",
        lambda _services, kb_id, doc_id: enqueued.append((kb_id, doc_id)),
    )

    jobs.resume_pending_index_jobs(services)

    assert repo.get_document(doc.id).status == "pending"
    assert enqueued == [(kb.id, doc.id)]


def test_indexing_refreshes_an_existing_graph_after_the_index_slot(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    jobs.reset_index_semaphore_for_tests()
    events: list[str] = []
    monkeypatch.setattr(jobs, "process_document", lambda *_args: events.append("indexed"))
    monkeypatch.setattr(
        jobs, "mark_document_reindexed", lambda _services, _kb, doc_id: doc_id == "with-graph"
    )
    monkeypatch.setattr(
        jobs,
        "enqueue_document_graph",
        lambda _services, _kb, doc_id: events.append(f"graph:{doc_id}"),
    )

    async def run() -> None:
        await jobs.enqueue_index_document(object(), "kb", "with-graph")
        await jobs.enqueue_index_document(object(), "kb", "without-graph")

    asyncio.run(run())

    assert events == ["indexed", "graph:with-graph", "indexed"]


def test_indexing_succeeds_when_the_graph_cannot_be_checked(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    jobs.reset_index_semaphore_for_tests()

    def boom(*_args: object) -> bool:
        raise RuntimeError("graph storage is unavailable")

    monkeypatch.setattr(jobs, "process_document", lambda *_args: None)
    monkeypatch.setattr(jobs, "mark_document_reindexed", boom)
    monkeypatch.setattr(
        jobs, "enqueue_document_graph", lambda *_args: pytest.fail("must not be queued")
    )

    async def run() -> None:
        await jobs.enqueue_index_document(object(), "kb", "doc")

    asyncio.run(run())


# -- bulk import: batched indexing and transient-failure retries ---------------


def test_embedding_retries_a_dropped_connection(monkeypatch: pytest.MonkeyPatch) -> None:
    """A transient transport error is retried instead of failing the import."""
    from octop.infra.knowledge import embed as embed_module

    calls: list[int] = []

    class _FakeResponse:
        def __init__(self, payload: dict[str, object]) -> None:
            self._payload = payload

        def json(self) -> dict[str, object]:
            return self._payload

        def raise_for_status(self) -> None:
            return None

    class _Client:
        def __init__(self, **_kwargs: object) -> None:
            pass

        def __enter__(self) -> _Client:
            return self

        def __exit__(self, *_exc: object) -> None:
            return None

        def post(self, *_args: object, **_kwargs: object) -> _FakeResponse:
            calls.append(1)
            if len(calls) < 3:
                raise httpx.ConnectError("connection reset by peer")
            return _FakeResponse({"data": [{"index": 0, "embedding": [0.1, 0.2]}]})

    # The shared fixture replaces the module-level symbol; reach the real one
    # through the private helper so the retry path is actually exercised.
    real_embed = embed_module._embed_with_retry
    monkeypatch.setattr(embed_module.httpx, "Client", _Client)
    monkeypatch.setattr(embed_module.time, "sleep", lambda _s: None)

    data = real_embed(
        _Client(), "https://embed.test/v1/embeddings", {}, {"model": "fake-emb", "input": ["x"]}
    )
    assert data == {"data": [{"index": 0, "embedding": [0.1, 0.2]}]}
    assert len(calls) == 3


def test_embedding_gives_up_after_the_retry_budget(monkeypatch: pytest.MonkeyPatch) -> None:
    """A persistent failure still surfaces instead of looping forever."""
    from octop.infra.knowledge import embed as embed_module

    calls: list[int] = []

    class _Client:
        def __init__(self, **_kwargs: object) -> None:
            pass

        def __enter__(self) -> _Client:
            return self

        def __exit__(self, *_exc: object) -> None:
            return None

        def post(self, *_args: object, **_kwargs: object) -> None:
            calls.append(1)
            raise httpx.ConnectError("connection reset by peer")

    monkeypatch.setattr(embed_module.httpx, "Client", _Client)
    monkeypatch.setattr(embed_module.time, "sleep", lambda _s: None)

    real_embed = embed_module._embed_with_retry

    with pytest.raises(httpx.ConnectError):
        real_embed(
            _Client(), "https://embed.test/v1/embeddings", {}, {"model": "fake-emb", "input": ["x"]}
        )
    assert len(calls) == embed_module._EMBED_RETRY_ATTEMPTS


def test_batch_index_embeds_every_document_in_one_call(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The batch path embeds all documents' chunks with a single provider call."""
    monkeypatch.setenv("OCTOP_HOME", str(tmp_path / "home"))
    pool = SqlitePool(tmp_path / "octop.db")
    run_migrations(pool)
    repo = KnowledgeRepo(pool)
    owner_id = UserRepo(pool).create(username="owner", password_hash="h", role="user")
    kb = repo.create_base(owner_user_id=owner_id, name="Docs", embedding_model="m")
    doc_ids = []
    for index in range(3):
        doc = repo.create_document(
            kb_id=kb.id, filename=f"batch-{index}.md", content_type="text/markdown", byte_size=10
        )
        write_document(
            kb.id,
            doc.id,
            doc.filename,
            f"# 文档 {index}\n\n这是第 {index} 个测试段落，内容用于验证批量索引。\n".encode(),
        )
        doc_ids.append(doc.id)
    services = SimpleNamespace(knowledge_repo=repo, settings_repo=SettingsRepo(pool))
    requests: list[list[str]] = []

    def fake_embed(_services: object, texts: list[str]) -> list[list[float]]:
        requests.append(list(texts))
        return [[1.0, 0.0] for _ in texts]

    monkeypatch.setattr(jobs, "assert_knowledge_usable", lambda *_args: None)
    monkeypatch.setattr(jobs, "embed_knowledge_texts", fake_embed)

    indexed = jobs.index_documents_batch(services, kb.id, doc_ids)

    assert indexed == 3
    # One embedding request covered the chunks of all three documents.
    assert len(requests) == 1
    assert len(requests[0]) == 3
    states = {
        document.filename: document.status
        for document in repo.list_documents(kb.id)
        if not document.is_dir
    }
    assert set(states.values()) == {"ready"}
    assert KnowledgeIndex(kb.id).search([1.0, 0.0], 3)[0].doc_id in doc_ids


def test_batch_index_marks_every_document_failed_when_embedding_dies(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OCTOP_HOME", str(tmp_path / "home"))
    pool = SqlitePool(tmp_path / "octop.db")
    run_migrations(pool)
    repo = KnowledgeRepo(pool)
    owner_id = UserRepo(pool).create(username="owner", password_hash="h", role="user")
    kb = repo.create_base(owner_user_id=owner_id, name="Docs", embedding_model="m")
    doc_ids = []
    for index in range(2):
        doc = repo.create_document(
            kb_id=kb.id, filename=f"batch-{index}.md", content_type="text/markdown", byte_size=10
        )
        write_document(kb.id, doc.id, doc.filename, f"段落 {index}".encode())
        doc_ids.append(doc.id)
    services = SimpleNamespace(knowledge_repo=repo, settings_repo=SettingsRepo(pool))

    def boom(_services: object, _texts: list[str]) -> list[list[float]]:
        raise RuntimeError("embedding provider is down")

    monkeypatch.setattr(jobs, "assert_knowledge_usable", lambda *_args: None)
    monkeypatch.setattr(jobs, "embed_knowledge_texts", boom)

    with pytest.raises(RuntimeError):
        jobs.index_documents_batch(services, kb.id, doc_ids)

    states = {repo.get_document(doc_id).status for doc_id in doc_ids}
    assert states == {"failed"}
