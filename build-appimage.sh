#!/usr/bin/env bash
# Build a portable PyInstaller bundle and, when appimagetool is available,
# an AppImage. Requires network access on the first run for build tooling.
set -euo pipefail
ROOT="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
PYTHON="${PYTHON:-python3}"
BUILD_VENV="${BUILD_VENV:-$ROOT/.build-venv}"
DIST="$ROOT/dist"
APP_DIR="$DIST/AppDir"
NAME="DistroHopper"

if [ ! -x "$BUILD_VENV/bin/python" ]; then
    echo "==> Creating build environment"
    "$PYTHON" -m venv "$BUILD_VENV"
    "$BUILD_VENV/bin/python" -m pip install --upgrade pip
fi
# PyInstaller needs binutils. When building inside a Flatpak, use the host's
# tools through flatpak-spawn instead of requiring them in the runtime.
HOST_TOOL_DIR="$ROOT/build/host-tools"
mkdir -p "$HOST_TOOL_DIR"
for tool in objdump objcopy readelf strip; do
    if ! command -v "$tool" >/dev/null 2>&1; then
        if command -v flatpak-spawn >/dev/null 2>&1 && \
           flatpak-spawn --host sh -c "command -v $tool" >/dev/null 2>&1; then
            cat > "$HOST_TOOL_DIR/$tool" <<EOF
#!/bin/sh
exec flatpak-spawn --host "$tool" "\$@"
EOF
            chmod +x "$HOST_TOOL_DIR/$tool"
            export PATH="$HOST_TOOL_DIR:$PATH"
        elif [ "$tool" = "objdump" ]; then
            echo "error: PyInstaller needs objdump. Install binutils or run this build inside a Flatpak with host access." >&2
            exit 1
        fi
    fi
done

echo "==> Installing build dependencies"
"$BUILD_VENV/bin/python" -m pip install -q -r "$ROOT/requirements.txt" "pyinstaller>=6.6"

echo "==> Rendering icon"
"$BUILD_VENV/bin/python" "$ROOT/packaging/render_icon.py" "$DIST/distrohopper.png"

echo "==> Running PyInstaller"
rm -rf "$DIST/$NAME" "$DIST/build" "$DIST/AppDir"
cd "$ROOT"
"$BUILD_VENV/bin/pyinstaller" \
    --noconfirm --clean --windowed --onedir \
    --name "$NAME" \
    --icon "$DIST/distrohopper.png" \
    --exclude-module PySide6.QtNetwork \
    --exclude-module PySide6.QtQml \
    --exclude-module PySide6.QtQuick \
    --exclude-module PySide6.QtQuickWidgets \
    --exclude-module PySide6.QtQuickControls2 \
    --exclude-module PySide6.QtPdf \
    --exclude-module PySide6.QtPdfWidgets \
    --exclude-module PySide6.QtSql \
    --exclude-module PySide6.QtTest \
    --exclude-module PySide6.QtXml \
    --exclude-module PySide6.QtConcurrent \
    --exclude-module PySide6.QtPrintSupport \
    --exclude-module PySide6.QtMultimedia \
    --exclude-module PySide6.QtMultimediaWidgets \
    --add-data "$ROOT/distrohopper/data:distrohopper/data" \
    --add-data "$ROOT/distrohopper/assets:distrohopper/assets" \
    --paths "$ROOT" \
    "$ROOT/packaging/entrypoint.py"

# Strip Qt payloads that DistroHopper never loads (virtual keyboard, QML/Quick,
# PDF rendering). This keeps the portable bundle smaller and avoids host-only
# dependencies such as libgssapi_krb5 being pulled in by QtPdf.
QTROOT="$DIST/$NAME/_internal/PySide6/Qt"
if [ -d "$QTROOT" ]; then
    rm -rf "$QTROOT/qml"
    rm -f "$QTROOT"/lib/libQt6Qml*.so.6 \
          "$QTROOT"/lib/libQt6Quick*.so.6 \
          "$QTROOT"/lib/libQt6VirtualKeyboard*.so.6 \
          "$QTROOT"/lib/libQt6Pdf*.so.6
    rm -f "$QTROOT"/plugins/platforminputcontexts/libqtvirtualkeyboardplugin.so \
          "$QTROOT"/plugins/imageformats/libqpdf.so
fi

echo "==> Assembling portable folder"
PORTABLE="$DIST/$NAME-portable"
rm -rf "$PORTABLE"
cp -a "$DIST/$NAME" "$PORTABLE"
touch "$PORTABLE/portable.flag"
cp "$ROOT/packaging/distrohopper.desktop" "$PORTABLE/"
cp "$ROOT/README.md" "$PORTABLE/" 2>/dev/null || true
tar -C "$DIST" -czf "$DIST/$NAME-portable-$(uname -m).tar.gz" "$(basename "$PORTABLE")"

echo "==> Assembling AppDir"
mkdir -p "$APP_DIR/usr/bin" "$APP_DIR/usr/share/applications" \
    "$APP_DIR/usr/share/icons/hicolor/scalable/apps" "$APP_DIR/usr/share/doc/distrohopper"
cp -a "$DIST/$NAME" "$APP_DIR/usr/bin/$NAME"
cp "$ROOT/packaging/distrohopper.desktop" "$APP_DIR/usr/share/applications/distrohopper.desktop"
cp "$ROOT/packaging/distrohopper.desktop" "$APP_DIR/distrohopper.desktop"
cp "$ROOT/distrohopper/assets/icon.svg" "$APP_DIR/usr/share/icons/hicolor/scalable/apps/distrohopper.svg"
cp "$DIST/distrohopper.png" "$APP_DIR/distrohopper.png"
cp "$DIST/distrohopper.png" "$APP_DIR/.DirIcon"
cat > "$APP_DIR/AppRun" <<'EOF'
#!/bin/sh
HERE="$(dirname "$(readlink -f "$0")")"
exec "$HERE/usr/bin/DistroHopper/DistroHopper" "$@"
EOF
chmod +x "$APP_DIR/AppRun"

if command -v appimagetool >/dev/null 2>&1; then
    echo "==> Building AppImage"
    ARCH="$(uname -m)" appimagetool "$APP_DIR" "$DIST/$NAME-$(uname -m).AppImage"
    echo "AppImage: $DIST/$NAME-$(uname -m).AppImage"
else
    echo "appimagetool not found; AppDir is ready at $APP_DIR"
    echo "Install appimagetool (https://github.com/AppImage/AppImageKit) to produce an AppImage."
fi
echo "Portable tarball: $DIST/$NAME-portable-$(uname -m).tar.gz"
echo "Done."
