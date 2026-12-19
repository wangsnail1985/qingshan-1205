"""Serve the bundled WordCraft web editor static site (test-office branch).

The site is a plain static WASM app from the WordCraft release
(``wordcraft-web-<version>.zip``). It must be served from the same origin as
the dashboard so ``?host=parent`` postMessage embedding works.
"""

from __future__ import annotations

import mimetypes
import os
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, RedirectResponse

from octop.infra.utils.paths import PathLayout

router = APIRouter()

_MEDIA_TYPES = {
    ".wasm": "application/wasm",
    ".js": "text/javascript; charset=utf-8",
    ".mjs": "text/javascript; charset=utf-8",
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".ico": "image/x-icon",
    ".json": "application/json",
}
_IMMUTABLE_SUFFIXES = {".wasm", ".js", ".mjs"}


def wordcraft_web_dir() -> Path | None:
    """Locate the extracted WordCraft web build.

    Order: ``OCTOP_WORDCRAFT_WEB_DIR`` → ``{OCTOP_HOME}/wordcraft-web`` →
    the repository checkout's ``vendor/wordcraft-web`` (run
    ``scripts/fetch-wordcraft-web.sh`` to populate it).
    """
    candidates: list[Path] = []
    env = os.environ.get("OCTOP_WORDCRAFT_WEB_DIR", "").strip()
    if env:
        candidates.append(Path(env).expanduser())
    candidates.append(PathLayout.from_env().root / "wordcraft-web")
    candidates.append(Path(__file__).resolve().parents[4] / "vendor" / "wordcraft-web")
    for candidate in candidates:
        if (candidate / "index.html").is_file():
            return candidate
    return None


def _serve(candidate: Path, root: Path) -> FileResponse:
    try:
        resolved = candidate.resolve()
        resolved.relative_to(root.resolve())
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="Not Found") from exc
    if not resolved.is_file():
        raise HTTPException(status_code=404, detail="Not Found")
    media_type = (
        _MEDIA_TYPES.get(resolved.suffix.lower())
        or mimetypes.guess_type(resolved.name)[0]
        or "application/octet-stream"
    )
    response = FileResponse(resolved, media_type=media_type)
    if resolved.suffix.lower() in _IMMUTABLE_SUFFIXES:
        response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
    elif resolved.name == "index.html":
        response.headers["Cache-Control"] = "no-cache"
    return response


@router.get("/wordcraft", include_in_schema=False)
async def wordcraft_root_redirect(request: Request) -> RedirectResponse:
    target = request.url.path.rstrip("/") + "/"
    if request.url.query:
        target = f"{target}?{request.url.query}"
    return RedirectResponse(target, status_code=307)


@router.get("/wordcraft/{file_path:path}", include_in_schema=False)
async def wordcraft_static(file_path: str) -> FileResponse:
    root = wordcraft_web_dir()
    if root is None:
        raise HTTPException(
            status_code=404,
            detail=(
                "WordCraft web build is not installed. Run "
                "scripts/fetch-wordcraft-web.sh on an internet-connected machine "
                "and place the wordcraft-web directory under OCTOP_HOME "
                "(wordcraft-web/), then restart the service."
            ),
        )
    relative = file_path.lstrip("/")
    if not relative or relative.endswith("/"):
        relative = f"{relative}index.html"
    raw = Path(relative)
    if raw.is_absolute() or ".." in raw.parts:
        raise HTTPException(status_code=404, detail="Not Found")
    return _serve(root / Path(*raw.parts), root)
