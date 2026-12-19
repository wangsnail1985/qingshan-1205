#!/usr/bin/env bash
# Download the WordCraft web editor static build into vendor/wordcraft-web/.
# Usage: scripts/fetch-wordcraft-web.sh [--bundle] [version]
#   --bundle  additionally pack the result into wordcraft-web-bundle.tar.gz
#             (for copying to a server's OCTOP_HOME/wordcraft-web; see
#             docs/WordCraft接入问题清单与优化建议.md §2.6)
# Requires internet access (GitHub); run on a connected machine — the offline
# build host cannot reach the release download.
set -euo pipefail

BUNDLE=0
for arg in "$@"; do
  case "$arg" in
    --bundle) BUNDLE=1 ;;
    -*) echo "unknown option: $arg" >&2; exit 2 ;;
    *) VERSION="${arg}" ;;
  esac
done

VERSION="${VERSION:-0.21.0}"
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

if [ "$BUNDLE" = "1" ]; then
  BUNDLE_PATH="$REPO_ROOT/wordcraft-web-bundle.tar.gz"
  echo "Packing $BUNDLE_PATH (deploy target: OCTOP_HOME/wordcraft-web)"
  tar czf "$BUNDLE_PATH" -C "$DEST" .
  if command -v sha256sum >/dev/null 2>&1; then
    sha256sum "$BUNDLE_PATH"
  else
    shasum -a 256 "$BUNDLE_PATH"
  fi
  echo "Server install: tar xzf wordcraft-web-bundle.tar.gz -C <OCTOP_HOME>/wordcraft-web/"
fi
