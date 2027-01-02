"""CycloneDX 1.5 SBOM generator and license inventory for OpenMath Studio.

Collects components across all OpenMath ecosystems:
- Python runtime dependencies (`pyproject.toml` + installed metadata)
- Native Rust Excel engine (`crates/openmath-excel`, `ironcalc_base`, `petgraph`, `ssfmt`, `pyo3`)
- Web 2D WYSIWYG frontend (`web/package.json` + `web/package-lock.json`)
- Binary wheel runtime notices (`OpenBLAS` BSD-3-Clause, `libgfortran`/`libgcc`
  GPL-3.0-or-later WITH GCC-exception-3.1, `libquadmath` LGPL-2.1-or-later)
"""

from __future__ import annotations

import datetime as _dt
from importlib import metadata as _imeta
import json
import pathlib
import re
import sys
import tomllib
from typing import Any
import uuid

from openmath import __version__

_CORE_PYTHON_LICENSES: dict[str, str] = {
    "fastapi": "MIT",
    "uvicorn": "BSD-3-Clause",
    "pydantic": "MIT",
    "sympy": "BSD-3-Clause",
    "pint": "BSD-3-Clause",
    "numpy": "BSD-3-Clause",
    "scipy": "BSD-3-Clause",
    "lxml": "BSD-3-Clause",
    "reportlab": "BSD-3-Clause",
    "latex2mathml": "MIT",
    "python-multipart": "Apache-2.0",
    "cryptography": "Apache-2.0 OR BSD-3-Clause",
    "pillow": "MIT-CMU",
    "websockets": "BSD-3-Clause",
    "openmath-excel": "Apache-2.0",
}

_RUST_CORE_LICENSES: dict[str, str] = {
    "openmath-excel": "Apache-2.0",
    "ironcalc_base": "MIT OR Apache-2.0",
    "petgraph": "MIT OR Apache-2.0",
    "ssfmt": "MIT OR Apache-2.0",
    "pyo3": "MIT OR Apache-2.0",
    "serde": "MIT OR Apache-2.0",
    "serde_json": "MIT OR Apache-2.0",
    "anyhow": "MIT OR Apache-2.0",
}

_RUST_TRANSITIVE_LICENSES: dict[str, str] = {
    "aho-corasick": "Unlicense OR MIT",
    "approx": "Apache-2.0",
    "bytemuck": "Zlib OR Apache-2.0 OR MIT",
    "csv": "Unlicense OR MIT",
    "csv-core": "Unlicense OR MIT",
    "foldhash": "Zlib",
    "libm": "MIT",
    "lru": "MIT",
    "memchr": "Unlicense OR MIT",
    "phf": "MIT",
    "phf_shared": "MIT",
    "r-efi": "MIT OR Apache-2.0 OR LGPL-2.1-or-later",
    "ryu": "Apache-2.0 OR BSL-1.0",
    "slab": "MIT",
    "statrs": "MIT",
    "target-lexicon": "Apache-2.0 WITH LLVM-exception",
    "tokio": "MIT",
    "unicode-ident": "(MIT OR Apache-2.0) AND Unicode-3.0",
    "zmij": "MIT",
}

_WEB_KNOWN_LICENSES: dict[str, str] = {
    "react": "MIT",
    "react-dom": "MIT",
    "mathlive": "MIT",
    "katex": "MIT",
    "lucide-react": "ISC",
    "vite": "MIT",
    "typescript": "Apache-2.0",
    "@vitejs/plugin-react": "MIT",
    "@playwright/test": "Apache-2.0",
}

_BINARY_RUNTIME_COMPONENTS: list[dict[str, str]] = [
    {
        "name": "OpenBLAS",
        "version": "wheel-bundled",
        "license": "BSD-3-Clause",
        "description": "High-performance BLAS/LAPACK library bundled in official NumPy/SciPy binary wheels.",
        "group": "numpy-scipy-runtime",
    },
    {
        "name": "libgfortran",
        "version": "wheel-bundled",
        "license": "GPL-3.0-or-later WITH GCC-exception-3.1",
        "description": "GCC Fortran runtime library bundled in SciPy binary wheels under GCC Runtime Library Exception 3.1.",
        "group": "gcc-runtime",
    },
    {
        "name": "libgcc",
        "version": "wheel-bundled",
        "license": "GPL-3.0-or-later WITH GCC-exception-3.1",
        "description": "GCC low-level runtime support library bundled in NumPy/SciPy wheels under GCC Runtime Library Exception 3.1.",
        "group": "gcc-runtime",
    },
    {
        "name": "libquadmath",
        "version": "wheel-bundled",
        "license": "LGPL-2.1-or-later",
        "description": "GCC quad-precision math runtime library dynamically linked in SciPy binary wheels.",
        "group": "gcc-runtime",
    },
]

_DEP_NAME_RE = re.compile(r"^([A-Za-z0-9_.-]+)")


def _utc_iso() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _normalize_pkg_name(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name.strip().lower())


def _infer_spdx_from_metadata(dist: _imeta.Distribution, fallback: str = "UNKNOWN") -> str:
    norm = _normalize_pkg_name(dist.metadata.get("Name", "") or "")
    if norm in _CORE_PYTHON_LICENSES:
        return _CORE_PYTHON_LICENSES[norm]
    lic_expr = (dist.metadata.get("License-Expression") or "").strip()
    if lic_expr:
        return lic_expr
    classifiers = dist.metadata.get_all("Classifier") or []
    for cl in classifiers:
        low = cl.lower()
        if "apache software license" in low:
            return "Apache-2.0"
        if "mit license" in low:
            return "MIT"
        if "bsd license" in low:
            return "BSD-3-Clause"
        if "isc license" in low:
            return "ISC"
        if "python software foundation" in low:
            return "PSF-2.0"
        if "mozilla public license 2.0" in low:
            return "MPL-2.0"
    lic_raw = (dist.metadata.get("License") or "").strip()
    if lic_raw and len(lic_raw) <= 64 and "\n" not in lic_raw:
        return lic_raw
    return fallback


def _license_entry(spdx_expr: str) -> list[dict[str, Any]]:
    expr = (spdx_expr or "UNKNOWN").strip()
    if any(tok in expr for tok in (" OR ", " AND ", " WITH ")):
        return [{"expression": expr}]
    return [{"license": {"id": expr}}]


def _extract_license_str(component: dict[str, Any]) -> str:
    lics = component.get("licenses") or []
    if not lics:
        return "UNKNOWN"
    first = lics[0]
    if "expression" in first:
        return str(first["expression"])
    if isinstance(first.get("license"), dict):
        return str(first["license"].get("id") or first["license"].get("name") or "UNKNOWN")
    return "UNKNOWN"


def _repo_root(root_dir: pathlib.Path | None = None) -> pathlib.Path:
    if root_dir is not None:
        return pathlib.Path(root_dir).resolve()
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return pathlib.Path(getattr(sys, "_MEIPASS")).resolve()
    return pathlib.Path(__file__).resolve().parent.parent


def _collect_python_components(root: pathlib.Path, *, include_dev: bool = False) -> list[dict[str, Any]]:
    direct_names: set[str] = set(_CORE_PYTHON_LICENSES.keys())
    dev_names: set[str] = set()
    pyproject = root / "pyproject.toml"
    if pyproject.is_file():
        data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
        proj = data.get("project", {})
        for dep in proj.get("dependencies", []):
            m = _DEP_NAME_RE.match(str(dep).strip())
            if m:
                direct_names.add(_normalize_pkg_name(m.group(1)))
        if include_dev:
            for dep in proj.get("optional-dependencies", {}).get("dev", []):
                m = _DEP_NAME_RE.match(str(dep).strip())
                if m:
                    dev_names.add(_normalize_pkg_name(m.group(1)))

    installed: dict[str, _imeta.Distribution] = {}
    for dist in _imeta.distributions():
        dname = dist.metadata.get("Name")
        if dname:
            installed[_normalize_pkg_name(dname)] = dist

    target_names = sorted(direct_names | (dev_names if include_dev else set()))
    components: list[dict[str, Any]] = []
    for pkg in target_names:
        dist = installed.get(pkg)
        ver = dist.version if dist is not None else "declared"
        spdx = _infer_spdx_from_metadata(dist, _CORE_PYTHON_LICENSES.get(pkg, "UNKNOWN")) if dist else _CORE_PYTHON_LICENSES.get(pkg, "UNKNOWN")
        scope = "optional" if pkg in dev_names and pkg not in direct_names else "required"
        components.append(
            {
                "type": "library",
                "name": pkg,
                "version": ver,
                "scope": scope,
                "purl": f"pkg:pypi/{pkg}@{ver}",
                "licenses": _license_entry(spdx),
                "properties": [
                    {"name": "openmath:ecosystem", "value": "python"},
                    {"name": "openmath:direct", "value": "true"},
                ],
            }
        )
    return components


def _collect_rust_components(root: pathlib.Path, *, include_transitive: bool = True) -> list[dict[str, Any]]:
    crate_dir = root / "crates" / "openmath-excel"
    cargo_toml = crate_dir / "Cargo.toml"
    cargo_lock = crate_dir / "Cargo.lock"
    components: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()

    if cargo_lock.is_file():
        lock_data = tomllib.loads(cargo_lock.read_text(encoding="utf-8"))
        for pkg in lock_data.get("package", []):
            name = str(pkg.get("name") or "").strip()
            version = str(pkg.get("version") or "").strip()
            if not name or not version:
                continue
            is_core = name in _RUST_CORE_LICENSES
            if not include_transitive and not is_core:
                continue
            key = (name, version)
            if key in seen:
                continue
            seen.add(key)
            spdx = _RUST_CORE_LICENSES.get(name) or _RUST_TRANSITIVE_LICENSES.get(name, "MIT OR Apache-2.0")
            components.append(
                {
                    "type": "library",
                    "name": name,
                    "version": version,
                    "scope": "required",
                    "purl": f"pkg:cargo/{name}@{version}",
                    "licenses": _license_entry(spdx),
                    "properties": [
                        {"name": "openmath:ecosystem", "value": "rust"},
                        {"name": "openmath:crate", "value": "openmath-excel"},
                        {"name": "openmath:direct", "value": "true" if is_core else "false"},
                    ],
                }
            )
    elif cargo_toml.is_file():
        toml_data = tomllib.loads(cargo_toml.read_text(encoding="utf-8"))
        pkg_meta = toml_data.get("package", {})
        own_ver = str(pkg_meta.get("version") or __version__)
        components.append(
            {
                "type": "library",
                "name": "openmath-excel",
                "version": own_ver,
                "scope": "required",
                "purl": f"pkg:cargo/openmath-excel@{own_ver}",
                "licenses": _license_entry("Apache-2.0"),
                "properties": [
                    {"name": "openmath:ecosystem", "value": "rust"},
                    {"name": "openmath:direct", "value": "true"},
                ],
            }
        )
        for dep_name, dep_spec in toml_data.get("dependencies", {}).items():
            ver = dep_spec.get("version", "*") if isinstance(dep_spec, dict) else str(dep_spec)
            ver = ver.lstrip("=^~")
            spdx = _RUST_CORE_LICENSES.get(dep_name, "MIT OR Apache-2.0")
            components.append(
                {
                    "type": "library",
                    "name": dep_name,
                    "version": ver,
                    "scope": "required",
                    "purl": f"pkg:cargo/{dep_name}@{ver}",
                    "licenses": _license_entry(spdx),
                    "properties": [
                        {"name": "openmath:ecosystem", "value": "rust"},
                        {"name": "openmath:crate", "value": "openmath-excel"},
                        {"name": "openmath:direct", "value": "true"},
                    ],
                }
            )
    else:
        try:
            import openmath_excel as _rust_mod  # type: ignore[import-not-found]

            info = json.loads(_rust_mod.engine_info())
            eng_ver = str(info.get("engine_version") or "0.9.1")
            own_ver = str(info.get("version") or __version__)
            for name, spdx in _RUST_CORE_LICENSES.items():
                ver = own_ver if name == "openmath-excel" else (eng_ver if name == "ironcalc_base" else "bundled")
                components.append(
                    {
                        "type": "library",
                        "name": name,
                        "version": ver,
                        "scope": "required",
                        "purl": f"pkg:cargo/{name}@{ver}",
                        "licenses": _license_entry(spdx),
                        "properties": [
                            {"name": "openmath:ecosystem", "value": "rust"},
                            {"name": "openmath:crate", "value": "openmath-excel"},
                            {"name": "openmath:direct", "value": "true"},
                        ],
                    }
                )
        except Exception:
            pass

    return components


def _collect_web_components(root: pathlib.Path, *, include_dev: bool = False) -> list[dict[str, Any]]:
    web_dir = root / "web"
    pkg_json_path = web_dir / "package.json"
    lock_json_path = web_dir / "package-lock.json"
    if not pkg_json_path.is_file():
        return []

    pkg_data = json.loads(pkg_json_path.read_text(encoding="utf-8"))
    deps: dict[str, str] = dict(pkg_data.get("dependencies") or {})
    dev_deps: dict[str, str] = dict(pkg_data.get("devDependencies") or {}) if include_dev else {}

    lock_packages: dict[str, dict[str, Any]] = {}
    if lock_json_path.is_file():
        lock_data = json.loads(lock_json_path.read_text(encoding="utf-8"))
        for k, v in (lock_data.get("packages") or {}).items():
            if k.startswith("node_modules/") and isinstance(v, dict):
                lock_packages[k[len("node_modules/") :]] = v

    all_names = sorted(set(deps.keys()) | set(dev_deps.keys()))
    components: list[dict[str, Any]] = []
    for name in all_names:
        lock_info = lock_packages.get(name, {})
        ver = str(lock_info.get("version") or deps.get(name) or dev_deps.get(name) or "0.0.0").lstrip("^~")
        spdx = str(lock_info.get("license") or _WEB_KNOWN_LICENSES.get(name, "MIT"))
        scope = "required" if name in deps else "optional"
        components.append(
            {
                "type": "library",
                "name": name,
                "version": ver,
                "scope": scope,
                "purl": f"pkg:npm/{name}@{ver}",
                "licenses": _license_entry(spdx),
                "properties": [
                    {"name": "openmath:ecosystem", "value": "web"},
                    {"name": "openmath:direct", "value": "true"},
                ],
            }
        )
    return components


def _collect_binary_runtime_components() -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for item in _BINARY_RUNTIME_COMPONENTS:
        out.append(
            {
                "type": "library",
                "group": item["group"],
                "name": item["name"],
                "version": item["version"],
                "scope": "required",
                "description": item["description"],
                "licenses": _license_entry(item["license"]),
                "properties": [
                    {"name": "openmath:ecosystem", "value": "binary-runtime"},
                    {"name": "openmath:runtime_exception", "value": "true"},
                ],
            }
        )
    return out


def generate_sbom(
    root_dir: str | pathlib.Path | None = None,
    *,
    include_dev: bool = False,
    include_rust_transitive: bool = True,
) -> dict[str, Any]:
    """Generate a CycloneDX 1.5 JSON SBOM document for OpenMath Studio."""
    root = _repo_root(pathlib.Path(root_dir) if root_dir is not None else None)
    py_comps = _collect_python_components(root, include_dev=include_dev)
    rust_comps = _collect_rust_components(root, include_transitive=include_rust_transitive)
    web_comps = _collect_web_components(root, include_dev=include_dev)
    rt_comps = _collect_binary_runtime_components()
    all_comps = py_comps + rust_comps + web_comps + rt_comps

    return {
        "bomFormat": "CycloneDX",
        "specVersion": "1.5",
        "serialNumber": f"urn:uuid:{uuid.uuid4()}",
        "version": 1,
        "metadata": {
            "timestamp": _utc_iso(),
            "tools": [
                {
                    "vendor": "OpenMath Studio",
                    "name": "openmath sbom",
                    "version": __version__,
                }
            ],
            "component": {
                "type": "application",
                "name": "openmath-studio",
                "version": __version__,
                "licenses": [{"license": {"id": "Apache-2.0"}}],
                "purl": f"pkg:pypi/openmath-studio@{__version__}",
            },
        },
        "components": all_comps,
    }


def summarize_sbom(sbom: dict[str, Any]) -> dict[str, Any]:
    """Return ecosystem counts, SPDX license histogram, and runtime exception summary."""
    by_ecosystem: dict[str, int] = {}
    by_license: dict[str, int] = {}
    runtime_exceptions: list[dict[str, str]] = []
    copyleft_in_source_deps: list[dict[str, str]] = []

    for comp in sbom.get("components", []):
        props = {p.get("name"): p.get("value") for p in comp.get("properties", [])}
        eco = str(props.get("openmath:ecosystem") or "unknown")
        by_ecosystem[eco] = by_ecosystem.get(eco, 0) + 1
        lic = _extract_license_str(comp)
        by_license[lic] = by_license.get(lic, 0) + 1
        if props.get("openmath:runtime_exception") == "true":
            runtime_exceptions.append({"name": comp["name"], "license": lic})
        elif any(tok in lic.upper() for tok in ("GPL", "AGPL")) and " OR " not in lic.upper():
            copyleft_in_source_deps.append({"name": comp["name"], "ecosystem": eco, "license": lic})

    return {
        "project": sbom.get("metadata", {}).get("component", {}).get("name", "openmath-studio"),
        "version": sbom.get("metadata", {}).get("component", {}).get("version", __version__),
        "project_license": "Apache-2.0",
        "bom_format": sbom.get("bomFormat", "CycloneDX"),
        "spec_version": sbom.get("specVersion", "1.5"),
        "total_components": len(sbom.get("components", [])),
        "by_ecosystem": dict(sorted(by_ecosystem.items())),
        "by_license": dict(sorted(by_license.items(), key=lambda kv: (-kv[1], kv[0]))),
        "binary_runtime_exceptions": runtime_exceptions,
        "copyleft_in_source_deps": copyleft_in_source_deps,
    }


def format_sbom_summary_text(summary: dict[str, Any]) -> str:
    lines = [
        f"OpenMath Studio SBOM Summary ({summary['project']} v{summary['version']}, {summary['project_license']})",
        f"Format: {summary['bom_format']} {summary['spec_version']} | Components: {summary['total_components']}",
        "Ecosystems: " + ", ".join(f"{k}={v}" for k, v in summary["by_ecosystem"].items()),
        "Licenses:",
    ]
    for lic, cnt in summary["by_license"].items():
        lines.append(f"  - {lic}: {cnt}")
    lines.append("Binary Wheel Runtime Notices:")
    for item in summary["binary_runtime_exceptions"]:
        lines.append(f"  - {item['name']}: {item['license']}")
    return "\n".join(lines)
