#!/bin/bash
# Builds StemSplitterZ-<version>-<chip>.dmg: the app with its own Python and splitting engine inside, so it
# runs without install.sh. The models are not inside: the app downloads each one the first time it is
# needed, as it does after install.sh.
#   bash packaging/build-dmg.sh                  for this Mac's chip
#   CHIP=x86_64 bash packaging/build-dmg.sh      for Intel Macs, on an Intel Mac or under Rosetta
# Intel Macs split with PyTorch on the CPU; the High quality model, the kick and lead stems and the tabs
# need Apple silicon, as after install.sh.
set -euo pipefail
HERE="$(cd "$(dirname "$0")/.." && pwd)"
cd "$HERE"
die() { printf '\nError: %s\n' "$1" >&2; exit 1; }
[ "$(uname -s)" = Darwin ] || die "The DMG is built on a Mac."
CHIP="${CHIP:-$(sysctl -in hw.optional.arm64 | grep -q 1 && echo arm64 || echo x86_64)}"
case "$CHIP" in
  arm64)  RUN=(arch -arm64);  PY_ARCH=aarch64; NAME=apple-silicon; ENGINE="demucs_mlx, mlx_audio_separator, onnxruntime" ;;
  x86_64) RUN=(arch -x86_64); PY_ARCH=x86_64;  NAME=intel;         ENGINE="demucs, torch, onnxruntime" ;;
  *) die "CHIP is arm64 or x86_64." ;;
esac

# A standalone Python (python-build-standalone, as uv uses), pinned and checked.
PY_RELEASE=20261215
PY_VERSION=3.12.16
PY_FILE="cpython-$PY_VERSION+$PY_RELEASE-$PY_ARCH-apple-darwin-install_only.tar.gz"
PY_URL="https://github.com/astral-sh/python-build-standalone/releases/download/$PY_RELEASE"

VERSION="$(/usr/libexec/PlistBuddy -c 'Print CFBundleShortVersionString' packaging/Info.plist)"
WORK="$HERE/.build/dmg-$NAME"
ROOT="$WORK/root"
APP="$ROOT/StemSplitterZ.app"
DMG="$HERE/.build/StemSplitterZ-$VERSION-$NAME.dmg"
rm -rf "$WORK"
mkdir -p "$ROOT"

echo "1/5  The app ($NAME)"
"${RUN[@]}" xcrun swift build -c release --arch "$CHIP" --scratch-path "$HERE/.build/$CHIP"
BUILT="$("${RUN[@]}" xcrun swift build -c release --arch "$CHIP" --scratch-path "$HERE/.build/$CHIP" --show-bin-path)/StemSplitterZ"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources/helper/stemsplitterz"
cp "$BUILT" "$APP/Contents/MacOS/StemSplitterZ"
cp packaging/Info.plist "$APP/Contents/Info.plist"
cp packaging/StemSplitterZ.icns "$APP/Contents/Resources/StemSplitterZ.icns"
cp helper/stemsplitterz/*.py "$APP/Contents/Resources/helper/stemsplitterz/"

echo "2/5  Python $PY_VERSION"
curl -fsSL -o "$WORK/$PY_FILE" "$PY_URL/${PY_FILE//+/%2B}"
curl -fsSL "$PY_URL/SHA256SUMS" | grep " $PY_FILE\$" | (cd "$WORK" && shasum -a 256 -c -) >/dev/null \
  || die "The Python download does not match its published checksum."
tar -xzf "$WORK/$PY_FILE" -C "$APP/Contents/Resources"   # unpacks as python/
PY=("${RUN[@]}" "$APP/Contents/Resources/python/bin/python3")

echo "3/5  The splitting engine"
"${PY[@]}" -m pip install --quiet --no-cache-dir --disable-pip-version-check -r helper/requirements.txt
"${PY[@]}" -m pip uninstall --quiet -y pip   # the app never installs anything itself
find "$APP/Contents/Resources/python" -name __pycache__ -type d -prune -exec rm -rf {} +
# The helper starts and answers (no model needed for this).
SSZ_SUPPORT="$WORK/support" PYTHONPATH="$APP/Contents/Resources/helper" "${PY[@]}" -c \
  "import stemsplitterz.helper, $ENGINE, soundfile, soxr, yt_dlp; print('     engine imports fine')"

echo "4/5  Signing (for this build only, not an Apple Developer ID)"
# Every library inside, then the app around them.
find "$APP/Contents/Resources/python" -type f \( -name "*.so" -o -name "*.dylib" -o -perm -u+x \) -print0 |
  while IFS= read -r -d '' f; do
    if file -b "$f" | grep -q Mach-O; then codesign --force --sign - "$f" 2>/dev/null; fi
  done
xattr -cr "$APP"
codesign --force --sign - "$APP"
codesign --verify --strict "$APP"

echo "5/5  $(basename "$DMG")"
ln -s /Applications "$ROOT/Applications"
hdiutil create -quiet -volname "StemSplitterZ $VERSION" -srcfolder "$ROOT" -fs HFS+ -format UDZO -ov "$DMG"
printf '\nDone: %s (%s)\n' "$DMG" "$(du -h "$DMG" | cut -f1)"
