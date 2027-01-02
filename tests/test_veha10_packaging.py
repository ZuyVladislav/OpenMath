"""Проверка упаковки OpenMath v0.9.8 (Windows NSIS/WiX + Linux РФ .deb/AppImage)."""

from __future__ import annotations

import json
import pathlib
import tomllib

from lxml import etree

import openmath

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent


def test_version_synchronized_across_all_manifests() -> None:
    expected = "0.9.8"
    assert openmath.__version__ == expected

    pyproj = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert pyproj["project"]["version"] == expected

    web_pkg = json.loads((REPO_ROOT / "web" / "package.json").read_text(encoding="utf-8"))
    assert web_pkg["version"] == expected

    tauri = json.loads((REPO_ROOT / "desktop" / "src-tauri" / "tauri.conf.json").read_text(encoding="utf-8"))
    assert tauri["version"] == expected

    cargo_txt = (REPO_ROOT / "desktop" / "src-tauri" / "Cargo.toml").read_text(encoding="utf-8")
    assert f'version = "{expected}"' in cargo_txt

    excel_cargo = tomllib.loads((REPO_ROOT / "crates" / "openmath-excel" / "Cargo.toml").read_text(encoding="utf-8"))
    assert excel_cargo["package"]["version"] == expected


def test_windows_nsis_and_wix_installers_valid_with_file_associations() -> None:
    nsi_txt = (REPO_ROOT / "packaging" / "windows" / "openmath_installer.nsi").read_text(encoding="utf-8")
    assert ".omath" in nsi_txt and ".mcdx" in nsi_txt and ".xmcd" in nsi_txt
    assert "OpenMath Desktop.exe" in nsi_txt
    assert "openmath-backend" in nsi_txt
    assert "OpenMath-Setup-x64.exe" in nsi_txt
    assert 'APP_VERSION "0.9.8"' in nsi_txt
    assert "WriteUninstaller" in nsi_txt
    assert 'DeleteRegKey HKCU "Software\\Classes\\.mcdx"' in nsi_txt
    assert 'DeleteRegKey HKCU "Software\\Classes\\.xmcd"' in nsi_txt
    assert 'DeleteRegKey HKCU "Software\\Classes\\.omath"' in nsi_txt
    assert "QuietUninstallString" in nsi_txt

    wxs_path = REPO_ROOT / "packaging" / "windows" / "openmath_installer.wxs"
    wxs_root = etree.parse(str(wxs_path)).getroot()
    assert wxs_root.tag.endswith("}Wix")
    wxs_txt = wxs_path.read_text(encoding="utf-8")
    assert 'Version="0.9.8"' in wxs_txt
    assert 'Id="omath"' in wxs_txt and 'Id="mcdx"' in wxs_txt and 'Id="xmcd"' in wxs_txt


def test_linux_rf_deb_and_appimage_configs_valid() -> None:
    mime_root = etree.parse(str(REPO_ROOT / "packaging" / "linux" / "openmath-mime.xml")).getroot()
    globs = [el.get("pattern") for el in mime_root.xpath(".//*[local-name()='glob']")]
    assert "*.mcdx" in globs and "*.omath" in globs and "*.omath.json" in globs

    ctrl_txt = (REPO_ROOT / "packaging" / "linux" / "astra_redos_control.template").read_text(encoding="utf-8")
    assert "Version: 0.9.8" in ctrl_txt
    assert "Astra Linux" in ctrl_txt and "RED OS" in ctrl_txt

    app_yml = (REPO_ROOT / "packaging" / "linux" / "appimage-builder.yml").read_text(encoding="utf-8")
    assert "version: 0.9.8" in app_yml and "OpenMath-0.9.8-x86_64.AppImage" in app_yml
    assert "Astra Linux" in app_yml and "RED OS" in app_yml


def test_ui_v3_matrix_latex_and_readme_showcase_images() -> None:
    from openmath.engine.latex_parser import expr_to_latex

    tex = expr_to_latex("D_pl := matrix([[192.4, 57.7, 0], [57.7, 192.4, 0], [0, 0, 67.3]]) * kN*m")
    assert r"\begin{bmatrix}" in tex
    assert "192.4 & 57.7 & 0" in tex

    readme_txt = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    for img_name in (
        "openmath-excel-controls.png",
        "openmath-dsp-image.png",
        "openmath-beam-gost.png",
        "openmath-gost-area-symbolic.png",
        "openmath-dark-shell.png",
        "openmath-3d-surface-matrix.png",
        "openmath-dependency-graph.png",
        "openmath-examples-gallery.png",
    ):
        img_path = REPO_ROOT / "docs" / "images" / img_name
        assert img_path.is_file() and img_path.stat().st_size > 20_000, f"Missing showcase image: {img_name}"
        assert f"docs/images/{img_name}" in readme_txt

