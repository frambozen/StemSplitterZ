#!/bin/bash
# Is the yt-dlp the app ships still downloading from YouTube, and is there a newer one that does?
# The app never updates yt-dlp itself: a new yt-dlp is tried here first, then pinned in helper/requirements.txt
# and shipped with a release.
#   bash packaging/check-yt-dlp.sh            with install.sh's Python
#   PY=/path/to/python3 bash packaging/check-yt-dlp.sh [URL]
# Exits 1 when the pinned yt-dlp no longer downloads, so a release with a newer one is needed.
set -uo pipefail
HERE="$(cd "$(dirname "$0")/.." && pwd)"
PY="${PY:-$HOME/Library/Application Support/StemSplitterZ/venv/bin/python}"
URL="${1:-https://www.youtube.com/watch?v=jNQXAC9IVRw}"   # "Me at the zoo", 19 seconds
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

PINNED="$(grep -o '^yt-dlp==[0-9.]*' "$HERE/helper/requirements.txt" | cut -d= -f3)"
LATEST="$(curl -fsSL https://pypi.org/pypi/yt-dlp/json | "$PY" -c "import json,sys; print(json.load(sys.stdin)['info']['version'])")"
[ -n "$PINNED" ] || { echo "No yt-dlp==VERSION in helper/requirements.txt"; exit 2; }
[ -n "$LATEST" ] || { echo "Could not ask PyPI for the latest yt-dlp"; exit 2; }

# Downloads URL with the app's own download code and this yt-dlp version; prints why it failed, if it did.
try() {
  local where="$WORK/$1"
  "$PY" -m pip install --quiet --disable-pip-version-check --no-deps --target "$where/lib" "yt-dlp==$1" || return 2
  mkdir -p "$where/out"
  PYTHONPATH="$where/lib:$HERE/helper" "$PY" -c '
import sys
from stemsplitterz import audio, ytdlp
path = ytdlp.download(sys.argv[1], sys.argv[2])
print(f"     {path.name}: {len(audio.load(path)[0]) / 44100:.0f} s of audio")' "$URL" "$where/out" 2>&1 | tail -3
}

echo "yt-dlp in the app: $PINNED; latest: $LATEST"
echo "1. $PINNED"
OUT="$(try "$PINNED")"; OK=$?
echo "$OUT"
if grep -q "confirm you.re not a bot" <<<"$OUT"; then
  echo "YouTube refuses this machine (it does that to some cloud machines): run this on your own Mac instead."
  exit 0
fi
if [ "$LATEST" != "$PINNED" ]; then
  echo "2. $LATEST"
  NEW="$(try "$LATEST")"; NEW_OK=$?
  echo "$NEW"
  if [ $NEW_OK -eq 0 ]; then
    echo "yt-dlp $LATEST works: put yt-dlp==$LATEST in helper/requirements.txt for the next release."
    [ -n "${GITHUB_ACTIONS:-}" ] && echo "::warning::yt-dlp $LATEST works; the app has $PINNED"
  else
    echo "yt-dlp $LATEST does not work here: keep $PINNED."
  fi
fi
if [ $OK -ne 0 ]; then
  echo "yt-dlp $PINNED no longer downloads from YouTube: the app needs a release with a newer one."
  exit 1
fi
echo "yt-dlp $PINNED still downloads from YouTube."
