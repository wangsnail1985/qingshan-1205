"""Serve the bundled ArtCraft web editors (WordCraft / DeckCraft / GridCraft /
PdfCraft) as static WASM sites on the same origin as the dashboard.

Each app is a plain static site from its GitHub release
(``<app>-web-<version>.zip``). They must be served from the same origin as the
dashboard so ``?host=parent`` postMessage embedding works (the host bridge is
shared: ``<app>:ready`` / ``<app>:open`` / ``<app>:save`` / ``<app>:dirty`` /
``<app>:failed``).
"""

from __future__ import annotations

import mimetypes
import os
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, RedirectResponse, Response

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
    ".onnx": "application/octet-stream",
}
_IMMUTABLE_SUFFIXES = {".wasm", ".js", ".mjs"}
_LONG_CACHE_SUFFIXES = {".ttf", ".woff2", ".ico"}

CRAFT_APPS = ("wordcraft", "deckcraft", "gridcraft", "pdfcraft")
_CRAFT_LABELS = {
    "wordcraft": "WordCraft",
    "deckcraft": "DeckCraft",
    "gridcraft": "GridCraft",
    "pdfcraft": "PdfCraft",
}


def craft_web_dir(app: str) -> Path | None:
    """Locate an extracted ArtCraft web build.

    Order: ``OCTOP_<APP>_WEB_DIR`` → ``{OCTOP_HOME}/<app>-web`` → the
    repository checkout's ``vendor/<app>-web`` (run
    ``scripts/fetch-craft-web.sh <app>`` to populate it).
    """
    if app not in CRAFT_APPS:
        return None
    candidates: list[Path] = []
    env = os.environ.get(f"OCTOP_{app.upper()}_WEB_DIR", "").strip()
    if env:
        candidates.append(Path(env).expanduser())
    candidates.append(PathLayout.from_env().root / f"{app}-web")
    candidates.append(
        Path(__file__).resolve().parents[4] / "vendor" / f"{app}-web"
    )
    for candidate in candidates:
        if (candidate / "index.html").is_file():
            return candidate
    return None


def wordcraft_web_dir() -> Path | None:
    """Backward-compatible alias for the WordCraft build directory."""
    return craft_web_dir("wordcraft")


def _serve(candidate: Path, root: Path, *, app: str) -> FileResponse:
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
    suffix = resolved.suffix.lower()
    relative = resolved.relative_to(root.resolve()).as_posix()
    if suffix in _IMMUTABLE_SUFFIXES:
        response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
    elif suffix in _LONG_CACHE_SUFFIXES:
        response.headers["Cache-Control"] = "public, max-age=86400"
    elif resolved.name == "index.html":
        response.headers["Cache-Control"] = "no-cache"
    elif relative.startswith("models/"):
        # OCR models are revalidated (no content hash in their names).
        response.headers["Cache-Control"] = "no-cache"
    if app == "pdfcraft":
        response.headers["Cross-Origin-Opener-Policy"] = "same-origin"
        response.headers["X-Content-Type-Options"] = "nosniff"
    return response


def _missing_detail(app: str) -> str:
    label = _CRAFT_LABELS.get(app, app)
    script = (
        "scripts/fetch-wordcraft-web.sh"
        if app == "wordcraft"
        else f"scripts/fetch-craft-web.sh {app}"
    )
    return (
        f"{label} web build is not installed. Run {script} on an "
        f"internet-connected machine and place the {app}-web directory under "
        f"OCTOP_HOME ({app}-web/), then restart the service."
    )


def _make_root_redirect(app: str):
    async def redirect(request: Request) -> RedirectResponse:
        target = request.url.path.rstrip("/") + "/"
        if request.url.query:
            target = f"{target}?{request.url.query}"
        return RedirectResponse(target, status_code=307)

    redirect.__name__ = f"{app}_root_redirect"
    return redirect


def _make_static(app: str):
    async def static(file_path: str) -> FileResponse:
        root = craft_web_dir(app)
        if root is None:
            raise HTTPException(status_code=404, detail=_missing_detail(app))
        relative = file_path.lstrip("/")
        if not relative or relative.endswith("/"):
            relative = f"{relative}index.html"
        raw = Path(relative)
        if raw.is_absolute() or ".." in raw.parts:
            raise HTTPException(status_code=404, detail="Not Found")
        return _serve(root / Path(*raw.parts), root, app=app)

    static.__name__ = f"{app}_static"
    return static


@router.get("/pdfcraft/blank.pdf", include_in_schema=False)
@router.get("/pdfcraft/未命名.pdf", include_in_schema=False)
async def pdfcraft_blank_pdf() -> Response:
    """A blank A4 PDF used by /office/pdf so PdfCraft opens a new document
    instead of its home/welcome screen."""
    from octop.infra.office.suite import suite_blank

    return Response(
        content=suite_blank("pdf"),
        media_type="application/pdf",
        headers={"Cache-Control": "no-cache"},
    )


for _app in CRAFT_APPS:
    router.add_api_route(
        f"/{_app}",
        _make_root_redirect(_app),
        methods=["GET"],
        include_in_schema=False,
    )
    router.add_api_route(
        f"/{_app}/{{file_path:path}}",
        _make_static(_app),
        methods=["GET"],
        include_in_schema=False,
    )
