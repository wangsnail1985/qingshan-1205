#!/usr/bin/env bash
# Download an ArtCraft web editor static build into vendor/<app>-web/.
#
# Usage: scripts/fetch-craft-web.sh [--bundle] <app> [version]
#   app       deckcraft | gridcraft | pdfcraft | wordcraft
#   --bundle  additionally pack the result into <app>-web-bundle.tar.gz
#             (for copying to a server's OCTOP_HOME/<app>-web; see
#             docs/部署文档-Ubuntu公网-1216.md)
# Requires internet access (GitHub); run on a connected machine — the offline
# build host cannot reach the release download.
# For WordCraft this delegates to scripts/fetch-wordcraft-web.sh (which also
# seeds the Noto Sans SC CJK font).
set -euo pipefail

BUNDLE=0
APP=""
VERSION=""
for arg in "$@"; do
  case "$arg" in
    --bundle) BUNDLE=1 ;;
    -*) echo "unknown option: $arg" >&2; exit 2 ;;
    *)
      if [ -z "$APP" ]; then APP="$arg"; else VERSION="$arg"; fi
      ;;
  esac
done

if [ -z "$APP" ]; then
  echo "Usage: $0 [--bundle] <wordcraft|deckcraft|gridcraft|pdfcraft> [version]" >&2
  exit 2
fi

REPO_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
if [ "$APP" = "wordcraft" ]; then
  if [ "$BUNDLE" = "1" ]; then
    "$REPO_ROOT/scripts/fetch-wordcraft-web.sh" --bundle ${VERSION:+"$VERSION"}
  else
    "$REPO_ROOT/scripts/fetch-wordcraft-web.sh" ${VERSION:+"$VERSION"}
  fi
  exit 0
fi

case "$APP" in
  deckcraft) DEFAULT_VERSION="0.20.0" ;;
  gridcraft) DEFAULT_VERSION="0.20.0" ;;
  pdfcraft) DEFAULT_VERSION="0.23.2" ;;
  *) echo "unknown app: $APP (expected wordcraft|deckcraft|gridcraft|pdfcraft)" >&2; exit 2 ;;
esac

VERSION="${VERSION:-$DEFAULT_VERSION}"
DEST="$REPO_ROOT/vendor/${APP}-web"
URL="https://github.com/storytold/${APP}/releases/download/v${VERSION}/${APP}-web-${VERSION}.zip"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

echo "Downloading $URL"
curl -fL --retry 3 -o "$TMP/${APP}-web.zip" "$URL"
python3 - "$TMP/${APP}-web.zip" "$DEST" "${APP}-web-${VERSION}/" <<'PY'
import os, shutil, sys, zipfile
archive, dest, prefix = sys.argv[1], sys.argv[2], sys.argv[3]
os.makedirs(dest, exist_ok=True)
with zipfile.ZipFile(archive) as zf:
    for info in zf.infolist():
        name = info.filename
        if not name.startswith(prefix) or name.endswith("/"):
            continue
        rel = name[len(prefix):]
        target = os.path.join(dest, rel.replace("/", os.sep))
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with zf.open(info) as src, open(target, "wb") as out:
            shutil.copyfileobj(src, out)
print("Extracted to", dest)
PY

# DeckCraft's web build has no CJK font; the host injects this Noto Sans SC
# (SIL OFL 1.1) via its `font.add` command after the app reports ready.
if [ "$APP" = "deckcraft" ]; then
  mkdir -p "$DEST/fonts"
  echo "Downloading Noto Sans SC (OFL)"
  curl -fL --retry 3 -o "$DEST/fonts/NotoSansSC-VF.ttf" \
    "https://raw.githubusercontent.com/google/fonts/main/ofl/notosanssc/NotoSansSC%5Bwght%5D.ttf"
  curl -fL --retry 3 -o "$DEST/fonts/OFL.txt" \
    "https://raw.githubusercontent.com/google/fonts/main/ofl/notosanssc/OFL.txt"
fi

if [ "$BUNDLE" = "1" ]; then
  BUNDLE_PATH="$REPO_ROOT/${APP}-web-bundle.tar.gz"
  echo "Packing $BUNDLE_PATH (deploy target: OCTOP_HOME/${APP}-web)"
  tar czf "$BUNDLE_PATH" -C "$DEST" .
  if command -v sha256sum >/dev/null 2>&1; then
    sha256sum "$BUNDLE_PATH"
  else
    shasum -a 256 "$BUNDLE_PATH"
  fi
  echo "Server install: tar xzf ${APP}-web-bundle.tar.gz -C <OCTOP_HOME>/${APP}-web/"
fi
