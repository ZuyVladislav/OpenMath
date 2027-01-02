#!/usr/bin/env bash
set -euo pipefail

# Build standalone Linux packages (.deb and .AppImage) for OpenMath
# Target distributions: Astra Linux 1.7/1.8, RED OS 7.3/8, Ubuntu 20.04+, Debian 11+
# Runtime requirement: ZERO system Python required (bundled via PyInstaller --onedir).

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"

SKIP_WEB=0
SKIP_DEB=0
SKIP_APPIMAGE=0
ALLOW_NO_APPIMAGETOOL=0
OUT_DIR="${REPO_ROOT}/dist/linux"
PYTHON_BIN="${PYTHON_BIN:-python3}"
VERSION=""

usage() {
  cat <<'EOF'
Usage: build_linux_bundle.sh [options]

Options:
  --skip-web                Skip `npm ci && npm run build` (expects web/dist already built)
  --skip-deb                Skip .deb package creation
  --skip-appimage           Skip .AppImage creation
  --allow-no-appimagetool   Warn instead of failing if appimagetool is unavailable
  --out-dir <dir>           Output directory for release artifacts (default: dist/linux)
  --python <path>           Python interpreter with openmath & pyinstaller installed
  --version <ver>           Override package version (default: parsed from pyproject.toml)
  -h, --help                Show this help
EOF
}

while [ $# -gt 0 ]; do
  case "$1" in
    --skip-web) SKIP_WEB=1; shift ;;
    --skip-deb) SKIP_DEB=1; shift ;;
    --skip-appimage) SKIP_APPIMAGE=1; shift ;;
    --allow-no-appimagetool) ALLOW_NO_APPIMAGETOOL=1; shift ;;
    --out-dir) OUT_DIR="$2"; shift 2 ;;
    --python) PYTHON_BIN="$2"; shift 2 ;;
    --version) VERSION="$2"; shift 2 ;;
    -h|--help) usage; exit 0 ;;
    *) echo "Unknown option: $1" >&2; usage; exit 2 ;;
  esac
done

if [ -z "${VERSION}" ]; then
  VERSION="$(sed -n 's/^version = "\([^"]*\)"/\1/p' "${REPO_ROOT}/pyproject.toml" | head -n 1)"
  VERSION="${VERSION:-0.9.9}"
fi

UNAME_ARCH="$(uname -m)"
case "${UNAME_ARCH}" in
  x86_64|amd64)
    DEB_ARCH="amd64"
    APPIMAGE_ARCH="x86_64"
    ;;
  aarch64|arm64)
    DEB_ARCH="arm64"
    APPIMAGE_ARCH="aarch64"
    ;;
  *)
    DEB_ARCH="${UNAME_ARCH}"
    APPIMAGE_ARCH="${UNAME_ARCH}"
    ;;
esac

echo "==> Building OpenMath ${VERSION} for Linux (${APPIMAGE_ARCH} / deb:${DEB_ARCH})"

# 1. Build Web UI bundle if needed
if [ "${SKIP_WEB}" -eq 0 ]; then
  echo "==> Building Web 2D WYSIWYG frontend (web/dist)"
  (
    cd "${REPO_ROOT}/web"
    npm ci --no-audit --no-fund
    npm run build
  )
fi

if [ ! -f "${REPO_ROOT}/web/dist/index.html" ]; then
  echo "Error: ${REPO_ROOT}/web/dist/index.html is missing. Build web frontend first or omit --skip-web." >&2
  exit 1
fi

# 2. Build standalone PyInstaller onedir backend (zero Python required at runtime)
BUILD_ROOT="${REPO_ROOT}/build/linux-bundle"
PYI_DIST="${BUILD_ROOT}/pyinstaller-dist"
PYI_WORK="${BUILD_ROOT}/pyinstaller-work"
rm -rf "${BUILD_ROOT}"
mkdir -p "${BUILD_ROOT}" "${OUT_DIR}"

EXTRA_PYI_ARGS=()
for rust_mod in openmath_excel openmath_fem openmath_units openmath_cas openmath_num; do
  if "${PYTHON_BIN}" -c "import ${rust_mod}" >/dev/null 2>&1; then
    echo "==> Including native ${rust_mod} Rust extension in bundle"
    EXTRA_PYI_ARGS+=(--collect-all "${rust_mod}")
  fi
done

echo "==> Freezing standalone openmath-backend with PyInstaller (--onedir)"
"${PYTHON_BIN}" -m PyInstaller \
  --noconfirm \
  --clean \
  --onedir \
  --name openmath-backend \
  --distpath "${PYI_DIST}" \
  --workpath "${PYI_WORK}" \
  --specpath "${BUILD_ROOT}" \
  --paths "${REPO_ROOT}" \
  --exclude-module pytest \
  --exclude-module _pytest \
  --exclude-module pygments \
  --exclude-module iniconfig \
  --exclude-module pluggy \
  --exclude-module playwright \
  --exclude-module mypy \
  --exclude-module ruff \
  --collect-submodules openmath \
  "${EXTRA_PYI_ARGS[@]}" \
  --collect-submodules uvicorn \
  --collect-submodules cryptography \
  --hidden-import websockets \
  --hidden-import _cffi_backend \
  --hidden-import multipart \
  --hidden-import python_multipart \
  --hidden-import PIL.Image \
  --hidden-import PIL.ImageDraw \
  --hidden-import PIL.ImageFont \
  --add-data "${REPO_ROOT}/examples:examples" \
  --add-data "${REPO_ROOT}/schemas:schemas" \
  --add-data "${REPO_ROOT}/web/dist:web/dist" \
  --add-data "${REPO_ROOT}/openmath/mcdx/xsd:openmath/mcdx/xsd" \
  --collect-all pint \
  --collect-all latex2mathml \
  "${SCRIPT_DIR}/linux_backend_entry.py"

BACKEND_DIR="${PYI_DIST}/openmath-backend"
if [ ! -x "${BACKEND_DIR}/openmath-backend" ]; then
  echo "Error: PyInstaller did not produce ${BACKEND_DIR}/openmath-backend" >&2
  exit 1
fi
# Strip pip/maturin local build machine file:/// paths from bundled *.dist-info directories
find "${BACKEND_DIR}" -name "direct_url.json" -type f -delete || true
find "${BACKEND_DIR}" -path "*.dist-info/sboms" -type d -exec rm -rf {} + || true

# Verify bundled assets inside PyInstaller output (_internal or root depending on PyInstaller version)
ASSET_ROOT="${BACKEND_DIR}"
if [ -d "${BACKEND_DIR}/_internal" ]; then
  ASSET_ROOT="${BACKEND_DIR}/_internal"
fi
for required_asset in "examples" "schemas/omath.schema.json" "web/dist/index.html" "openmath/mcdx/xsd"; do
  if [ ! -e "${ASSET_ROOT}/${required_asset}" ]; then
    echo "Error: Required bundled asset missing: ${ASSET_ROOT}/${required_asset}" >&2
    exit 1
  fi
done
echo "==> Verified bundled assets in ${ASSET_ROOT}"

ICON_SRC="${REPO_ROOT}/desktop/src-tauri/icons/icon.png"

# 3. Package .deb (Astra Linux, Ubuntu, Debian — zero Python dependency)
if [ "${SKIP_DEB}" -eq 0 ]; then
  if ! command -v dpkg-deb >/dev/null 2>&1; then
    echo "Error: dpkg-deb is required to build .deb packages." >&2
    exit 1
  fi

  echo "==> Packaging .deb archive"
  DEB_STAGE="${BUILD_ROOT}/deb-root"
  mkdir -p \
    "${DEB_STAGE}/DEBIAN" \
    "${DEB_STAGE}/opt/openmath" \
    "${DEB_STAGE}/usr/bin" \
    "${DEB_STAGE}/usr/share/applications" \
    "${DEB_STAGE}/usr/share/mime/packages" \
    "${DEB_STAGE}/usr/share/icons/hicolor/256x256/apps" \
    "${DEB_STAGE}/usr/share/doc/openmath"

  cp -a "${BACKEND_DIR}" "${DEB_STAGE}/opt/openmath/openmath-backend"
  install -m 0755 "${SCRIPT_DIR}/openmath-launcher.sh" "${DEB_STAGE}/usr/bin/openmath"
  ln -sf "openmath" "${DEB_STAGE}/usr/bin/openmath-desktop"
  install -m 0644 "${SCRIPT_DIR}/openmath.desktop" "${DEB_STAGE}/usr/share/applications/openmath.desktop"
  install -m 0644 "${SCRIPT_DIR}/openmath-mime.xml" "${DEB_STAGE}/usr/share/mime/packages/openmath.xml"
  if [ -f "${ICON_SRC}" ]; then
    install -m 0644 "${ICON_SRC}" "${DEB_STAGE}/usr/share/icons/hicolor/256x256/apps/openmath.png"
  fi
  install -m 0644 "${REPO_ROOT}/LICENSE" "${DEB_STAGE}/usr/share/doc/openmath/copyright"

  INSTALLED_SIZE_KB="$(du -sk "${DEB_STAGE}/opt" "${DEB_STAGE}/usr" | awk '{s+=$1} END {print s}')"

  cat > "${DEB_STAGE}/DEBIAN/control" <<EOF
Package: openmath
Version: ${VERSION}
Section: science
Priority: optional
Architecture: ${DEB_ARCH}
Installed-Size: ${INSTALLED_SIZE_KB}
Maintainer: Vladislav Zyuzin <vlados9597@mail.ru>
Homepage: https://github.com/ZuyVladislav/OpenMath
Depends: libc6
Recommends: fonts-dejavu-core, xdg-utils, shared-mime-info
Description: OpenMath engineering calculation notebook (.mcdx compatible)
 Standalone open-source engineering calculation notebook compatible with
 PTC Mathcad Prime (.mcdx), with physical units, 2D WYSIWYG canvas,
 DOCX (OMML) and PDF export, batch variant engine, and parametric CAD bridges.
 Bundles a self-contained runtime requiring no system Python installation.
EOF

  cat > "${DEB_STAGE}/DEBIAN/postinst" <<'EOF'
#!/bin/sh
set -e
if command -v update-mime-database >/dev/null 2>&1; then
  update-mime-database /usr/share/mime >/dev/null 2>&1 || true
fi
if command -v update-desktop-database >/dev/null 2>&1; then
  update-desktop-database /usr/share/applications >/dev/null 2>&1 || true
fi
exit 0
EOF
  chmod 0755 "${DEB_STAGE}/DEBIAN/postinst"

  cat > "${DEB_STAGE}/DEBIAN/postrm" <<'EOF'
#!/bin/sh
set -e
if command -v update-mime-database >/dev/null 2>&1; then
  update-mime-database /usr/share/mime >/dev/null 2>&1 || true
fi
if command -v update-desktop-database >/dev/null 2>&1; then
  update-desktop-database /usr/share/applications >/dev/null 2>&1 || true
fi
exit 0
EOF
  chmod 0755 "${DEB_STAGE}/DEBIAN/postrm"

  DEB_OUT="${OUT_DIR}/openmath_${VERSION}_${DEB_ARCH}.deb"
  if dpkg-deb --help 2>&1 | grep -q -- "--root-owner-group"; then
    dpkg-deb --build --root-owner-group "${DEB_STAGE}" "${DEB_OUT}"
  else
    dpkg-deb --build "${DEB_STAGE}" "${DEB_OUT}"
  fi
  echo "==> Created ${DEB_OUT}"
fi

# 4. Package portable .AppImage (Astra Linux, RED OS, Ubuntu — zero install & zero Python)
if [ "${SKIP_APPIMAGE}" -eq 0 ]; then
  echo "==> Preparing AppDir for .AppImage"
  APPDIR="${BUILD_ROOT}/OpenMath.AppDir"
  mkdir -p \
    "${APPDIR}/usr/bin" \
    "${APPDIR}/usr/lib/openmath" \
    "${APPDIR}/usr/share/applications" \
    "${APPDIR}/usr/share/mime/packages" \
    "${APPDIR}/usr/share/icons/hicolor/256x256/apps"

  cp -a "${BACKEND_DIR}" "${APPDIR}/usr/lib/openmath/openmath-backend"
  install -m 0755 "${SCRIPT_DIR}/openmath-launcher.sh" "${APPDIR}/AppRun"
  install -m 0755 "${SCRIPT_DIR}/openmath-launcher.sh" "${APPDIR}/usr/bin/openmath"
  ln -sf "openmath" "${APPDIR}/usr/bin/openmath-desktop"
  install -m 0644 "${SCRIPT_DIR}/openmath.desktop" "${APPDIR}/openmath.desktop"
  install -m 0644 "${SCRIPT_DIR}/openmath.desktop" "${APPDIR}/usr/share/applications/openmath.desktop"
  install -m 0644 "${SCRIPT_DIR}/openmath-mime.xml" "${APPDIR}/usr/share/mime/packages/openmath.xml"
  if [ -f "${ICON_SRC}" ]; then
    install -m 0644 "${ICON_SRC}" "${APPDIR}/openmath.png"
    install -m 0644 "${ICON_SRC}" "${APPDIR}/.DirIcon"
    install -m 0644 "${ICON_SRC}" "${APPDIR}/usr/share/icons/hicolor/256x256/apps/openmath.png"
  fi

  APPIMAGETOOL_BIN="${APPIMAGETOOL:-}"
  if [ -z "${APPIMAGETOOL_BIN}" ] && command -v appimagetool >/dev/null 2>&1; then
    APPIMAGETOOL_BIN="$(command -v appimagetool)"
  fi

  APPIMAGE_OUT="${OUT_DIR}/OpenMath-${VERSION}-${APPIMAGE_ARCH}.AppImage"
  if [ -n "${APPIMAGETOOL_BIN}" ] && [ -x "${APPIMAGETOOL_BIN}" ]; then
    echo "==> Packing AppImage with ${APPIMAGETOOL_BIN}"
    ARCH="${APPIMAGE_ARCH}" APPIMAGE_EXTRACT_AND_RUN=1 \
      "${APPIMAGETOOL_BIN}" --no-appstream "${APPDIR}" "${APPIMAGE_OUT}"
    chmod 0755 "${APPIMAGE_OUT}"
    echo "==> Created ${APPIMAGE_OUT}"
  elif [ "${ALLOW_NO_APPIMAGETOOL}" -eq 1 ]; then
    echo "Warning: appimagetool not found; skipping .AppImage packing." >&2
  else
    echo "Error: appimagetool not found in PATH or APPIMAGETOOL env var." >&2
    exit 1
  fi
fi

# 5. Write SHA256SUMS.txt
(
  cd "${OUT_DIR}"
  rm -f SHA256SUMS.txt
  shopt -s nullglob
  ARTIFACTS=(*.deb *.AppImage)
  if [ "${#ARTIFACTS[@]}" -gt 0 ]; then
    sha256sum "${ARTIFACTS[@]}" > SHA256SUMS.txt
    cat SHA256SUMS.txt
  fi
)

echo "==> Linux standalone packaging complete: ${OUT_DIR}"
