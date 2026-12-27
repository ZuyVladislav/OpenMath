"""Веха 10/16: проверка промышленной упаковки v4.0.0 (Windows NSIS/WiX + Linux РФ .deb/AppImage)."""

from __future__ import annotations

import json
import pathlib
import tomllib

from lxml import etree

import openmath

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent


def test_version_4_0_0_synchronized_across_all_manifests() -> None:
    expected = "4.0.0"
    assert openmath.__version__ == expected

    pyproj = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert pyproj["project"]["version"] == expected

    web_pkg = json.loads((REPO_ROOT / "web" / "package.json").read_text(encoding="utf-8"))
    assert web_pkg["version"] == expected

    tauri = json.loads((REPO_ROOT / "desktop" / "src-tauri" / "tauri.conf.json").read_text(encoding="utf-8"))
    assert tauri["version"] == expected

    cargo_txt = (REPO_ROOT / "desktop" / "src-tauri" / "Cargo.toml").read_text(encoding="utf-8")
    assert f'version = "{expected}"' in cargo_txt


def test_windows_nsis_and_wix_installers_valid_with_file_associations() -> None:
    nsi_txt = (REPO_ROOT / "packaging" / "windows" / "openmath_installer.nsi").read_text(encoding="utf-8")
    assert ".omath" in nsi_txt and ".mcdx" in nsi_txt
    assert 'APP_VERSION "4.0.0"' in nsi_txt
    assert "WriteUninstaller" in nsi_txt

    wxs_path = REPO_ROOT / "packaging" / "windows" / "openmath_installer.wxs"
    wxs_root = etree.parse(str(wxs_path)).getroot()
    assert wxs_root.tag.endswith("}Wix")
    wxs_txt = wxs_path.read_text(encoding="utf-8")
    assert 'Version="4.0.0"' in wxs_txt
    assert 'Id="omath"' in wxs_txt and 'Id="mcdx"' in wxs_txt


def test_linux_rf_deb_and_appimage_configs_valid() -> None:
    mime_root = etree.parse(str(REPO_ROOT / "packaging" / "linux" / "openmath-mime.xml")).getroot()
    globs = [el.get("pattern") for el in mime_root.xpath(".//*[local-name()='glob']")]
    assert "*.mcdx" in globs and "*.omath" in globs and "*.omath.json" in globs

    ctrl_txt = (REPO_ROOT / "packaging" / "linux" / "astra_redos_control.template").read_text(encoding="utf-8")
    assert "Version: 4.0.0" in ctrl_txt
    assert "Astra Linux" in ctrl_txt and "RED OS" in ctrl_txt

    app_yml = (REPO_ROOT / "packaging" / "linux" / "appimage-builder.yml").read_text(encoding="utf-8")
    assert "version: 4.0.0" in app_yml and "OpenMath-4.0.0-x86_64.AppImage" in app_yml
    assert "Astra Linux" in app_yml and "RED OS" in app_yml
