#!/usr/bin/env bash
# Download the WordCraft web editor static build into vendor/wordcraft-web/.
# Usage: scripts/fetch-wordcraft-web.sh [version]
set -euo pipefail

VERSION="${1:-0.21.0}"
REPO_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DEST="$REPO_ROOT/vendor/wordcraft-web"
URL="https://github.com/storytold/wordcraft/releases/download/v${VERSION}/wordcraft-web-${VERSION}.zip"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

echo "Downloading $URL"
curl -fL --retry 3 -o "$TMP/wordcraft-web.zip" "$URL"
python3 - "$TMP/wordcraft-web.zip" "$DEST" "wordcraft-web-${VERSION}/" <<'PY'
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

# Noto Sans SC (SIL OFL 1.1): seeded into WordCraft's font store so Chinese text renders.
mkdir -p "$DEST/fonts"
echo "Downloading Noto Sans SC (OFL)"
curl -fL --retry 3 -o "$DEST/fonts/NotoSansSC-VF.ttf" \
  "https://raw.githubusercontent.com/google/fonts/main/ofl/notosanssc/NotoSansSC%5Bwght%5D.ttf"
curl -fL --retry 3 -o "$DEST/fonts/OFL.txt" \
  "https://raw.githubusercontent.com/google/fonts/main/ofl/notosanssc/OFL.txt"
