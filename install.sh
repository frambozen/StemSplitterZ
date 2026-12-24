#!/bin/bash
# Builds StemSplitterZ.app on this Mac and installs it for the current user.
#   bash install.sh          everything (first time)
#   bash install.sh app      only rebuild the app, after changing its code
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
SUPPORT="$HOME/Library/Application Support/StemSplitterZ"
VENV="$SUPPORT/venv"
APP="$HOME/Applications/StemSplitterZ.app"

die() { printf '\nError: %s\n' "$1" >&2; exit 1; }
[ "$(uname -s)" = Darwin ] || die "StemSplitterZ installs on macOS only."
[ "$(sw_vers -productVersion | cut -d. -f1)" -ge 14 ] || die "StemSplitterZ needs macOS 14 or later."
xcrun --find swift >/dev/null 2>&1 || die "Apple's developer tools are missing. Run 'xcode-select --install', then run this again."

# A Terminal running under Rosetta reports x86_64 on Apple silicon; ask the hardware.
if [ "$(sysctl -in hw.optional.arm64 || true)" = 1 ]; then
  CHIP=arm64; RUN=(arch -arm64); PYTHONS="3.12 3.13 3.11 3.10"
else
  CHIP=x86_64; RUN=(arch -x86_64); PYTHONS="3.12 3.11 3.10"   # last PyTorch for Intel Macs
fi

if [ "${1:-}" != app ]; then
  echo "1/4  Python environment ($CHIP)"
  PY=""
  for v in $PYTHONS; do
    for p in "$(command -v "python$v" || true)" "/opt/homebrew/bin/python$v" "/usr/local/bin/python$v"; do
      if [ -x "$p" ] && "${RUN[@]}" "$p" -c "import platform,sys; sys.exit(platform.machine()!='$CHIP')" 2>/dev/null; then
        PY="$p"; break 2
      fi
    done
  done
  mkdir -p "$SUPPORT"
  rm -rf "$VENV"
  if [ -n "$PY" ]; then
    "${RUN[@]}" "$PY" -m venv "$VENV"
  elif command -v uv >/dev/null; then
    if [ "$CHIP" = arm64 ]; then ARCH=aarch64; else ARCH=x86_64; fi
    uv venv --seed --python "cpython-3.12-macos-$ARCH" "$VENV"
  else
    die "Python 3.12 was not found. Install it with 'brew install python@3.12' or from python.org, then run this again."
  fi

  echo "2/4  Separation engine"
  "${RUN[@]}" "$VENV/bin/python" -m pip install --quiet --disable-pip-version-check -r "$HERE/helper/requirements.txt"

  echo "3/4  Model htdemucs_6s (downloaded once)"
  (cd "$HERE/helper" && "${RUN[@]}" "$VENV/bin/python" -m stemsplitterz fetch-model)
fi
[ -x "$VENV/bin/python" ] || die "The splitting engine is not installed yet. Run 'bash install.sh' without 'app' first."

echo "4/4  StemSplitterZ.app"
cd "$HERE"
"${RUN[@]}" xcrun swift build -c release
BUILT="$("${RUN[@]}" xcrun swift build -c release --show-bin-path)/StemSplitterZ"
[ -x "$BUILT" ] || die "The build finished without an app."

NEW="$HOME/Applications/.StemSplitterZ-new.app"
rm -rf "$NEW"
mkdir -p "$NEW/Contents/MacOS" "$NEW/Contents/Resources/helper/stemsplitterz"
cp "$BUILT" "$NEW/Contents/MacOS/StemSplitterZ"
cp packaging/Info.plist "$NEW/Contents/Info.plist"
cp packaging/StemSplitterZ.icns "$NEW/Contents/Resources/StemSplitterZ.icns"
cp helper/stemsplitterz/*.py "$NEW/Contents/Resources/helper/stemsplitterz/"
xattr -cr "$NEW" 2>/dev/null || true   # signing refuses Finder leftovers
codesign --force --sign - "$NEW"       # a local signature, not an Apple Developer ID
rm -rf "$APP"
mv "$NEW" "$APP"

printf '\nDone. Open StemSplitterZ from ~/Applications, or run:\n  open "%s"\n' "$APP"
