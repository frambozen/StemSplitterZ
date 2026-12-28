#!/bin/bash
# Builds StemSplitterZ.app on this Mac and installs it for the current user.
#   bash install.sh          everything (first time): checks what this Mac has, offers to install what is
#                            missing, then the splitting engine, the model and the app
#   bash install.sh app      only rebuild the app, after changing its code
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
SUPPORT="$HOME/Library/Application Support/StemSplitterZ"
VENV="$SUPPORT/venv"
APP="$HOME/Applications/StemSplitterZ.app"
LOG="$SUPPORT/install.log"

die() { printf '\nError: %s\n' "$1" >&2; exit 1; }
note() { printf '     %s\n' "$1"; }
# Yes only when someone is at the keyboard and says so; a script piping this gets the commands to run instead.
ask() {
  [ -t 0 ] || return 1
  local answer
  read -r -p "     $1 [y/N] " answer
  [[ "$answer" =~ ^[Yy] ]]
}

# ---- 0. This Mac ---------------------------------------------------------------------------------------
[ "$(uname -s)" = Darwin ] || die "StemSplitterZ installs on macOS only."
MACOS="$(sw_vers -productVersion)"
[ "${MACOS%%.*}" -ge 14 ] || die "StemSplitterZ needs macOS 14 or later; this Mac has $MACOS. Update it in System Settings › General › Software Update."

# A Terminal running under Rosetta reports x86_64 on Apple silicon; ask the hardware.
if [ "$(sysctl -in hw.optional.arm64 || true)" = 1 ]; then
  CHIP=arm64; RUN=(arch -arm64); PYTHONS="3.12 3.13 3.11 3.10"
else
  CHIP=x86_64; RUN=(arch -x86_64); PYTHONS="3.12 3.11 3.10"   # last PyTorch for Intel Macs
fi
BREW="$(command -v brew || true)"
for b in /opt/homebrew/bin/brew /usr/local/bin/brew; do
  if [ -z "$BREW" ] && [ -x "$b" ]; then BREW="$b"; fi   # installed but not on this Terminal's PATH yet
done

echo "0/4  Checking this Mac (macOS $MACOS, $CHIP)"
if ! xcrun --find swift >/dev/null 2>&1; then
  note "Apple's developer tools are missing: they build the app."
  if ask "Open Apple's installer for them now?"; then
    xcode-select --install 2>/dev/null || true
    die "Finish Apple's installer (it opens in a window and takes a few minutes), then run 'bash install.sh' again."
  fi
  die "Install Apple's developer tools with 'xcode-select --install' (or install Xcode from the App Store), then run this again."
fi
SWIFT="$(xcrun swift --version 2>/dev/null | grep -o 'Swift version [0-9.]*' | head -1)"
note "Developer tools: ${SWIFT:-found}"

if [ "${1:-}" != app ]; then
  FREE_GB=$(df -g "$HOME" | awk 'NR==2 {print $4}')
  if [ "${FREE_GB:-0}" -lt 3 ]; then
    note "Only ${FREE_GB} GB free; the engine and model need about 3 GB, and each song a few hundred MB."
    ask "Go on anyway?" || die "Free some space, then run this again."
  fi

  # Python 3.12 (3.10-3.13 also work), for the splitting engine.
  find_python() {
    PY=""
    for v in $PYTHONS; do
      for p in "$(command -v "python$v" || true)" "/opt/homebrew/bin/python$v" "/usr/local/bin/python$v" \
               "/Library/Frameworks/Python.framework/Versions/$v/bin/python$v"; do
        if [ -x "$p" ] && "${RUN[@]}" "$p" -c "import platform,sys; sys.exit(platform.machine()!='$CHIP')" 2>/dev/null; then
          PY="$p"; return 0
        fi
      done
    done
    return 1
  }
  if ! find_python && ! command -v uv >/dev/null; then
    note "Python 3.12 is missing: it runs the splitting engine."
    if [ -n "$BREW" ] && ask "Install it with Homebrew ('brew install python@3.12')?"; then
      "$BREW" install python@3.12
      find_python || die "Python 3.12 was installed but not found. Open a new Terminal window and run this again."
    elif [ -n "$BREW" ]; then
      die "Install Python with 'brew install python@3.12', then run this again."
    else
      die "Install Python 3.12 from https://www.python.org/downloads/macos/ (or install Homebrew from https://brew.sh and run 'brew install python@3.12'), then run this again."
    fi
  fi
  note "Python: ${PY:-uv will fetch 3.12}"

  # ffmpeg is only for songs from a URL.
  if command -v ffmpeg >/dev/null || [ -x /opt/homebrew/bin/ffmpeg ] || [ -x /usr/local/bin/ffmpeg ]; then
    note "ffmpeg: found (songs from a URL work)"
  elif [ -n "$BREW" ] && ask "ffmpeg is missing; it is only needed to add songs from a URL. Install it with Homebrew?"; then
    "$BREW" install ffmpeg
  else
    note "ffmpeg: missing. Files work without it; for songs from a URL, run 'brew install ffmpeg' later."
  fi

  echo "1/4  Python environment"
  mkdir -p "$SUPPORT"
  rm -rf "$VENV"
  if [ -n "$PY" ]; then
    "${RUN[@]}" "$PY" -m venv "$VENV"
  else
    if [ "$CHIP" = arm64 ]; then ARCH=aarch64; else ARCH=x86_64; fi
    uv venv --seed --python "cpython-3.12-macos-$ARCH" "$VENV"
  fi

  echo "2/4  Separation engine (a few minutes the first time)"
  "${RUN[@]}" "$VENV/bin/python" -m pip install --quiet --disable-pip-version-check -r "$HERE/helper/requirements.txt" \
    || die "The engine's packages did not install; the lines above say why (often the network). Run this again to retry."

  echo "3/4  Model htdemucs_6s (downloaded once)"
  (cd "$HERE/helper" && "${RUN[@]}" "$VENV/bin/python" -m stemsplitterz fetch-model) \
    || die "The model did not download; check the network and run this again."
fi
[ -x "$VENV/bin/python" ] || die "The splitting engine is not installed yet. Run 'bash install.sh' without 'app' first."

echo "4/4  StemSplitterZ.app"
cd "$HERE"
mkdir -p "$SUPPORT"
if ! "${RUN[@]}" xcrun swift build -c release >"$LOG" 2>&1; then
  printf '\nThe app did not build. What the compiler said:\n\n' >&2
  grep -E "error:" "$LOG" | sort -u | head -20 >&2 || tail -20 "$LOG" >&2
  printf '\nmacOS %s, %s, %s\n' "$MACOS" "$CHIP" "${SWIFT:-Swift unknown}" >&2
  xcodebuild -version 2>/dev/null | head -1 >&2 || echo "Xcode: not installed (Command Line Tools only)" >&2
  die "The full output is in '$LOG'. Older developer tools are the usual cause: update them in System Settings › General › Software Update (or install the latest Xcode), then run 'bash install.sh app'. If it still fails, send the lines above."
fi
BUILT="$("${RUN[@]}" xcrun swift build -c release --show-bin-path)/StemSplitterZ"
[ -x "$BUILT" ] || die "The build finished without an app."

NEW="$HOME/Applications/.StemSplitterZ-new.app"
mkdir -p "$HOME/Applications"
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
