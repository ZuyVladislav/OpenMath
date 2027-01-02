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
import base64
import datetime as _dt
import hashlib
from importlib import metadata as _imeta
import json
import marshal
import pathlib
import re
import struct
import sys
import tomllib
from typing import Any
import uuid
import zlib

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
    "openmath-units": "Apache-2.0",
    "openmath-cas": "Apache-2.0",
    "openmath-num": "Apache-2.0",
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
    "iniconfig": "MIT",
    "pygments": "BSD-2-Clause",
    "pytest": "MIT",
    "six": "MIT",
    "certifi": "MPL-2.0",
    "urllib3": "MIT",
    "requests": "Apache-2.0",
    "httpx": "BSD-3-Clause",
    "httpcore": "BSD-3-Clause",
    "jinja2": "BSD-3-Clause",
    "markupsafe": "BSD-3-Clause",
    "pytz": "MIT",
    "tzdata": "Apache-2.0",
    "python-dateutil": "Apache-2.0 OR BSD-3-Clause",
    "openpyxl": "MIT",
    "et-xmlfile": "MIT",
}

_MODULE_TO_DIST_FALLBACK: dict[str, str] = {
    "yaml": "pyyaml",
    "dotenv": "python-dotenv",
    "pil": "pillow",
    "dateutil": "python-dateutil",
    "pkg_resources": "setuptools",
    "multipart": "python-multipart",
    "python_multipart": "python-multipart",
    "openmath_excel": "openmath-excel",
    "openmath_fem": "openmath-fem",
    "openmath_units": "openmath-units",
    "openmath_cas": "openmath-cas",
    "openmath_num": "openmath-num",
    "_pytest": "pytest",
    "pytest": "pytest",
    "pygments": "pygments",
    "iniconfig": "iniconfig",
    "pluggy": "pluggy",
    "colorama": "colorama",
    "watchfiles": "watchfiles",
    "httptools": "httptools",
    "packaging": "packaging",
    "lxml": "lxml",
    "cryptography": "cryptography",
    "cffi": "cffi",
    "_cffi_backend": "cffi",
    "pycparser": "pycparser",
    "charset_normalizer": "charset-normalizer",
}

_RUST_CORE_LICENSES: dict[str, str] = {
    "openmath-excel": "Apache-2.0",
    "openmath-fem": "Apache-2.0",
    "openmath-units": "Apache-2.0",
    "openmath-cas": "Apache-2.0",
    "openmath-num": "Apache-2.0",
    "openmath-desktop": "Apache-2.0",
    "ironcalc_base": "MIT OR Apache-2.0",
    "petgraph": "MIT OR Apache-2.0",
    "ssfmt": "MIT OR Apache-2.0",
    "pyo3": "MIT OR Apache-2.0",
    "serde": "MIT OR Apache-2.0",
    "serde_json": "MIT OR Apache-2.0",
    "anyhow": "MIT OR Apache-2.0",
    "faer": "MIT",
    "rayon": "MIT OR Apache-2.0",
    "tauri": "MIT OR Apache-2.0",
    "wry": "MIT OR Apache-2.0",
    "tao": "Apache-2.0",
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
        "runtime_exception": True,
    },
    {
        "name": "OpenSSL",
        "version": "bundled",
        "license": "Apache-2.0",
        "description": "OpenSSL cryptographic and TLS shared libraries (libcrypto/libssl) bundled with Python runtime.",
        "group": "openssl-runtime",
        "patterns": ("libcrypto", "libssl"),
        "runtime_exception": False,
    },
    {
        "name": "libffi",
        "version": "bundled",
        "license": "MIT",
        "description": "Foreign Function Interface library bundled with CPython/CFFI runtime.",
        "group": "cpython-runtime",
        "patterns": ("libffi",),
        "runtime_exception": False,
    },
    {
        "name": "CPython",
        "version": ".".join(str(x) for x in sys.version_info[:3]),
        "license": "PSF-2.0",
        "description": "CPython interpreter shared runtime library bundled in standalone desktop distribution.",
        "group": "cpython-runtime",
        "patterns": ("python31", "python3."),
        "runtime_exception": False,
    },
    {
        "name": "Visual C++ Runtime",
        "version": "14.x",
        "license": "LicenseRef-Microsoft-VC-Redistributable",
        "description": "Microsoft Visual C++ C/C++ redistributable runtime DLLs bundled for Windows x64 binaries.",
        "group": "windows-runtime",
        "patterns": ("vcruntime140", "msvcp140", "concrt140"),
        "runtime_exception": False,
    },
    {
        "name": "libgfortran",
        "version": "wheel-bundled",
        "license": "GPL-3.0-or-later WITH GCC-exception-3.1",
        "description": "GCC Fortran runtime library bundled in SciPy binary wheels under GCC Runtime Library Exception 3.1.",
        "group": "gcc-runtime",
        "patterns": ("gfortran",),
        "runtime_exception": True,
    },
    {
        "name": "libgcc",
        "version": "wheel-bundled",
        "license": "GPL-3.0-or-later WITH GCC-exception-3.1",
        "description": "GCC low-level runtime support library bundled in NumPy/SciPy wheels under GCC Runtime Library Exception 3.1.",
        "group": "gcc-runtime",
        "patterns": ("libgcc",),
        "runtime_exception": True,
    },
    {
        "name": "libquadmath",
        "version": "wheel-bundled",
        "license": "LGPL-2.1-or-later",
        "description": "GCC quad-precision math runtime library dynamically linked in SciPy binary wheels.",
        "group": "gcc-runtime",
        "patterns": ("quadmath",),
        "runtime_exception": True,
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


def _sha256_file(path: pathlib.Path) -> str | None:
    try:
        h = hashlib.sha256()
        with path.open("rb") as fh:
            for chunk in iter(lambda: fh.read(65536), b""):
                h.update(chunk)
        return h.hexdigest()
    except OSError:
        return None


def _sri_to_cdx_hash(integrity: str) -> dict[str, str] | None:
    """Convert npm package-lock SRI string (`sha512-...` or `sha256-...`) to CycloneDX hash entry."""
    s = (integrity or "").strip()
    for prefix, alg in (("sha512-", "SHA-512"), ("sha384-", "SHA-384"), ("sha256-", "SHA-256")):
        if s.startswith(prefix):
            try:
                raw = base64.b64decode(s[len(prefix) :])
                return {"alg": alg, "content": raw.hex()}
            except Exception:
                return None
    return None


def _detect_openssl_version(paths: list[pathlib.Path]) -> str | None:
    pat = re.compile(rb"OpenSSL\s+(\d+\.\d+\.\d+[a-z0-9.\-]*)")
    for p in paths:
        if "libcrypto" not in p.name.lower():
            continue
        try:
            data = p.read_bytes()
        except OSError:
            continue
        m = pat.search(data)
        if m:
            return m.group(1).decode("ascii", errors="ignore")
    return None


def _extract_pyz_top_level_modules(bundle_dir: pathlib.Path) -> set[str]:
    """Read embedded PyInstaller PYZ archive inside frozen backend EXE (without executing it) + `_internal` files."""
    mods: set[str] = set()
    exe_candidates = [
        bundle_dir / "openmath-backend.exe",
        bundle_dir / "openmath-backend" / "openmath-backend.exe",
        bundle_dir / "openmath-backend",
    ]
    exe_path = next((p for p in exe_candidates if p.is_file()), None)
    if exe_path is not None:
        extracted = False
        try:
            from PyInstaller.archive.readers import CArchiveReader  # type: ignore[import-not-found]

            arch = CArchiveReader(str(exe_path))
            for name in arch.toc:
                if name.lower().endswith(".pyz"):
                    pyz = arch.open_embedded_archive(name)
                    for mod_name in pyz.toc:
                        top = str(mod_name).split(".", 1)[0]
                        if top:
                            mods.add(top)
                    extracted = True
        except Exception:
            extracted = False
        if not extracted:
            # Zero-dependency binary fallback for PyInstaller CArchive + PYZ TOC
            try:
                blob = exe_path.read_bytes()
                magic = b"MEI\x0c\x0b\x0a\x0b\x0e"
                pos = blob.rfind(magic)
                if pos != -1 and pos + 24 <= len(blob):
                    pkg_len, toc_off, toc_len = struct.unpack("!iii", blob[pos + 8 : pos + 20])
                    pkg_start = pos + 88 - pkg_len
                    if pkg_start < 0 or pkg_start + toc_off + toc_len > len(blob):
                        pkg_start = pos + 24 - pkg_len
                    if 0 <= pkg_start and pkg_start + toc_off + toc_len <= len(blob):
                        cur = pkg_start + toc_off
                        end = cur + toc_len
                        while cur + 18 <= end:
                            entry_len, dpos, dlen, ulen, flag, typcd = struct.unpack("!iiiiBc", blob[cur : cur + 18])
                            if entry_len <= 18 or cur + entry_len > end:
                                break
                            ename = blob[cur + 18 : cur + entry_len].split(b"\x00", 1)[0].decode("utf-8", errors="ignore")
                            cur += entry_len
                            if typcd == b"z" or ename.lower().endswith(".pyz"):
                                zdata = blob[pkg_start + dpos : pkg_start + dpos + dlen]
                                if flag:
                                    zdata = zlib.decompress(zdata)
                                if zdata[:4] == b"PYZ\x00" and len(zdata) >= 12:
                                    pyz_toc_off = struct.unpack("!I", zdata[8:12])[0]
                                    pyz_toc = marshal.loads(zdata[pyz_toc_off:])
                                    entries_iter = pyz_toc.keys() if isinstance(pyz_toc, dict) else (e[0] for e in pyz_toc)
                                    for mn in entries_iter:
                                        top = str(mn).split(".", 1)[0]
                                        if top:
                                            mods.add(top)
            except Exception:
                pass

    # Also scan unpacked top-level packages / native .pyd extensions inside `_internal`
    internal_candidates = [
        bundle_dir / "_internal",
        bundle_dir / "openmath-backend" / "_internal",
        bundle_dir,
    ]
    for idir in internal_candidates:
        if not idir.is_dir():
            continue
        for child in idir.iterdir():
            if child.is_dir() and not child.name.endswith(".dist-info"):
                mods.add(child.name)
            elif child.is_file() and child.name.lower().endswith(".pyd"):
                stem = child.name.split(".", 1)[0]
                if stem:
                    mods.add(stem)
    return mods


def _dist_record_sha256(dist: _imeta.Distribution) -> str | None:
    """Compute a deterministic SHA-256 digest of a distribution's RECORD or METADATA file when present."""
    for fname in ("RECORD", "METADATA"):
        try:
            txt = dist.read_text(fname)
            if txt:
                return hashlib.sha256(txt.encode("utf-8", errors="replace")).hexdigest()
        except Exception:
            continue
    return None


def _collect_python_components(
    root: pathlib.Path,
    *,
    include_dev: bool = False,
    bundle_dir: pathlib.Path | None = None,
) -> tuple[list[dict[str, Any]], dict[str, set[str]], set[str]]:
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
    # Include compiled native extensions if present in environment or crates/
    for native_pkg in ("openmath-excel", "openmath-fem", "openmath-units", "openmath-cas", "openmath-num"):
        if (root / "crates" / native_pkg / "Cargo.toml").is_file():
            direct_names.add(native_pkg)

    # Scan either exact bundle_dir (*.dist-info inside frozen delivery) or full installed environment
    installed: dict[str, _imeta.Distribution] = {}
    bundle_dists: dict[str, _imeta.Distribution] = {}
    if bundle_dir is not None and bundle_dir.is_dir():
        search_paths = [str(bundle_dir)]
        for sub_rel in ("_internal", "openmath-backend", "openmath-backend/_internal"):
            sub_p = bundle_dir / sub_rel
            if sub_p.is_dir():
                search_paths.append(str(sub_p))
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

    # Map actual frozen PyInstaller PYZ / _internal modules back to real PyPI distributions!
    pyz_discovered: set[str] = set()
    if bundle_dir is not None and bundle_dir.is_dir():
        stdlib_names = set(getattr(sys, "stdlib_module_names", set())) | {"openmath", "pyiboot01_bootstrap", "pyimod01_archive", "pyimod02_importers", "pyimod03_ctypes", "pyimod04_pywin32"}
        pkg_to_dists: dict[str, list[str]] = {}
        try:
            for mod_top, dist_names in _imeta.packages_distributions().items():
                pkg_to_dists[mod_top.lower()] = [_normalize_pkg_name(dn) for dn in dist_names]
        except Exception:
            pass
        for top_mod in _extract_pyz_top_level_modules(bundle_dir):
            if top_mod in stdlib_names or top_mod.startswith(("pyi_", "pyimod", "_pyi_")):
                continue
            low_m = top_mod.lower()
            mapped = pkg_to_dists.get(low_m, [])
            if not mapped and low_m in _MODULE_TO_DIST_FALLBACK:
                mapped = [_MODULE_TO_DIST_FALLBACK[low_m]]
            if not mapped and _normalize_pkg_name(top_mod) in installed:
                mapped = [_normalize_pkg_name(top_mod)]
            for dn in mapped:
                if dn not in ("openmath-studio", "openmath"):
                    pyz_discovered.add(dn)

    # Build full transitive dependency closure via BFS over Requires-Dist
    seeds = direct_names | (dev_names if include_dev else set())
    discovered: set[str] = set(seeds) | set(bundle_dists.keys()) | pyz_discovered
    dep_edges: dict[str, set[str]] = {}
    queue: deque[str] = deque(sorted(discovered))
    while queue:
        cur = queue.popleft()
        dist = installed.get(cur)
        if dist is None:
            continue
        cur_deps: set[str] = set()
        for req in dist.requires or []:
            dep_nm = _parse_req_name(req, include_extras=include_dev)
            if dep_nm and dep_nm in installed and dep_nm != cur:
                cur_deps.add(dep_nm)
                if dep_nm not in discovered:
                    discovered.add(dep_nm)
                    queue.append(dep_nm)
        if cur_deps:
            dep_edges[cur] = cur_deps

    # Drop optional native crates only if neither bundled nor installed nor present in crates/
    for opt_native in ("openmath-fem", "openmath-units", "openmath-cas", "openmath-num"):
        if (
            opt_native in discovered
            and opt_native not in installed
            and opt_native not in pyz_discovered
            and not (root / "crates" / opt_native / "Cargo.toml").is_file()
        ):
            discovered.discard(opt_native)

    components: list[dict[str, Any]] = []
    name_to_ref: dict[str, str] = {}
    direct_refs: set[str] = set()
    for pkg in sorted(discovered):
        dist = installed.get(pkg)
        ver = dist.version if dist is not None else "declared"
        spdx = (
            _infer_spdx_from_metadata(dist, _CORE_PYTHON_LICENSES.get(pkg, "UNKNOWN"))
            if dist is not None
            else _CORE_PYTHON_LICENSES.get(pkg, "UNKNOWN")
        )
        is_direct = pkg in direct_names or (include_dev and pkg in dev_names)
        scope = "optional" if (pkg in dev_names and pkg not in direct_names and pkg not in bundle_dists and pkg not in pyz_discovered) else "required"
        purl = f"pkg:pypi/{pkg}@{ver}"
        name_to_ref[pkg] = purl
        if is_direct or pkg in pyz_discovered:
            direct_refs.add(purl)
        props = [
            {"name": "openmath:ecosystem", "value": "python"},
            {"name": "openmath:direct", "value": "true" if is_direct else "false"},
        ]
        if pkg in bundle_dists:
            props.append({"name": "openmath:bundled_dist_info", "value": "true"})
        if pkg in pyz_discovered:
            props.append({"name": "openmath:bundled_in_pyz", "value": "true"})
        comp_obj: dict[str, Any] = {
            "type": "library",
            "bom-ref": purl,
            "name": pkg,
            "version": ver,
            "scope": scope,
            "purl": purl,
            "licenses": _license_entry(spdx),
            "properties": props,
        }
        rec_sha = _dist_record_sha256(dist) if dist is not None else None
        if rec_sha:
            comp_obj["hashes"] = [{"alg": "SHA-256", "content": rec_sha}]
        components.append(comp_obj)

    ref_deps: dict[str, set[str]] = {}
    for src_pkg, targets in dep_edges.items():
        if src_pkg in name_to_ref:
            ref_deps[name_to_ref[src_pkg]] = {name_to_ref[t] for t in targets if t in name_to_ref}
    return components, ref_deps, direct_refs


def _collect_rust_components(
    root: pathlib.Path,
    *,
    include_transitive: bool = True,
) -> tuple[list[dict[str, Any]], dict[str, set[str]], set[str]]:
    crates_root = root / "crates"
    crate_dirs: list[tuple[str, pathlib.Path]] = []
    if crates_root.is_dir():
        for sub in sorted(crates_root.iterdir()):
            if sub.is_dir() and ((sub / "Cargo.lock").is_file() or (sub / "Cargo.toml").is_file()):
                crate_dirs.append((sub.name, sub))
    # Include Tauri Desktop Rust lockfile (`desktop/src-tauri/Cargo.lock`)!
    tauri_dir = root / "desktop" / "src-tauri"
    if tauri_dir.is_dir() and ((tauri_dir / "Cargo.lock").is_file() or (tauri_dir / "Cargo.toml").is_file()):
        crate_dirs.append(("desktop-tauri", tauri_dir))

    components: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    ref_deps: dict[str, set[str]] = {}
    direct_refs: set[str] = set()

    for crate_label, crate_dir in crate_dirs:
        cargo_toml = crate_dir / "Cargo.toml"
        cargo_lock = crate_dir / "Cargo.lock"
        if cargo_lock.is_file():
            lock_data = tomllib.loads(cargo_lock.read_text(encoding="utf-8"))
            lock_pkgs = lock_data.get("package", [])
            # Build lookup for resolving `dependencies` entries like `"serde"` or `"syn 2.0.119"`
            by_name_vers: dict[str, list[str]] = {}
            for pkg in lock_pkgs:
                nm = str(pkg.get("name") or "").strip()
                vr = str(pkg.get("version") or "").strip()
                if nm and vr:
                    by_name_vers.setdefault(nm, []).append(vr)

            for pkg in lock_pkgs:
                name = str(pkg.get("name") or "").strip()
                version = str(pkg.get("version") or "").strip()
                if not name or not version:
                    continue
                is_core = name in _RUST_CORE_LICENSES or name == crate_label
                if not include_transitive and not is_core:
                    continue
                purl = f"pkg:cargo/{name}@{version}"
                if is_core:
                    direct_refs.add(purl)
                # Parse Cargo.lock dependencies for CycloneDX dependency graph
                dep_refs_i: set[str] = set()
                for dep_spec in pkg.get("dependencies", []) or []:
                    parts = str(dep_spec).split()
                    if not parts:
                        continue
                    d_name = parts[0]
                    d_ver = parts[1] if len(parts) >= 2 and parts[1][0].isdigit() else (by_name_vers.get(d_name, [""])[0])
                    if d_name and d_ver:
                        dep_refs_i.add(f"pkg:cargo/{d_name}@{d_ver}")
                if dep_refs_i:
                    ref_deps.setdefault(purl, set()).update(dep_refs_i)

                key = (name, version)
                if key in seen:
                    continue
                seen.add(key)
                spdx = _RUST_CORE_LICENSES.get(name) or _RUST_TRANSITIVE_LICENSES.get(name, "MIT OR Apache-2.0")
                comp_obj: dict[str, Any] = {
                    "type": "library",
                    "bom-ref": purl,
                    "name": name,
                    "version": version,
                    "scope": "required",
                    "purl": purl,
                    "licenses": _license_entry(spdx),
                    "properties": [
                        {"name": "openmath:ecosystem", "value": "rust"},
                        {"name": "openmath:crate", "value": crate_label},
                        {"name": "openmath:direct", "value": "true" if is_core else "false"},
                    ],
                }
                cksum = str(pkg.get("checksum") or "").strip()
                if len(cksum) == 64:
                    comp_obj["hashes"] = [{"alg": "SHA-256", "content": cksum}]
                components.append(comp_obj)
        elif cargo_toml.is_file():
            toml_data = tomllib.loads(cargo_toml.read_text(encoding="utf-8"))
            pkg_meta = toml_data.get("package", {})
            own_name = str(pkg_meta.get("name") or crate_label)
            own_ver = str(pkg_meta.get("version") or __version__)
            own_purl = f"pkg:cargo/{own_name}@{own_ver}"
            direct_refs.add(own_purl)
            if (own_name, own_ver) not in seen:
                seen.add((own_name, own_ver))
                components.append(
                    {
                        "type": "library",
                        "bom-ref": own_purl,
                        "name": own_name,
                        "version": own_ver,
                        "scope": "required",
                        "purl": own_purl,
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
                dpurl = f"pkg:cargo/{dep_name}@{ver}"
                ref_deps.setdefault(own_purl, set()).add(dpurl)
                if (dep_name, ver) in seen:
                    continue
                seen.add((dep_name, ver))
                spdx = _RUST_CORE_LICENSES.get(dep_name) or _RUST_TRANSITIVE_LICENSES.get(dep_name, "MIT OR Apache-2.0")
                components.append(
                    {
                        "type": "library",
                        "bom-ref": dpurl,
                        "name": dep_name,
                        "version": ver,
                        "scope": "required",
                        "purl": dpurl,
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
                purl = f"pkg:cargo/{name}@{ver}"
                direct_refs.add(purl)
                components.append(
                    {
                        "type": "library",
                        "bom-ref": purl,
                        "name": name,
                        "version": ver,
                        "scope": "required",
                        "purl": purl,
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

    return components, ref_deps, direct_refs


def _collect_web_components(
    root: pathlib.Path,
    *,
    include_dev: bool = False,
    include_transitive: bool = True,
) -> tuple[list[dict[str, Any]], dict[str, set[str]], set[str]]:
    web_dir = root / "web"
    pkg_json_path = web_dir / "package.json"
    lock_json_path = web_dir / "package-lock.json"
    if not pkg_json_path.is_file():
        return [], {}, set()

    pkg_data = json.loads(pkg_json_path.read_text(encoding="utf-8"))
    deps: dict[str, str] = dict(pkg_data.get("dependencies") or {})
    dev_deps: dict[str, str] = dict(pkg_data.get("devDependencies") or {}) if include_dev else {}

    components: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    ref_deps: dict[str, set[str]] = {}
    direct_refs: set[str] = set()

    if lock_json_path.is_file() and include_transitive:
        lock_data = json.loads(lock_json_path.read_text(encoding="utf-8"))
        packages_map = lock_data.get("packages") or {}
        name_to_ref: dict[str, str] = {}
        raw_entries: list[tuple[str, str, dict[str, Any], bool]] = []
        for k, info in sorted(packages_map.items()):
            if not k or not isinstance(info, dict) or not k.startswith("node_modules/"):
                continue
            is_dev_pkg = bool(info.get("dev"))
            if is_dev_pkg and not include_dev:
                continue
            nm_parts = k.split("node_modules/")
            pkg_name = nm_parts[-1].strip("/")
            if not pkg_name:
                continue
            ver = str(info.get("version") or "0.0.0").lstrip("^~")
            if (pkg_name, ver) in seen:
                continue
            seen.add((pkg_name, ver))
            purl = f"pkg:npm/{pkg_name}@{ver}"
            name_to_ref.setdefault(pkg_name, purl)
            raw_entries.append((pkg_name, ver, info, is_dev_pkg))

        for pkg_name, ver, info, is_dev_pkg in raw_entries:
            purl = f"pkg:npm/{pkg_name}@{ver}"
            spdx = str(info.get("license") or _WEB_KNOWN_LICENSES.get(pkg_name, "MIT"))
            is_direct = pkg_name in deps or (include_dev and pkg_name in dev_deps)
            if is_direct:
                direct_refs.add(purl)
            scope = "optional" if is_dev_pkg else "required"
            comp_obj: dict[str, Any] = {
                "type": "library",
                "bom-ref": purl,
                "name": pkg_name,
                "version": ver,
                "scope": scope,
                "purl": purl,
                "licenses": _license_entry(spdx),
                "properties": [
                    {"name": "openmath:ecosystem", "value": "web"},
                    {"name": "openmath:direct", "value": "true" if is_direct else "false"},
                ],
            }
            sri_h = _sri_to_cdx_hash(str(info.get("integrity") or ""))
            if sri_h is not None:
                comp_obj["hashes"] = [sri_h]
            components.append(comp_obj)
            sub_deps = info.get("dependencies") or {}
            if isinstance(sub_deps, dict) and sub_deps:
                ref_deps[purl] = {name_to_ref[dn] for dn in sub_deps if dn in name_to_ref}

        if components:
            return components, ref_deps, direct_refs

    # Fallback to package.json direct dependencies when lockfile is absent
    for name in sorted(set(deps.keys()) | set(dev_deps.keys())):
        ver = str(deps.get(name) or dev_deps.get(name) or "0.0.0").lstrip("^~")
        spdx = _WEB_KNOWN_LICENSES.get(name, "MIT")
        scope = "required" if name in deps else "optional"
        purl = f"pkg:npm/{name}@{ver}"
        direct_refs.add(purl)
        components.append(
            {
                "type": "library",
                "bom-ref": purl,
                "name": name,
                "version": ver,
                "scope": scope,
                "purl": purl,
                "licenses": _license_entry(spdx),
                "properties": [
                    {"name": "openmath:ecosystem", "value": "web"},
                    {"name": "openmath:direct", "value": "true"},
                ],
            }
        )
    return components, ref_deps, direct_refs


def _scan_binary_artifacts(bundle_dir: pathlib.Path | None = None) -> list[pathlib.Path]:
    """Scan actual native DLL/SO/DYLIB/PYD files in `bundle_dir` or installed numpy/scipy wheel libs."""
    found: list[pathlib.Path] = []
    scan_roots: list[pathlib.Path] = []
    if bundle_dir is not None and bundle_dir.is_dir():
        scan_roots.append(bundle_dir)
    elif getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        scan_roots.append(pathlib.Path(getattr(sys, "_MEIPASS")).resolve())
    else:
        for mod_name in ("numpy", "scipy", "openmath_excel", "openmath_fem", "openmath_units", "openmath_cas", "openmath_num"):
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
        for p in sorted(rdir.rglob("*")):
            if not p.is_file():
                continue
            low = p.name.lower()
            if low.endswith((".dll", ".dylib", ".pyd")) or ".so" in low:
                if low not in seen_names:
                    seen_names.add(low)
                    found.append(p)
    return found


def _collect_binary_runtime_components(
    bundle_dir: pathlib.Path | None = None,
) -> tuple[list[dict[str, Any]], set[str]]:
    scanned_paths = _scan_binary_artifacts(bundle_dir=bundle_dir)
    out: list[dict[str, Any]] = []
    direct_refs: set[str] = set()
    has_concrete_bundle = bundle_dir is not None and bundle_dir.is_dir()

    for item in _BINARY_RUNTIME_COMPONENTS:
        pats = tuple(item.get("patterns") or ())
        matched_paths = [p for p in scanned_paths if any(pat in p.name.lower() for pat in pats)]
        # When inspecting a concrete delivery bundle, emit ONLY components actually present in the bundle
        # (never phantom `declared-wheel-notice` entries without matching files!).
        if has_concrete_bundle and not matched_paths:
            continue
        if not has_concrete_bundle and not matched_paths and not item.get("runtime_exception", False):
            continue

        version_val = str(item["version"])
        if item["name"] == "OpenSSL" and matched_paths:
            ossl_ver = _detect_openssl_version(matched_paths)
            if ossl_ver:
                version_val = ossl_ver

        bom_ref = f"pkg:generic/{_normalize_pkg_name(item['name'])}@{version_val}"
        direct_refs.add(bom_ref)
        props = [
            {"name": "openmath:ecosystem", "value": "binary-runtime"},
            {"name": "openmath:runtime_exception", "value": "true" if item.get("runtime_exception") else "false"},
            {
                "name": "openmath:detection",
                "value": "detected" if matched_paths else "declared-wheel-notice",
            },
        ]
        if matched_paths:
            props.append({"name": "openmath:artifact_files", "value": ", ".join(p.name for p in matched_paths)})
        comp_obj: dict[str, Any] = {
            "type": "library",
            "bom-ref": bom_ref,
            "group": item["group"],
            "name": item["name"],
            "version": version_val,
            "scope": "required",
            "description": item["description"],
            "licenses": _license_entry(item["license"]),
            "properties": props,
        }
        if matched_paths:
            sha_hex = _sha256_file(matched_paths[0])
            if sha_hex:
                comp_obj["hashes"] = [{"alg": "SHA-256", "content": sha_hex}]
        out.append(comp_obj)
    return out, direct_refs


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
    py_comps, py_deps, py_direct = _collect_python_components(root, include_dev=include_dev, bundle_dir=bdir)
    rust_comps, rust_deps, rust_direct = _collect_rust_components(root, include_transitive=include_rust_transitive)
    web_comps, web_deps, web_direct = _collect_web_components(
        root, include_dev=include_dev, include_transitive=include_web_transitive
    )
    rt_comps, rt_direct = _collect_binary_runtime_components(bundle_dir=bdir)
    all_comps = py_comps + rust_comps + web_comps + rt_comps

    valid_refs = {str(c.get("bom-ref")) for c in all_comps if c.get("bom-ref")}
    app_ref = f"pkg:pypi/openmath-studio@{__version__}"
    app_direct_deps = sorted((py_direct | rust_direct | web_direct | rt_direct) & valid_refs)

    merged_deps: dict[str, set[str]] = {}
    for dmap in (py_deps, rust_deps, web_deps):
        for src_r, tgts in dmap.items():
            if src_r in valid_refs:
                clean_tgts = {t for t in tgts if t in valid_refs and t != src_r}
                if clean_tgts:
                    merged_deps.setdefault(src_r, set()).update(clean_tgts)

    dependencies_section: list[dict[str, Any]] = [
        {"ref": app_ref, "dependsOn": app_direct_deps}
    ]
    for ref_key in sorted(merged_deps.keys()):
        dependencies_section.append({"ref": ref_key, "dependsOn": sorted(merged_deps[ref_key])})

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
                "bom-ref": app_ref,
                "name": "openmath-studio",
                "version": __version__,
                "licenses": [{"license": {"id": "Apache-2.0"}}],
                "purl": app_ref,
            },
        },
        "components": all_comps,
        "dependencies": dependencies_section,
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
