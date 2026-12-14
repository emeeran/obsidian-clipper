#!/usr/bin/env bash
#
# Build a small .deb for Obsidian Clipper.
#
# The app has no required Python dependencies (stdlib only), so the bundle is
# just the pure-Python package plus a /usr/bin/obsidian-clipper wrapper —
# "Architecture: all" is accurate (nothing compiled is shipped).
#
# System capture tools (xclip, flameshot, tesseract-ocr, …) and the optional
# Pillow extra (python3-pil) are declared as Recommends and pulled by apt.
# The only hard runtime requirement is the system python3 (>= 3.11).
#
# Usage:
#   scripts/build-deb.sh            # builds dist/obsidian-clipper_<ver>_all.deb
#
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

# --- metadata ---------------------------------------------------------------
VERSION="$(grep -E '^__version__' obsidian_clipper/_version.py | sed -E 's/.*"([^"]+)".*/\1/')"
MAINTAINER_NAME="$(git config user.name || echo 'Meeran E Mandhini')"
MAINTAINER_EMAIL="$(git config user.email || echo 'noreply@example.com')"
PKG="obsidian-clipper"
LIBDIR="/usr/share/${PKG}/lib"

if [[ -z "${VERSION}" ]]; then
  echo "ERROR: could not read version from obsidian_clipper/_version.py" >&2
  exit 1
fi

echo "▸ Building ${PKG} v${VERSION} (maintainer: ${MAINTAINER_NAME} <${MAINTAINER_EMAIL}>)"

# --- clean ------------------------------------------------------------------
# Start from nothing: stale build trees or egg-info can leak old modules into
# the package, and older .debs in dist/ are easy to install by mistake.
echo "▸ Cleaning previous build output…"
rm -rf "$ROOT/build" "$ROOT"/*.egg-info
rm -f "$ROOT/dist/${PKG}"_*.deb

# --- staging ----------------------------------------------------------------
STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT
LIB="$STAGE${LIBDIR}"
mkdir -p "$LIB" "$STAGE/DEBIAN" "$STAGE/usr/bin"

echo "▸ Installing the app into the lib dir…"
uv pip install --target "$LIB" --quiet --no-cache-dir --no-deps .
# Bytecode is not shipped: it is specific to the builder's Python version.
# postinst compiles it with the target system's python3 instead.
find "$LIB" -type d -name '__pycache__' -prune -exec rm -rf {} +
rm -rf "$LIB/bin" "$LIB/.lock"  # uv install leftovers

# --- browser extension ----------------------------------------------------------
# Stable path for chrome://extensions → "Load unpacked".
ln -s lib/obsidian_clipper/chrome_extension "$STAGE/usr/share/${PKG}/chrome-extension"
# Register the native messaging host system-wide (Google Chrome + Chromium).
HOST_JSON="$(PYTHONPATH="$LIB" python3 -c 'import json; from obsidian_clipper.cli.native_host import host_manifest; print(json.dumps(host_manifest("/usr/bin/obsidian-clipper"), indent=2))')"
HOST_NAME="$(PYTHONPATH="$LIB" python3 -c 'from obsidian_clipper.cli.native_host import HOST_NAME; print(HOST_NAME)')"
for dir in etc/opt/chrome/native-messaging-hosts etc/chromium/native-messaging-hosts; do
  mkdir -p "$STAGE/$dir"
  printf '%s\n' "$HOST_JSON" > "$STAGE/$dir/${HOST_NAME}.json"
done
find "$LIB" -type d -name '__pycache__' -prune -exec rm -rf {} +

# --- desktop integration ------------------------------------------------------
# App-grid launcher (with Screenshot / Clipboard / Shortcuts actions) and icons.
# dpkg triggers from desktop-file-utils and hicolor-icon-theme refresh the
# menu and icon caches, so no postinst work is needed.
install -Dm644 packaging/obsidian-clipper.desktop \
  "$STAGE/usr/share/applications/${PKG}.desktop"
for size in 16 48 128; do
  install -Dm644 "obsidian_clipper/chrome_extension/icons/${size}.png" \
    "$STAGE/usr/share/icons/hicolor/${size}x${size}/apps/${PKG}.png"
done
if command -v desktop-file-validate >/dev/null; then
  desktop-file-validate "$STAGE/usr/share/applications/${PKG}.desktop"
fi

# --- wrapper ----------------------------------------------------------------
cat > "$STAGE/usr/bin/${PKG}" <<EOF
#!/bin/sh
# Bundled Obsidian Clipper launcher — execs the module against the bundled lib.
export PYTHONPATH="${LIBDIR}\${PYTHONPATH:+:\$PYTHONPATH}"
exec python3 -m obsidian_clipper "\$@"
EOF
chmod 0755 "$STAGE/usr/bin/${PKG}"

# --- installed-size + control ----------------------------------------------
INSTALLED_KB="$(du -sk "$STAGE/usr" | cut -f1)"

cat > "$STAGE/DEBIAN/control" <<EOF
Package: ${PKG}
Version: ${VERSION}
Architecture: all
Maintainer: ${MAINTAINER_NAME} <${MAINTAINER_EMAIL}>
Installed-Size: ${INSTALLED_KB}
Depends: python3 (>= 3.11)
Recommends: xclip, wl-clipboard, tesseract-ocr, libnotify-bin, xdotool, flameshot, python3-pil
Suggests: grim, slurp, scrot, gnome-screenshot, kde-spectacle, fzf | rofi
Section: utils
Priority: optional
Homepage: https://github.com/emeeran/obsidian-clipper
Description: Capture text, screenshots, and OCR to Obsidian (Local REST API)
 Linux CLI that captures highlighted text, screenshots (with OCR), and
 auto-detected citations (PDF/EPUB/browser) into an Obsidian vault via the
 Local REST API plugin. Pure Python with no Python dependencies; system
 capture tools are installed as recommended dependencies.
EOF

# Byte-compile with the installed python3 for a fast first hotkey press.
cat > "$STAGE/DEBIAN/postinst" <<EOF
#!/bin/sh
set -e
python3 -m compileall -q "${LIBDIR}" >/dev/null 2>&1 || true
EOF
cat > "$STAGE/DEBIAN/prerm" <<EOF
#!/bin/sh
set -e
find "${LIBDIR}" -type d -name __pycache__ -prune -exec rm -rf {} + 2>/dev/null || true
EOF
chmod 0755 "$STAGE/DEBIAN/postinst" "$STAGE/DEBIAN/prerm"

chmod 0755 "$STAGE"
chmod -R go-w "$STAGE"  # no group/world-writable files in /etc or /usr
# Normalize ownership so the deb isn't polluted with the builder's uid:gid.
if [[ "$(id -u)" -eq 0 ]]; then
  chown -R 0:0 "$STAGE"
else
  (command -v fakeroot >/dev/null && fakeroot chown -R 0:0 "$STAGE") || true
fi

# --- build ------------------------------------------------------------------
mkdir -p "$ROOT/dist"
DEB="$ROOT/dist/${PKG}_${VERSION}_all.deb"
rm -f "$DEB"

echo "▸ Packing deb…"
dpkg-deb --build --root-owner-group "$STAGE" "$DEB"

echo
echo "✔ Built: $DEB"
echo "  size: $(du -h "$DEB" | cut -f1)"
echo
echo "Install (auto-pulls recommended capture tools):"
echo "  sudo apt install ./$DEB"
echo "Or without recommends:"
echo "  sudo dpkg -i $DEB && sudo apt-get install -f"
echo
echo "Desktop: 'Obsidian Clipper' is in the app grid (right-click for Screenshot,"
echo "  Clipboard and 'Install Keyboard Shortcuts')."
echo "Browser extension: run 'obsidian-clipper --install-extension' after install"
echo "  (Chrome: Developer mode → Load unpacked → /usr/share/${PKG}/chrome-extension)."
echo "Note: webp/jpeg screenshots use python3-pil (installed via Recommends)."
echo "Note: OCR uses tesseract-ocr (installed via Recommends). Non-English OCR"
echo "needs the matching language pack, e.g.:"
echo "  sudo apt install tesseract-ocr-deu   # German; set OBSIDIAN_OCR_LANGUAGE=deu"
echo "Note: --pick requires fzf or rofi (in Suggests; not auto-installed)."
