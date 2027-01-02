"""CycloneDX 1.5 SBOM generator and full transitive license inventory for OpenMath Studio.

Collects complete transitive components across all OpenMath ecosystems:
- Python runtime dependencies (`pyproject.toml` + full transitive `Requires-Dist` graph via
  `importlib.metadata`, or exact `*.dist-info` inventory of a frozen PyInstaller bundle)
- Native Rust crates across ALL `crates/*/Cargo.lock` lockfiles (`openmath-excel`, `openmath-fem`, ...)
- Web 2D WYSIWYG frontend (`web/package.json` + full transitive `web/package-lock.json` graph)
- Binary wheel runtime notices + live artifact scanning (`*.dll` / `*.so` / `*.dylib` / `*.pyd`)
"""

from __future__ import annotations

from collections import deque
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
    "pydantic-core": "MIT",
    "annotated-types": "MIT",
    "typing-extensions": "PSF-2.0",
    "typing-inspection": "MIT",
    "starlette": "BSD-3-Clause",
    "anyio": "MIT",
    "sniffio": "MIT OR Apache-2.0",
    "idna": "BSD-3-Clause",
    "h11": "MIT",
    "click": "BSD-3-Clause",
    "colorama": "BSD-3-Clause",
    "sympy": "BSD-3-Clause",
    "mpmath": "BSD-3-Clause",
    "pint": "BSD-3-Clause",
    "flexcache": "BSD-3-Clause",
    "flexparser": "BSD-3-Clause",
    "platformdirs": "MIT",
    "appdirs": "MIT",
    "numpy": "BSD-3-Clause",
    "scipy": "BSD-3-Clause",
    "lxml": "BSD-3-Clause",
    "reportlab": "BSD-3-Clause",
    "charset-normalizer": "MIT",
    "latex2mathml": "MIT",
    "python-multipart": "Apache-2.0",
    "cryptography": "Apache-2.0 OR BSD-3-Clause",
    "cffi": "MIT",
    "pycparser": "BSD-3-Clause",
    "pillow": "MIT-CMU",
    "websockets": "BSD-3-Clause",
    "openmath-excel": "Apache-2.0",
    "openmath-fem": "Apache-2.0",
    "opentelemetry-api": "Apache-2.0",
    "pluggy": "MIT",
    "setuptools": "MIT",
    "packaging": "Apache-2.0 OR BSD-2-Clause",
    "importlib-metadata": "Apache-2.0",
    "zipp": "MIT",
    "pyyaml": "MIT",
    "watchfiles": "MIT",
    "httptools": "MIT",
    "python-dotenv": "BSD-3-Clause",
}

_RUST_CORE_LICENSES: dict[str, str] = {
    "openmath-excel": "Apache-2.0",
    "openmath-fem": "Apache-2.0",
    "ironcalc_base": "MIT OR Apache-2.0",
    "petgraph": "MIT OR Apache-2.0",
    "ssfmt": "MIT OR Apache-2.0",
    "pyo3": "MIT OR Apache-2.0",
    "serde": "MIT OR Apache-2.0",
    "serde_json": "MIT OR Apache-2.0",
    "anyhow": "MIT OR Apache-2.0",
    "faer": "MIT",
    "rayon": "MIT OR Apache-2.0",
}

_RUST_TRANSITIVE_LICENSES: dict[str, str] = {
    "aho-corasick": "Unlicense OR MIT",
    "approx": "Apache-2.0",
    "autocfg": "Apache-2.0 OR MIT",
    "bytemuck": "Zlib OR Apache-2.0 OR MIT",
    "csv": "Unlicense OR MIT",
    "csv-core": "Unlicense OR MIT",
    "equivalent": "Apache-2.0 OR MIT",
    "foldhash": "Zlib",
    "indexmap": "Apache-2.0 OR MIT",
    "libm": "MIT",
    "lru": "MIT",
    "memchr": "Unlicense OR MIT",
    "phf": "MIT",
    "phf_shared": "MIT",
    "pin-project-lite": "Apache-2.0 OR MIT",
    "portable-atomic": "Apache-2.0 OR MIT",
    "r-efi": "MIT OR Apache-2.0 OR LGPL-2.1-or-later",
    "ryu": "Apache-2.0 OR BSL-1.0",
    "slab": "MIT",
    "statrs": "MIT",
    "target-lexicon": "Apache-2.0 WITH LLVM-exception",
    "tokio": "MIT",
    "unicode-ident": "(MIT OR Apache-2.0) AND Unicode-3.0",
    "zmij": "MIT",
    "faer": "MIT",
    "faer-traits": "MIT",
    "faer-entity": "MIT",
    "pulp": "MIT",
    "dyn-stack": "MIT",
    "reborrow": "MIT",
    "equator": "MIT",
    "equator-macro": "MIT",
    "gemm": "MIT",
    "gemm-common": "MIT",
    "gemm-f32": "MIT",
    "gemm-f64": "MIT",
    "gemm-c32": "MIT",
    "gemm-c64": "MIT",
    "nano-gemm": "MIT",
    "nano-gemm-core": "MIT",
    "nano-gemm-codegen": "MIT",
    "private-gemm-x86": "MIT",
    "raw-cpuid": "MIT",
    "dbgf": "MIT",
    "coe-rs": "MIT",
    "aligned-vec": "MIT",
    "seq-macro": "MIT OR Apache-2.0",
    "spindle": "MIT",
    "rayon": "MIT OR Apache-2.0",
    "rayon-core": "MIT OR Apache-2.0",
    "crossbeam-deque": "MIT OR Apache-2.0",
    "crossbeam-epoch": "MIT OR Apache-2.0",
    "crossbeam-utils": "MIT OR Apache-2.0",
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

_BINARY_RUNTIME_COMPONENTS: list[dict[str, Any]] = [
    {
        "name": "OpenBLAS",
        "version": "wheel-bundled",
        "license": "BSD-3-Clause",
        "description": "High-performance BLAS/LAPACK library bundled in official NumPy/SciPy binary wheels.",
        "group": "numpy-scipy-runtime",
        "patterns": ("openblas",),
    },
    {
        "name": "libgfortran",
        "version": "wheel-bundled",
        "license": "GPL-3.0-or-later WITH GCC-exception-3.1",
        "description": "GCC Fortran runtime library bundled in SciPy binary wheels under GCC Runtime Library Exception 3.1.",
        "group": "gcc-runtime",
        "patterns": ("gfortran",),
    },
    {
        "name": "libgcc",
        "version": "wheel-bundled",
        "license": "GPL-3.0-or-later WITH GCC-exception-3.1",
        "description": "GCC low-level runtime support library bundled in NumPy/SciPy wheels under GCC Runtime Library Exception 3.1.",
        "group": "gcc-runtime",
        "patterns": ("libgcc",),
    },
    {
        "name": "libquadmath",
        "version": "wheel-bundled",
        "license": "LGPL-2.1-or-later",
        "description": "GCC quad-precision math runtime library dynamically linked in SciPy binary wheels.",
        "group": "gcc-runtime",
        "patterns": ("quadmath",),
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


def _parse_req_name(req_line: str, *, include_extras: bool = False) -> str | None:
    """Extract normalized package name from a PEP-508 Requires-Dist line (skipping optional extras)."""
    s = str(req_line or "").strip()
    if not s:
        return None
    if ";" in s:
        head, marker = s.split(";", 1)
        if not include_extras and "extra ==" in marker.replace(" ", "").replace("'", '"').replace('extra=="', 'extra == "'):
            return None
        if not include_extras and re.search(r"\bextra\s*==", marker):
            return None
        s = head.strip()
    m = _DEP_NAME_RE.match(s)
    return _normalize_pkg_name(m.group(1)) if m else None


def _collect_python_components(
    root: pathlib.Path,
    *,
    include_dev: bool = False,
    bundle_dir: pathlib.Path | None = None,
) -> list[dict[str, Any]]:
    direct_names: set[str] = set()
    dev_names: set[str] = set()
    pyproject = root / "pyproject.toml"
    if pyproject.is_file():
        data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
        proj = data.get("project", {})
        for dep in proj.get("dependencies", []):
            nm = _parse_req_name(str(dep), include_extras=True)
            if nm:
                direct_names.add(nm)
        if include_dev:
            for dep in proj.get("optional-dependencies", {}).get("dev", []):
                nm = _parse_req_name(str(dep), include_extras=True)
                if nm:
                    dev_names.add(nm)
    if not direct_names:
        direct_names.update(
            {
                "fastapi",
                "uvicorn",
                "pydantic",
                "sympy",
                "pint",
                "numpy",
                "scipy",
                "lxml",
                "reportlab",
                "latex2mathml",
                "python-multipart",
                "cryptography",
                "pillow",
                "websockets",
            }
        )
    # Include compiled native extensions if present in environment
    for native_pkg in ("openmath-excel", "openmath-fem"):
        direct_names.add(native_pkg)

    # Scan either exact bundle_dir (*.dist-info inside frozen delivery) or full installed environment
    installed: dict[str, _imeta.Distribution] = {}
    bundle_dists: dict[str, _imeta.Distribution] = {}
    if bundle_dir is not None and bundle_dir.is_dir():
        search_paths = [str(bundle_dir)]
        internal_sub = bundle_dir / "_internal"
        if internal_sub.is_dir():
            search_paths.append(str(internal_sub))
        for dist in _imeta.distributions(path=search_paths):
            dname = dist.metadata.get("Name")
            if dname:
                norm = _normalize_pkg_name(dname)
                if norm not in ("openmath-studio", "openmath"):
                    bundle_dists[norm] = dist
                    installed[norm] = dist
    for dist in _imeta.distributions():
        dname = dist.metadata.get("Name")
        if dname:
            norm = _normalize_pkg_name(dname)
            if norm not in installed:
                installed[norm] = dist

    # Build full transitive dependency closure via BFS over Requires-Dist
    seeds = direct_names | (dev_names if include_dev else set())
    discovered: set[str] = set(seeds) | set(bundle_dists.keys())
    queue: deque[str] = deque(sorted(discovered))
    while queue:
        cur = queue.popleft()
        dist = installed.get(cur)
        if dist is None:
            continue
        for req in dist.requires or []:
            dep_nm = _parse_req_name(req, include_extras=include_dev)
            if dep_nm and dep_nm not in discovered and dep_nm in installed:
                discovered.add(dep_nm)
                queue.append(dep_nm)

    # Drop optional native crates only if neither bundled nor installed (avoid phantom entries for absent crates)
    for opt_native in ("openmath-fem",):
        if opt_native in discovered and opt_native not in installed and not (root / "crates" / opt_native / "Cargo.toml").is_file():
            discovered.discard(opt_native)

    components: list[dict[str, Any]] = []
    for pkg in sorted(discovered):
        dist = installed.get(pkg)
        ver = dist.version if dist is not None else "declared"
        spdx = (
            _infer_spdx_from_metadata(dist, _CORE_PYTHON_LICENSES.get(pkg, "UNKNOWN"))
            if dist is not None
            else _CORE_PYTHON_LICENSES.get(pkg, "UNKNOWN")
        )
        is_direct = pkg in direct_names or (include_dev and pkg in dev_names)
        scope = "optional" if (pkg in dev_names and pkg not in direct_names and pkg not in bundle_dists) else "required"
        props = [
            {"name": "openmath:ecosystem", "value": "python"},
            {"name": "openmath:direct", "value": "true" if is_direct else "false"},
        ]
        if pkg in bundle_dists:
            props.append({"name": "openmath:bundled_dist_info", "value": "true"})
        components.append(
            {
                "type": "library",
                "name": pkg,
                "version": ver,
                "scope": scope,
                "purl": f"pkg:pypi/{pkg}@{ver}",
                "licenses": _license_entry(spdx),
                "properties": props,
            }
        )
    return components


def _collect_rust_components(root: pathlib.Path, *, include_transitive: bool = True) -> list[dict[str, Any]]:
    crates_root = root / "crates"
    crate_dirs: list[pathlib.Path] = []
    if crates_root.is_dir():
        for sub in sorted(crates_root.iterdir()):
            if sub.is_dir() and ((sub / "Cargo.lock").is_file() or (sub / "Cargo.toml").is_file()):
                crate_dirs.append(sub)

    components: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()

    for crate_dir in crate_dirs:
        crate_label = crate_dir.name
        cargo_toml = crate_dir / "Cargo.toml"
        cargo_lock = crate_dir / "Cargo.lock"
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
                            {"name": "openmath:crate", "value": crate_label},
                            {"name": "openmath:direct", "value": "true" if is_core else "false"},
                        ],
                    }
                )
        elif cargo_toml.is_file():
            toml_data = tomllib.loads(cargo_toml.read_text(encoding="utf-8"))
            pkg_meta = toml_data.get("package", {})
            own_name = str(pkg_meta.get("name") or crate_label)
            own_ver = str(pkg_meta.get("version") or __version__)
            if (own_name, own_ver) not in seen:
                seen.add((own_name, own_ver))
                components.append(
                    {
                        "type": "library",
                        "name": own_name,
                        "version": own_ver,
                        "scope": "required",
                        "purl": f"pkg:cargo/{own_name}@{own_ver}",
                        "licenses": _license_entry("Apache-2.0"),
                        "properties": [
                            {"name": "openmath:ecosystem", "value": "rust"},
                            {"name": "openmath:crate", "value": crate_label},
                            {"name": "openmath:direct", "value": "true"},
                        ],
                    }
                )
            for dep_name, dep_spec in toml_data.get("dependencies", {}).items():
                ver = dep_spec.get("version", "*") if isinstance(dep_spec, dict) else str(dep_spec)
                ver = ver.lstrip("=^~")
                if (dep_name, ver) in seen:
                    continue
                seen.add((dep_name, ver))
                spdx = _RUST_CORE_LICENSES.get(dep_name) or _RUST_TRANSITIVE_LICENSES.get(dep_name, "MIT OR Apache-2.0")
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
                            {"name": "openmath:crate", "value": crate_label},
                            {"name": "openmath:direct", "value": "true"},
                        ],
                    }
                )

    if not components:
        try:
            import openmath_excel as _rust_mod  # type: ignore[import-not-found]

            info = json.loads(_rust_mod.engine_info())
            eng_ver = str(info.get("engine_version") or "0.9.1")
            own_ver = str(info.get("version") or __version__)
            for name in ("openmath-excel", "ironcalc_base", "petgraph", "ssfmt", "pyo3", "serde", "serde_json", "anyhow"):
                spdx = _RUST_CORE_LICENSES[name]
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


def _collect_web_components(
    root: pathlib.Path,
    *,
    include_dev: bool = False,
    include_transitive: bool = True,
) -> list[dict[str, Any]]:
    web_dir = root / "web"
    pkg_json_path = web_dir / "package.json"
    lock_json_path = web_dir / "package-lock.json"
    if not pkg_json_path.is_file():
        return []

    pkg_data = json.loads(pkg_json_path.read_text(encoding="utf-8"))
    deps: dict[str, str] = dict(pkg_data.get("dependencies") or {})
    dev_deps: dict[str, str] = dict(pkg_data.get("devDependencies") or {}) if include_dev else {}

    components: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()

    if lock_json_path.is_file() and include_transitive:
        lock_data = json.loads(lock_json_path.read_text(encoding="utf-8"))
        for k, info in sorted((lock_data.get("packages") or {}).items()):
            if not k or not isinstance(info, dict) or not k.startswith("node_modules/"):
                continue
            is_dev_pkg = bool(info.get("dev"))
            if is_dev_pkg and not include_dev:
                continue
            # Extract package name from potentially nested `node_modules/a/node_modules/@scope/b`
            nm_parts = k.split("node_modules/")
            pkg_name = nm_parts[-1].strip("/")
            if not pkg_name:
                continue
            ver = str(info.get("version") or "0.0.0").lstrip("^~")
            if (pkg_name, ver) in seen:
                continue
            seen.add((pkg_name, ver))
            spdx = str(info.get("license") or _WEB_KNOWN_LICENSES.get(pkg_name, "MIT"))
            is_direct = pkg_name in deps or (include_dev and pkg_name in dev_deps)
            scope = "optional" if is_dev_pkg else "required"
            components.append(
                {
                    "type": "library",
                    "name": pkg_name,
                    "version": ver,
                    "scope": scope,
                    "purl": f"pkg:npm/{pkg_name}@{ver}",
                    "licenses": _license_entry(spdx),
                    "properties": [
                        {"name": "openmath:ecosystem", "value": "web"},
                        {"name": "openmath:direct", "value": "true" if is_direct else "false"},
                    ],
                }
            )
        if components:
            return components

    # Fallback to package.json direct dependencies when lockfile is absent
    for name in sorted(set(deps.keys()) | set(dev_deps.keys())):
        ver = str(deps.get(name) or dev_deps.get(name) or "0.0.0").lstrip("^~")
        spdx = _WEB_KNOWN_LICENSES.get(name, "MIT")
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


def _scan_binary_artifacts(bundle_dir: pathlib.Path | None = None) -> list[str]:
    """Scan actual native DLL/SO/DYLIB/PYD files in `bundle_dir` or installed numpy/scipy wheel libs."""
    found: list[str] = []
    scan_roots: list[pathlib.Path] = []
    if bundle_dir is not None and bundle_dir.is_dir():
        scan_roots.append(bundle_dir)
    elif getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        scan_roots.append(pathlib.Path(getattr(sys, "_MEIPASS")).resolve())
    else:
        for mod_name in ("numpy", "scipy", "openmath_excel", "openmath_fem"):
            try:
                mod = __import__(mod_name)
                mfile = getattr(mod, "__file__", None)
                if mfile:
                    mp = pathlib.Path(mfile).resolve().parent
                    scan_roots.append(mp)
                    libs_dir = mp.parent / f"{mod_name}.libs"
                    if libs_dir.is_dir():
                        scan_roots.append(libs_dir)
            except Exception:
                continue

    seen_names: set[str] = set()
    for rdir in scan_roots:
        if not rdir.is_dir():
            continue
        for p in rdir.rglob("*"):
            if not p.is_file():
                continue
            low = p.name.lower()
            if low.endswith((".dll", ".dylib", ".pyd")) or ".so" in low:
                if low not in seen_names:
                    seen_names.add(low)
                    found.append(p.name)
    return sorted(found)


def _collect_binary_runtime_components(bundle_dir: pathlib.Path | None = None) -> list[dict[str, Any]]:
    scanned_files = _scan_binary_artifacts(bundle_dir=bundle_dir)
    out: list[dict[str, Any]] = []
    for item in _BINARY_RUNTIME_COMPONENTS:
        pats = tuple(item.get("patterns") or ())
        matched = [fn for fn in scanned_files if any(pat in fn.lower() for pat in pats)]
        props = [
            {"name": "openmath:ecosystem", "value": "binary-runtime"},
            {"name": "openmath:runtime_exception", "value": "true"},
            {
                "name": "openmath:detection",
                "value": "detected" if matched else "declared-wheel-notice",
            },
        ]
        if matched:
            props.append({"name": "openmath:artifact_files", "value": ", ".join(matched)})
        out.append(
            {
                "type": "library",
                "group": item["group"],
                "name": item["name"],
                "version": item["version"],
                "scope": "required",
                "description": item["description"],
                "licenses": _license_entry(item["license"]),
                "properties": props,
            }
        )
    return out


def _load_bundled_sbom_if_present() -> dict[str, Any] | None:
    """When running as a frozen binary, return the exact pre-built `bom.cdx.json` shipped in the bundle."""
    if not getattr(sys, "frozen", False):
        return None
    candidates: list[pathlib.Path] = []
    if hasattr(sys, "_MEIPASS"):
        candidates.append(pathlib.Path(getattr(sys, "_MEIPASS")).resolve() / "bom.cdx.json")
    exe_dir = pathlib.Path(sys.executable).resolve().parent
    candidates.extend([exe_dir / "bom.cdx.json", exe_dir.parent / "bom.cdx.json"])
    for cand in candidates:
        if cand.is_file():
            try:
                data = json.loads(cand.read_text(encoding="utf-8"))
                if isinstance(data, dict) and data.get("bomFormat") == "CycloneDX" and data.get("components"):
                    return data
            except Exception:
                continue
    return None


def generate_sbom(
    root_dir: str | pathlib.Path | None = None,
    *,
    include_dev: bool = False,
    include_rust_transitive: bool = True,
    include_web_transitive: bool = True,
    bundle_dir: str | pathlib.Path | None = None,
) -> dict[str, Any]:
    """Generate a complete transitive CycloneDX 1.5 JSON SBOM document for OpenMath Studio."""
    if root_dir is None and bundle_dir is None and not include_dev:
        bundled = _load_bundled_sbom_if_present()
        if bundled is not None:
            return bundled

    root = _repo_root(pathlib.Path(root_dir) if root_dir is not None else None)
    bdir = pathlib.Path(bundle_dir).resolve() if bundle_dir is not None else None
    py_comps = _collect_python_components(root, include_dev=include_dev, bundle_dir=bdir)
    rust_comps = _collect_rust_components(root, include_transitive=include_rust_transitive)
    web_comps = _collect_web_components(root, include_dev=include_dev, include_transitive=include_web_transitive)
    rt_comps = _collect_binary_runtime_components(bundle_dir=bdir)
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
