"""Project-level configuration (`openmath.toml`) discovery and defaults for engineering teams.

Uses Python 3.11+ stdlib ``tomllib`` (zero external dependencies).
Searches upward from the working/target directory for ``openmath.toml`` and provides
defaults for GOST 2.104 stamps, title pages, precision, user plugins directory, and exports.
"""

from __future__ import annotations

import pathlib
import tomllib
from typing import Any

from pydantic import BaseModel, Field

CONFIG_FILENAME = "openmath.toml"


class OpenMathProjectConfig(BaseModel):
    """Parsed `openmath.toml` project configuration."""

    organization: str = ""
    author: str = ""
    checker: str = ""
    document_prefix: str = "ОМ"
    gost_frame: bool = True
    include_title_page: bool = False
    precision: int = 4
    plugins_dir: str = ""
    default_exports: list[str] = Field(default_factory=lambda: ["pdf", "docx"])
    source_path: str | None = None


def find_project_config(start_dir: str | pathlib.Path | None = None) -> pathlib.Path | None:
    """Walk upward from ``start_dir`` (default: cwd) to locate the nearest ``openmath.toml``."""
    base = pathlib.Path(start_dir).resolve() if start_dir is not None else pathlib.Path.cwd().resolve()
    if base.is_file():
        base = base.parent

    current = base
    while True:
        candidate = current / CONFIG_FILENAME
        if candidate.is_file():
            return candidate
        if current.parent == current:
            return None
        current = current.parent


def load_project_config(start_dir: str | pathlib.Path | None = None) -> OpenMathProjectConfig:
    """Load the nearest ``openmath.toml`` or return clean default configuration."""
    cfg_path = find_project_config(start_dir)
    if cfg_path is None:
        return OpenMathProjectConfig()

    raw = tomllib.loads(cfg_path.read_text(encoding="utf-8"))
    proj = raw.get("project") if isinstance(raw.get("project"), dict) else {}
    gost = raw.get("gost") if isinstance(raw.get("gost"), dict) else {}
    exp = raw.get("export") if isinstance(raw.get("export"), dict) else {}
    plug = raw.get("plugins") if isinstance(raw.get("plugins"), dict) else {}

    def _pick(key: str, *sections: dict[str, Any], default: Any = None) -> Any:
        for sec in sections:
            if key in sec:
                return sec[key]
        if key in raw:
            return raw[key]
        return default

    plugins_dir_raw = str(_pick("plugins_dir", plug, proj, default="") or "").strip()
    if not plugins_dir_raw and "dir" in plug:
        plugins_dir_raw = str(plug["dir"] or "").strip()

    default_exports_raw = _pick("default_exports", exp, proj, default=["pdf", "docx"])
    if isinstance(default_exports_raw, list):
        default_exports = [str(x).strip().lower() for x in default_exports_raw if str(x).strip()]
    else:
        default_exports = ["pdf", "docx"]

    return OpenMathProjectConfig(
        organization=str(_pick("organization", gost, proj, default="") or ""),
        author=str(_pick("author", gost, proj, default="") or ""),
        checker=str(_pick("checker", gost, proj, default="") or ""),
        document_prefix=str(_pick("document_prefix", gost, proj, default="ОМ") or "ОМ"),
        gost_frame=bool(_pick("gost_frame", gost, proj, default=True)),
        include_title_page=bool(_pick("include_title_page", gost, proj, default=False)),
        precision=int(_pick("precision", proj, gost, default=4)),
        plugins_dir=plugins_dir_raw,
        default_exports=default_exports,
        source_path=str(cfg_path),
    )


def resolve_plugins_dir(config: OpenMathProjectConfig) -> pathlib.Path | None:
    """Resolve ``config.plugins_dir`` relative to the directory containing ``openmath.toml``."""
    if not config.plugins_dir:
        return None
    p = pathlib.Path(config.plugins_dir)
    if p.is_absolute():
        return p if p.is_dir() else None
    base = pathlib.Path(config.source_path).parent if config.source_path else pathlib.Path.cwd()
    resolved = (base / p).resolve()
    return resolved if resolved.is_dir() else None


def _toml_str(val: str) -> str:
    escaped = str(val).replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def init_project_config(
    target_dir: str | pathlib.Path = ".",
    *,
    organization: str = "",
    author: str = "",
    checker: str = "",
    document_prefix: str = "ОМ",
    gost_frame: bool = True,
    include_title_page: bool = False,
    precision: int = 4,
    plugins_dir: str = "",
    default_exports: list[str] | None = None,
    overwrite: bool = False,
) -> pathlib.Path:
    """Create a clean, commented ``openmath.toml`` configuration file in ``target_dir``."""
    root = pathlib.Path(target_dir).resolve()
    root.mkdir(parents=True, exist_ok=True)
    dst = root / CONFIG_FILENAME
    if dst.exists() and not overwrite:
        raise FileExistsError(f"Configuration file already exists: {dst} (pass overwrite=True / --force to replace)")

    exps = default_exports if default_exports is not None else ["pdf", "docx", "xlsx"]
    exps_toml = ", ".join(_toml_str(e) for e in exps)

    content = (
        "# OpenMath engineering project configuration\n\n"
        "[gost]\n"
        f"organization = {_toml_str(organization)}\n"
        f"author = {_toml_str(author)}\n"
        f"checker = {_toml_str(checker)}\n"
        f"document_prefix = {_toml_str(document_prefix)}\n"
        f"gost_frame = {'true' if gost_frame else 'false'}\n"
        f"include_title_page = {'true' if include_title_page else 'false'}\n\n"
        "[project]\n"
        f"precision = {int(precision)}\n\n"
        "[export]\n"
        f"default_exports = [{exps_toml}]\n\n"
        "[plugins]\n"
        f"plugins_dir = {_toml_str(plugins_dir)}\n"
    )
    dst.write_text(content, encoding="utf-8", newline="\n")
    return dst
