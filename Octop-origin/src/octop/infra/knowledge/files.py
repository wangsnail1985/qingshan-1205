"""Filesystem layout and safe document persistence for knowledge bases."""

from __future__ import annotations

import shutil
from pathlib import Path

from octop.infra.utils.paths import PathLayout


def knowledge_base_dir(kb_id: str, *, paths: PathLayout | None = None) -> Path:
    layout = paths if paths is not None else PathLayout.from_env()
    return layout.knowledge_dir / kb_id


def documents_dir(kb_id: str, *, paths: PathLayout | None = None) -> Path:
    base = (
        knowledge_base_dir(kb_id)
        if paths is None
        else knowledge_base_dir(kb_id, paths=paths)
    )
    path = base / "docs"
    path.mkdir(parents=True, exist_ok=True)
    return path


def document_path(
    kb_id: str, doc_id: str, filename: str, *, paths: PathLayout | None = None
) -> Path:
    suffix = Path(filename).suffix.lower()
    base = (
        documents_dir(kb_id)
        if paths is None
        else documents_dir(kb_id, paths=paths)
    )
    return base / f"{doc_id}{suffix}"


def write_document(
    kb_id: str,
    doc_id: str,
    filename: str,
    content: bytes,
    *,
    paths: PathLayout | None = None,
) -> Path:
    path = document_path(kb_id, doc_id, filename, paths=paths)
    path.write_bytes(content)
    return path


def delete_document_file(
    kb_id: str, doc_id: str, filename: str, *, paths: PathLayout | None = None
) -> None:
    document_path(kb_id, doc_id, filename, paths=paths).unlink(missing_ok=True)


def delete_knowledge_base_files(
    kb_id: str, *, paths: PathLayout | None = None
) -> None:
    target = (
        knowledge_base_dir(kb_id)
        if paths is None
        else knowledge_base_dir(kb_id, paths=paths)
    )
    shutil.rmtree(target, ignore_errors=True)
