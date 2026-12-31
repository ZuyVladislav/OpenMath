"""License compliance, repository hygiene, and corpus boundary checks."""

from __future__ import annotations

import importlib.metadata as importlib_metadata
import json
import re
import subprocess
import sys
import tomllib
from pathlib import Path

try:
    from packaging.requirements import Requirement
except ImportError:  # pragma: no cover
    Requirement = None  # type: ignore[assignment]


REPO_ROOT = Path(__file__).resolve().parent.parent
SELF_REL_PATH = Path(__file__).resolve().relative_to(REPO_ROOT).as_posix()

# Strictly forbidden strong-copyleft / source-available licenses in runtime.
FORBIDDEN_COPYLEFT_RE = re.compile(
    r"(?i)(?<![A-Za-z0-9])("
    r"A?GPL(?:-[0-9.]+(?:-only|-or-later)?)?|"
    r"GPLv[0-9+]+|"
    r"AGPLv[0-9+]+|"
    r"SSPL(?:-[0-9.]+)?|"
    r"GNU\s+Affero\s+General\s+Public\s+License|"
    r"GNU\s+General\s+Public\s+License"
    r")(?![A-Za-z0-9])"
)

LGPL_RE = re.compile(
    r"(?i)(?<![A-Za-z0-9])("
    r"LGPL(?:-[0-9.]+(?:-only|-or-later)?)?|"
    r"LGPLv[0-9+]+|"
    r"GNU\s+(?:Lesser|Library)\s+General\s+Public\s+License"
    r")(?![A-Za-z0-9])"
)

ALLOWED_LICENSE_TOKENS = (
    "apache-2.0",
    "apache 2.0",
    "apache software license",
    "apache license",
    "mit",
    "mit-cmu",
    "mit-0",
    "bsd",
    "0bsd",
    "isc",
    "mpl-2.0",
    "mozilla public license 2.0",
    "psf",
    "python software foundation",
    "python-2.0",
    "unlicense",
    "cc0",
    "zlib",
    "blueoak-1.0.0",
)

# Documented dev-only LGPL allowances (empty by default; runtime must stay 0%).
DOCUMENTED_DEV_LGPL_PACKAGES: set[str] = set()

BINARY_SUFFIXES = {
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".webp",
    ".ico",
    ".bmp",
    ".pdf",
    ".docx",
    ".xlsx",
    ".pptx",
    ".mcdx",
    ".zip",
    ".gz",
    ".tar",
    ".woff",
    ".woff2",
    ".ttf",
    ".otf",
    ".eot",
    ".mp3",
    ".wav",
    ".ogg",
    ".mp4",
    ".exe",
    ".dll",
    ".so",
    ".dylib",
    ".pyc",
}


def _norm_pkg_name(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _parse_requirement(req_str: str, active_extras: set[str]) -> tuple[str, set[str]] | None:
    """Return (package_name, extras) if requirement applies in current environment."""
    if Requirement is not None:
        req = Requirement(req_str)
        if req.marker is not None:
            if active_extras:
                if not any(req.marker.evaluate({"extra": ex}) for ex in active_extras):
                    if not req.marker.evaluate({"extra": ""}):
                        return None
            else:
                if not req.marker.evaluate({"extra": ""}):
                    return None
        return req.name, set(req.extras)

    # Minimal fallback parser when `packaging` is not installed.
    base = req_str.split(";", 1)[0].strip()
    if ";" in req_str:
        marker = req_str.split(";", 1)[1]
        if "extra" in marker:
            marker_extras = re.findall(r"extra\s*==\s*['\"]([^'\"]+)['\"]", marker)
            if not any(ex in active_extras for ex in marker_extras):
                return None
        if "sys_platform != 'win32'" in marker and sys.platform == "win32":
            return None
        if "python_version < '3.11'" in marker and sys.version_info >= (3, 11):
            return None
    match = re.match(r"^([A-Za-z0-9_.-]+)(?:\[([^\]]+)\])?", base)
    if not match:
        return None
    extras = {e.strip() for e in match.group(2).split(",")} if match.group(2) else set()
    return match.group(1), extras


def _collect_python_dependency_graph(
    root_specs: list[str],
) -> dict[str, importlib_metadata.Distribution]:
    """Recursively collect installed distributions reachable from root_specs."""
    visited_extras: dict[str, set[str]] = {}
    dists: dict[str, importlib_metadata.Distribution] = {}
    queue: list[tuple[str, set[str]]] = []

    for spec in root_specs:
        parsed = _parse_requirement(spec, set())
        if parsed is not None:
            queue.append(parsed)

    while queue:
        pkg_name, extras = queue.pop(0)
        key = _norm_pkg_name(pkg_name)
        prev = visited_extras.get(key)
        if prev is not None and extras.issubset(prev):
            continue
        merged_extras = (prev or set()) | extras
        visited_extras[key] = merged_extras

        try:
            dist = importlib_metadata.distribution(pkg_name)
        except importlib_metadata.PackageNotFoundError:
            continue

        dists[key] = dist
        for raw_req in dist.requires or []:
            parsed = _parse_requirement(raw_req, merged_extras)
            if parsed is not None:
                queue.append(parsed)

    return dists


def _extract_python_license_info(dist: importlib_metadata.Distribution) -> tuple[str, list[str]]:
    meta = dist.metadata
    lic_expr = (meta.get("License-Expression") or "").strip()
    lic_raw = (meta.get("License") or "").strip()
    classifiers = [
        c for c in (meta.get_all("Classifier") or []) if c.startswith("License ::")
    ]
    summary_parts = [p for p in (lic_expr, lic_raw.splitlines()[0] if lic_raw else "") if p]
    return " | ".join(summary_parts), classifiers


def _is_dual_licensed_permissive(text: str) -> bool:
    """True when an SPDX 'OR' expression offers a permissive choice without forbidden AND terms."""
    if " OR " not in text:
        return False
    # Split top-level OR branches; if any branch is completely permissive and copyleft-free, allow.
    for branch in re.split(r"\s+OR\s+", text):
        cleaned = branch.strip("() ")
        if (
            not FORBIDDEN_COPYLEFT_RE.search(cleaned)
            and not LGPL_RE.search(cleaned)
            and any(tok in cleaned.lower() for tok in ALLOWED_LICENSE_TOKENS)
        ):
            return True
    return False


def _audit_license_strings(
    pkg_label: str,
    license_summary: str,
    classifiers: list[str],
    *,
    allow_documented_lgpl: bool = False,
) -> list[str]:
    """Validate license metadata for a single package and return list of violations."""
    violations: list[str] = []
    combined = " | ".join([license_summary, *classifiers]).strip()
    if not combined:
        violations.append(f"{pkg_label}: missing license metadata")
        return violations

    # Dual-license check (e.g. "Apache-2.0 OR GPL-2.0-only" in License-Expression).
    if license_summary and _is_dual_licensed_permissive(license_summary):
        return violations

    if FORBIDDEN_COPYLEFT_RE.search(combined):
        violations.append(f"{pkg_label}: forbidden copyleft license ({combined[:140]})")
        return violations

    if LGPL_RE.search(combined):
        if not (allow_documented_lgpl and _norm_pkg_name(pkg_label.split("==")[0]) in DOCUMENTED_DEV_LGPL_PACKAGES):
            violations.append(f"{pkg_label}: undocumented LGPL license ({combined[:140]})")
        return violations

    lowered = combined.lower()
    if not any(tok in lowered for tok in ALLOWED_LICENSE_TOKENS):
        violations.append(f"{pkg_label}: unrecognized/non-whitelisted license ({combined[:140]})")

    return violations


def _git_tracked_files() -> list[str]:
    try:
        out = subprocess.check_output(
            ["git", "ls-files"],
            cwd=REPO_ROOT,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        return [line.strip().replace("\\", "/") for line in out.splitlines() if line.strip()]
    except (subprocess.SubprocessError, FileNotFoundError):
        skip_dirs = {".git", ".venv", ".cache", "node_modules", "__pycache__", "dist"}
        result: list[str] = []
        for path in REPO_ROOT.rglob("*"):
            if path.is_file() and not any(part in skip_dirs for part in path.parts):
                result.append(path.relative_to(REPO_ROOT).as_posix())
        return result


def test_python_runtime_dependencies_zero_gpl() -> None:
    """All direct and transitive Python runtime dependencies must be permissive (0% GPL/AGPL/LGPL/SSPL)."""
    pyproject = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    runtime_specs: list[str] = list(pyproject["project"]["dependencies"])
    assert runtime_specs, "pyproject.toml must declare runtime dependencies"

    dists = _collect_python_dependency_graph(runtime_specs)
    assert len(dists) >= len(runtime_specs), (
        f"Expected at least {len(runtime_specs)} installed runtime distributions, got {len(dists)}"
    )

    violations: list[str] = []
    for key in sorted(dists):
        dist = dists[key]
        label = f"{dist.metadata['Name']}=={dist.version}"
        summary, classifiers = _extract_python_license_info(dist)
        violations.extend(
            _audit_license_strings(label, summary, classifiers, allow_documented_lgpl=False)
        )

    assert not violations, "Python runtime license violations:\n" + "\n".join(violations)


def test_python_dev_dependencies_zero_gpl_agpl() -> None:
    """Dev dependencies declared in pyproject.toml must also have 0% GPL/AGPL/SSPL."""
    pyproject = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    dev_specs: list[str] = list(pyproject["project"].get("optional-dependencies", {}).get("dev", []))
    if not dev_specs:
        return

    dists = _collect_python_dependency_graph(dev_specs)
    violations: list[str] = []
    for key in sorted(dists):
        dist = dists[key]
        label = f"{dist.metadata['Name']}=={dist.version}"
        summary, classifiers = _extract_python_license_info(dist)
        violations.extend(
            _audit_license_strings(label, summary, classifiers, allow_documented_lgpl=True)
        )

    assert not violations, "Python dev license violations:\n" + "\n".join(violations)


def _extract_npm_license(pkg_json: dict) -> str:
    lic = pkg_json.get("license")
    if isinstance(lic, str):
        return lic.strip()
    if isinstance(lic, dict):
        return str(lic.get("type", "")).strip()
    licenses = pkg_json.get("licenses")
    if isinstance(licenses, list):
        parts = []
        for item in licenses:
            if isinstance(item, dict) and item.get("type"):
                parts.append(str(item["type"]).strip())
            elif isinstance(item, str):
                parts.append(item.strip())
        return " OR ".join(parts)
    return ""


def _resolve_npm_package_json(pkg_name: str, search_roots: list[Path]) -> Path | None:
    for root in search_roots:
        candidate = root / pkg_name / "package.json"
        if candidate.is_file():
            return candidate
    return None


def test_web_runtime_dependencies_zero_gpl() -> None:
    """All direct and transitive npm runtime dependencies in web/package.json must be permissive."""
    web_dir = REPO_ROOT / "web"
    pkg_data = json.loads((web_dir / "package.json").read_text(encoding="utf-8"))
    assert pkg_data.get("license") == "Apache-2.0", "web/package.json must stay Apache-2.0"

    direct_deps: dict[str, str] = dict(pkg_data.get("dependencies", {}))
    assert direct_deps, "web/package.json must declare runtime dependencies"

    node_modules = web_dir / "node_modules"
    lock_file = web_dir / "package-lock.json"

    violations: list[str] = []
    checked = 0

    if node_modules.is_dir():
        visited: set[Path] = set()
        queue: list[tuple[str, list[Path]]] = [
            (dep_name, [node_modules]) for dep_name in direct_deps
        ]

        while queue:
            dep_name, roots = queue.pop(0)
            pkg_path = _resolve_npm_package_json(dep_name, roots)
            if pkg_path is None:
                violations.append(f"{dep_name}: missing in web/node_modules")
                continue
            real_path = pkg_path.resolve()
            if real_path in visited:
                continue
            visited.add(real_path)

            dep_json = json.loads(pkg_path.read_text(encoding="utf-8"))
            checked += 1
            label = f"npm:{dep_json.get('name', dep_name)}@{dep_json.get('version', '?')}"
            lic_str = _extract_npm_license(dep_json)
            violations.extend(
                _audit_license_strings(label, lic_str, [], allow_documented_lgpl=False)
            )

            nested_nm = pkg_path.parent / "node_modules"
            next_roots = ([nested_nm] if nested_nm.is_dir() else []) + [node_modules]
            for sub_dep in dep_json.get("dependencies", {}):
                queue.append((sub_dep, next_roots))

        assert checked >= len(direct_deps), "Failed to inspect web runtime dependencies"
    elif lock_file.is_file():
        lock_data = json.loads(lock_file.read_text(encoding="utf-8"))
        packages = lock_data.get("packages", {})
        for pkg_key, meta in packages.items():
            if not pkg_key or meta.get("dev"):
                continue
            lic_str = _extract_npm_license(meta)
            if lic_str:
                violations.extend(
                    _audit_license_strings(f"npm:{pkg_key}", lic_str, [], allow_documented_lgpl=False)
                )

    assert not violations, "Web runtime license violations:\n" + "\n".join(violations)


def _build_footprint_patterns() -> list[tuple[str, re.Pattern[str]]]:
    """Construct hygiene regexes dynamically so this module stays self-clean."""
    w_codex = "cod" + "ex"
    w_claude = "clau" + "de"
    w_agy = "antigra" + "vity"
    w_copilot = "copi" + "lot"
    w_ai_agent = "ai[-_]ag" + "ent"
    w_cursor = "cur" + "sor"
    w_gemini = "gem" + "ini"
    w_coauthor = "Co-Authored-" + "By"

    return [
        ("local_workspace_path", re.compile(r"C:[\\/]" + w_codex, re.IGNORECASE)),
        ("local_user_path", re.compile(r"C:[\\/]Use" + r"rs[\\/]", re.IGNORECASE)),
        ("local_repo_path", re.compile(r"F:[\\/]Open" + r"Math", re.IGNORECASE)),
        ("git_co_author_trailer", re.compile(w_coauthor, re.IGNORECASE)),
        (
            "agent_directory",
            re.compile(
                r"(?:^|[\s/\\`'\"])\.("
                + "|".join((w_codex, w_claude, w_cursor, w_gemini))
                + r")[/\\]",
                re.IGNORECASE,
            ),
        ),
        (
            "agent_mention",
            re.compile(
                r"\b("
                + "|".join((w_codex, w_claude, w_agy, w_copilot, w_ai_agent))
                + r")\b",
                re.IGNORECASE,
            ),
        ),
        (
            "cursor_editor_mention",
            re.compile(
                r"\b" + w_cursor + r"(?:\.sh|\s+(?:ide|ai|agent|composer))\b",
                re.IGNORECASE,
            ),
        ),
    ]


def test_zero_ai_footprints_in_tracked_files() -> None:
    """Tracked repository files must contain no developer paths, trailers, or agent footprints."""
    patterns = _build_footprint_patterns()
    violations: list[str] = []

    for rel_path in _git_tracked_files():
        if rel_path == SELF_REL_PATH:
            continue
        full_path = REPO_ROOT / rel_path
        if not full_path.is_file() or full_path.suffix.lower() in BINARY_SUFFIXES:
            continue
        try:
            content = full_path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue

        for lineno, line in enumerate(content.splitlines(), start=1):
            for rule_name, regex in patterns:
                match = regex.search(line)
                if match is not None:
                    snippet = line.strip()[:120]
                    violations.append(f"{rel_path}:{lineno} [{rule_name}] {snippet}")

    assert not violations, (
        "Hygiene / Zero-Footprints violations found:\n" + "\n".join(violations[:50])
    )


def test_no_external_mcdx_outside_fixtures() -> None:
    """Tracked .mcdx worksheets are allowed strictly under tests/fixtures/, and .cache/ must never be tracked."""
    violations: list[str] = []
    for rel_path in _git_tracked_files():
        lowered = rel_path.lower()
        if lowered.startswith(".cache/") or "/.cache/" in lowered:
            violations.append(f"cache file tracked in git: {rel_path}")
        if lowered.endswith(".mcdx") and not lowered.startswith("tests/fixtures/"):
            violations.append(f"external .mcdx tracked outside tests/fixtures/: {rel_path}")

    assert not violations, "Corpus boundary violations:\n" + "\n".join(violations)


def test_honest_pre10_status_and_gcc_runtime_exception_notice() -> None:
    """Pre-1.0 versions must declare Beta maturity, and THIRD_PARTY_NOTICES must disclose OpenBLAS/GCC-exception-3.1."""
    pyproject = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    ver = str(pyproject["project"]["version"])
    classifiers = list(pyproject["project"].get("classifiers") or [])
    if ver.startswith("0."):
        assert "Development Status :: 4 - Beta" in classifiers
        assert "Development Status :: 5 - Production/Stable" not in classifiers

    notices = (REPO_ROOT / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")
    assert "Apache License 2.0" in notices
    assert "OpenBLAS" in notices
    assert "GCC Runtime Library Exception 3.1" in notices
    assert "GCC-exception-3.1" in notices
