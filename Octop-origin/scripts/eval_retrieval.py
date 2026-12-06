"""Run the retrieval evaluation set against the knowledge base of an OCTOP_HOME.

Two layers, mirroring the school-kb lineage's evaluation design:

- ``octop.infra.knowledge.evaluation.metrics`` scores a JSONL case set through
  the real retrieval pipeline and prints recall@k / MRR / anchor hit / rejection;
- public corpora (T2Ranking) are converted once into the same JSONL shape plus
  a passage corpus directory, then scored here.

Usage::

    # 0) point at the instance whose embedding config you want to test
    export OCTOP_HOME='D:\\qingshan-1205\\.octop-data'

    # 1) seed the public corpus into a dedicated eval knowledge base (once)
    python scripts/eval_retrieval.py --seed --reset

    # 2) run the evaluation (uses the instance's configured embedding model)
    python scripts/eval_retrieval.py --k 8

    # gate a build: non-zero exit when the pass rate drops below the threshold
    python scripts/eval_retrieval.py --min-pass 0.8

Exit codes: 0 = passed, 1 = below threshold, 2 = setup problem.
"""

from __future__ import annotations

import argparse
import asyncio
import dataclasses
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT / "src") not in sys.path:
    # Evaluate the working tree, not a stale venv copy.
    sys.path.insert(0, str(ROOT / "src"))

DEFAULT_EVAL = ROOT / "eval" / "t2ranking.jsonl"
DEFAULT_CORPUS = ROOT / "eval" / "t2ranking_corpus"
DEFAULT_KB_NAME = "t2ranking-eval"
_SEED_BATCH = 250


def _load_services(home: Path | None) -> Any:
    from octop.config import load_config
    from octop.infra.db.factory import open_database
    from octop.infra.db.migrate import run_migrations
    from octop.infra.db.services import build_shared_services
    from octop.infra.utils.paths import PathLayout

    paths = PathLayout(home) if home else PathLayout.from_env()
    config = load_config(paths.config)
    db = open_database(config, paths)
    run_migrations(db)
    return build_shared_services(db=db, paths=paths, config=config)


def _resolve_actor(services: Any, username: str | None) -> Any:
    """Pick the caller whose visible bases include the evaluation corpus."""
    users = services.user_repo.list()
    if username:
        user = services.user_repo.get_by_username(username)
        if user is None:
            raise SystemExit(f"no such user: {username}")
        return user
    for user in users:
        if not user.disabled and user.role == "admin":
            return user
    for user in users:
        if not user.disabled:
            return user
    raise SystemExit("no user available in this OCTOP_HOME")


class _SettingsOverride:
    """Read-only view that pins a few settings keys for one eval run."""

    def __init__(self, repo: Any, overrides: dict[str, str]) -> None:
        self._repo = repo
        self._overrides = overrides

    def get(self, key: str) -> str | None:
        if key in self._overrides:
            return self._overrides[key]
        return self._repo.get(key)

    def set(self, key: str, value: str) -> None:
        return self._repo.set(key, value)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._repo, name)


def _apply_threshold_overrides(services: Any, args: argparse.Namespace) -> Any:
    overrides: dict[str, str] = {}
    if args.min_similarity is not None:
        overrides["knowledge_retrieval_min_similarity"] = repr(args.min_similarity)
    if args.min_hit_similarity is not None:
        overrides["knowledge_retrieval_min_hit_similarity"] = repr(args.min_hit_similarity)
    if not overrides:
        return services
    repos = dataclasses.replace(
        services.repos, settings_repo=_SettingsOverride(services.settings_repo, overrides)
    )
    return dataclasses.replace(services, repos=repos)


def _find_eval_base(services: Any, kb_name: str) -> Any | None:
    for base in services.knowledge_repo.list_all():
        if base.name == kb_name:
            return base
    return None


def seed(services: Any, actor: Any, args: argparse.Namespace) -> int:
    from octop.infra.knowledge.jobs import index_documents_batch
    from octop.infra.knowledge.service import KnowledgeService

    service = KnowledgeService(services)
    if not args.corpus.is_dir():
        print(f"corpus directory not found: {args.corpus}", file=sys.stderr)
        return 2
    files = sorted(args.corpus.glob("*.md"), key=lambda path: path.name)
    if not files:
        print(f"no .md passages under {args.corpus}", file=sys.stderr)
        return 2

    existing = _find_eval_base(services, args.kb_name)
    if existing is not None:
        if not args.reset:
            print(
                f"knowledge base '{args.kb_name}' already exists "
                f"({existing.id}); pass --reset to rebuild it",
                file=sys.stderr,
            )
            return 2
        service.delete_base(existing.id, actor_user_id=actor.id, is_admin=True)
        print(f"dropped previous eval base {existing.id}")

    base = service.create_base(
        owner_user_id=actor.id,
        name=args.kb_name,
        description="T2Ranking-1w retrieval evaluation corpus (scripts/eval_retrieval.py)",
        max_documents=10_000,
    )
    print(f"created knowledge base {base.id} ({args.kb_name}); uploading {len(files)} passages")
    doc_ids: list[str] = []
    for done, path in enumerate(files, start=1):
        document = service.upload_document(
            base.id,
            actor_user_id=actor.id,
            filename=path.name,
            content_type="text/markdown",
            content=path.read_bytes(),
            is_admin=True,
        )
        doc_ids.append(document.id)
        if done % 500 == 0:
            print(f"  uploaded {done}/{len(files)}")
    print(f"uploaded {len(doc_ids)} documents; indexing in batches of {_SEED_BATCH}")
    indexed = 0
    for start in range(0, len(doc_ids), _SEED_BATCH):
        indexed += index_documents_batch(services, base.id, doc_ids[start : start + _SEED_BATCH])
        print(f"  indexed {min(start + _SEED_BATCH, len(doc_ids))}/{len(doc_ids)}")
    failed = len(doc_ids) - indexed
    print(f"seed complete: {indexed} indexed, {failed} failed")
    return 0 if failed == 0 else 2


def evaluate(services: Any, actor: Any, args: argparse.Namespace) -> int:
    from octop.infra.knowledge.evaluation.metrics import (
        aggregate,
        load_cases,
        parse_citations,
        score_case,
    )
    from octop.infra.knowledge.retrieve import retrieve_context

    cases = load_cases(str(args.eval))
    if args.limit:
        cases = cases[: args.limit]
    base = _find_eval_base(services, args.kb_name)
    if base is None:
        print(
            f"no knowledge base named '{args.kb_name}'; run with --seed first",
            file=sys.stderr,
        )
        return 2
    documents = [
        document
        for document in services.knowledge_repo.list_documents(base.id)
        if document.status == "ready" and not document.is_dir
    ]
    if not documents:
        print(f"eval knowledge base '{args.kb_name}' has no indexed documents", file=sys.stderr)
        return 2
    kb_ids = [base.id]
    modes = dict.fromkeys(kb_ids, args.mode)

    async def run() -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        for done, case in enumerate(cases, start=1):
            text = await retrieve_context(
                services,
                user_id=actor.id,
                is_admin=True,
                query=str(case["query"]),
                knowledge_base_ids=kb_ids,
                knowledge_base_modes=modes,
                k=args.k,
                locale="zh",
            )
            results.append(score_case(case, parse_citations(text), k=args.k))
            if done % 20 == 0:
                print(f"  scored {done}/{len(cases)}")
        return results

    results = asyncio.run(run())
    report = aggregate(results)

    if args.json:
        print(
            json.dumps(
                {
                    "kb": args.kb_name,
                    "mode": args.mode,
                    "k": args.k,
                    "overall": report["overall"],
                    "by_category": report["by_category"],
                    "cases": results if args.verbose else None,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
    else:
        overall = report["overall"]
        empty = sum(1 for row in results if not row["predicted"])
        print(
            f"kb={args.kb_name} docs={len(documents)} mode={args.mode} k={args.k} "
            f"min_sim={args.min_similarity if args.min_similarity is not None else 'settings'}"
        )
        print(
            "overall: "
            f"pass={overall['passed']}/{overall['cases']} "
            f"({(overall['pass_rate'] or 0.0):.1%}) "
            f"recall={_fmt(overall['recall'])} mrr={_fmt(overall['mrr'])} "
            f"anchor={_fmt(overall['anchor_hit_rate'])} "
            f"empty={empty}"
        )
        for name, block in report["by_category"].items():
            print(
                f"  {name:<10} pass={block['passed']}/{block['cases']} "
                f"recall={_fmt(block['recall'])} mrr={_fmt(block['mrr'])}"
            )
        if args.verbose:
            print("\ncases:")
            for row in results:
                mark = "PASS" if row["passed"] else "FAIL"
                predicted = (
                    ", ".join(
                        f"{item['filename']}#{item['anchor'] or item['page'] or ''}"
                        for item in row["predicted"]
                    )
                    or "-"
                )
                print(f"  [{mark}] {row['id']:<12} {row['query']}\n         -> {predicted}")

    rate = report["overall"]["pass_rate"] or 0.0
    if args.min_pass is not None and rate < args.min_pass:
        print(f"below threshold: {rate:.1%} < {args.min_pass:.1%}", file=sys.stderr)
        return 1
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Score the knowledge retrieval set.")
    parser.add_argument("--seed", action="store_true", help="Seed the corpus into the eval KB.")
    parser.add_argument("--reset", action="store_true", help="Drop and rebuild the eval KB.")
    parser.add_argument("--eval", type=Path, default=DEFAULT_EVAL, help="JSONL case file.")
    parser.add_argument("--corpus", type=Path, default=DEFAULT_CORPUS, help="Passage corpus dir.")
    parser.add_argument("--kb-name", default=DEFAULT_KB_NAME, help="Eval knowledge-base name.")
    parser.add_argument("--home", type=Path, default=None, help="OCTOP_HOME (default: env).")
    parser.add_argument("--user", default=None, help="Actor username (default: first admin).")
    parser.add_argument("--k", type=int, default=8, help="Citations considered for recall.")
    parser.add_argument(
        "--mode",
        default="basic",
        choices=("basic", "advanced"),
        help="advanced enables PageIndex LLM + graph entity seeding.",
    )
    parser.add_argument("--limit", type=int, default=None, help="Score only the first N cases.")
    parser.add_argument(
        "--min-similarity",
        type=float,
        default=None,
        help="Override the base-level cosine floor for this run (settings stay untouched).",
    )
    parser.add_argument(
        "--min-hit-similarity",
        type=float,
        default=None,
        help="Override the per-hit cosine floor for this run (settings stay untouched).",
    )
    parser.add_argument(
        "--min-pass",
        type=float,
        default=None,
        help="Fail (exit 1) when the pass rate is below this value.",
    )
    parser.add_argument("--json", action="store_true", help="Print JSON instead of a table.")
    parser.add_argument(
        "--verbose", action="store_true", help="List every case with its prediction."
    )
    args = parser.parse_args()

    from octop.infra.knowledge.gate import assert_knowledge_usable

    services = _load_services(args.home)
    try:
        assert_knowledge_usable(services.settings_repo.get, services.provider_repo)
    except (RuntimeError, ValueError) as exc:
        print(f"setup problem: {exc}", file=sys.stderr)
        return 2
    actor = _resolve_actor(services, args.user)
    services = _apply_threshold_overrides(services, args)
    if args.seed:
        return seed(services, actor, args)
    return evaluate(services, actor, args)


def _fmt(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.2f}"


if __name__ == "__main__":
    raise SystemExit(main())
