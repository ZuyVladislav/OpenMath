"""Contract checks for automated GitHub Release workflows (Linux, Python, Windows)."""

from __future__ import annotations

import pathlib
import re

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
WORKFLOWS_DIR = REPO_ROOT / ".github" / "workflows"


def _timeout_minutes(text: str) -> list[int]:
    return [int(m) for m in re.findall(r"timeout-minutes:\s*(\d+)", text)]


def test_release_linux_workflow_contract() -> None:
    txt = (WORKFLOWS_DIR / "release-linux.yml").read_text(encoding="utf-8")
    assert "permissions:\n  contents: write" in txt
    assert "concurrency:" in txt
    assert "cache: pip" in txt
    assert "cache: npm" in txt
    assert "actions/cache@v4" in txt
    timeouts = _timeout_minutes(txt)
    assert timeouts and all(t <= 35 for t in timeouts)

    assert "python -m build --outdir dist/py" in txt
    assert "dist/linux/SHA256SUMS-linux.txt" in txt
    assert "dist/linux/*.deb" in txt
    assert "dist/linux/*.AppImage" in txt
    assert "dist/py/*.whl" in txt
    assert "dist/py/*.tar.gz" in txt
    assert "softprops/action-gh-release@v2" in txt
    assert "startsWith(github.ref, 'refs/tags/v')" in txt


def test_release_desktop_workflow_contract() -> None:
    txt = (WORKFLOWS_DIR / "release-desktop.yml").read_text(encoding="utf-8")
    assert "permissions:\n  contents: write" in txt
    assert "concurrency:" in txt
    assert "cache: pip" in txt
    assert "cache: npm" in txt
    assert "Swatinem/rust-cache@v2" in txt
    timeouts = _timeout_minutes(txt)
    assert timeouts and all(t <= 35 for t in timeouts)

    web_build_idx = txt.index("Build web frontend bundle")
    pyi_idx = txt.index("Build standalone openmath-backend sidecar (PyInstaller)")
    nsis_idx = txt.index("Build Windows NSIS installer (OpenMath-Setup-x64.exe)")
    sha_idx = txt.index("Generate SHA256SUMS.txt")
    assert web_build_idx < pyi_idx < nsis_idx < sha_idx
    assert '--add-data "web/dist;web/dist"' in txt
    assert '--add-data "schemas;schemas"' in txt
    assert "--collect-submodules uvicorn" in txt
    assert "--collect-submodules cryptography" in txt
    assert "--hidden-import websockets" in txt
    assert "--hidden-import PIL.Image" in txt
    assert "makensis" in txt
    assert "packaging/windows/openmath_installer.nsi" in txt
    assert "OpenMath-Setup-x64.exe" in txt
    assert "OpenMath-Windows-x64.zip" in txt
    assert "SHA256SUMS.txt" in txt
    assert "softprops/action-gh-release@v2" in txt
    assert "startsWith(github.ref, 'refs/tags/v')" in txt


def test_release_workflows_valid_yaml() -> None:
    import yaml

    for name in ("release-linux.yml", "release-desktop.yml"):
        parsed = yaml.safe_load((WORKFLOWS_DIR / name).read_text(encoding="utf-8"))
        assert isinstance(parsed, dict)
        assert "jobs" in parsed and parsed["jobs"]
        assert parsed.get("permissions", {}).get("contents") == "write"
