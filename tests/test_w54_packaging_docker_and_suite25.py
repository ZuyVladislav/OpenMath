"""Wave W54 tests: Production Docker/packaging audit, 25-case official suite, and fresh PERFORMANCE.md."""

from __future__ import annotations

import importlib
import json
import pathlib
import tomllib

import pytest
import yaml

import openmath
from openmath.doctor import _root_dir as doctor_root_dir
from openmath.server import _resolve_root_dir as server_root_dir
from openmath.sheet_tester import run_sheet_tests

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
EXAMPLES_DIR = REPO_ROOT / "examples"
OFFICIAL_SUITE = EXAMPLES_DIR / "official_suite.omath.test.json"


class TestDockerProductionAudit:
    def test_dockerfile_multistage_oci_nonroot_and_healthcheck(self) -> None:
        df_path = REPO_ROOT / "Dockerfile"
        assert df_path.is_file()
        txt = df_path.read_text(encoding="utf-8")

        assert "FROM node:22-alpine AS frontend-builder" in txt
        assert "FROM python:3.12-slim AS runtime" in txt
        assert 'org.opencontainers.image.licenses="Apache-2.0"' in txt
        assert "org.opencontainers.image.title=" in txt
        assert "OPENMATH_ROOT=/app" in txt
        assert "COPY schemas/ ./schemas/" in txt
        assert "COPY examples/ ./examples/" in txt
        assert "COPY --from=frontend-builder /app/web/dist ./web/dist" in txt
        assert "USER openmath" in txt
        assert "STOPSIGNAL SIGTERM" in txt
        assert "HEALTHCHECK" in txt and "/api/health" in txt
        assert "C:\\" not in txt and "F:\\" not in txt

    def test_docker_compose_hardening_and_dockerignore(self) -> None:
        compose = yaml.safe_load((REPO_ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
        svc = compose["services"]["openmath"]
        assert svc.get("init") is True
        assert "no-new-privileges:true" in (svc.get("security_opt") or [])
        assert svc["environment"]["OPENMATH_ROOT"] == "/app"
        assert "/tmp" in (svc.get("tmpfs") or [])
        assert svc["logging"]["driver"] == "json-file"
        assert "/api/health" in " ".join(svc["healthcheck"]["test"])
        assert "openmath_data" in (compose.get("volumes") or {})

        di = {
            ln.strip()
            for ln in (REPO_ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()
            if ln.strip() and not ln.strip().startswith("#")
        }
        for required in (".git", ".github", ".worktrees", ".venv", ".cache", "tests", "web/node_modules", "*.egg-info"):
            assert required in di, f"{required} missing from .dockerignore"

    def test_openmath_root_env_override_for_docker_and_wheel(
        self, tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        (tmp_path / "examples").mkdir()
        (tmp_path / "web" / "dist").mkdir(parents=True)
        monkeypatch.setenv("OPENMATH_ROOT", str(tmp_path))
        assert server_root_dir() == tmp_path
        assert doctor_root_dir() == tmp_path


class TestPackagingCompleteness:
    def test_pyproject_metadata_entrypoints_and_package_data(self) -> None:
        pyproject = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        proj = pyproject["project"]
        assert proj["name"] == "openmath-studio"
        assert proj["version"] == openmath.__version__
        assert proj["license"] == "Apache-2.0"
        assert "Repository" in proj.get("urls", {})

        # Verify console script entrypoints resolve to real callables
        scripts = proj["scripts"]
        assert scripts["openmath"] == "openmath.cli:main"
        assert scripts["openmath-mcp"] == "openmath.mcp_server:main"
        for ep_name, target in scripts.items():
            mod_name, fn_name = target.split(":")
            mod = importlib.import_module(mod_name)
            fn = getattr(mod, fn_name, None)
            assert callable(fn), f"Entrypoint {ep_name} -> {target} is not callable"

        # Package data & MANIFEST completeness
        pkg_data = pyproject["tool"]["setuptools"]["package-data"]
        assert "py.typed" in pkg_data["openmath"]
        assert "xsd/*.xsd" in pkg_data["openmath.mcdx"]

        assert (REPO_ROOT / "openmath" / "py.typed").is_file()
        xsd_files = list((REPO_ROOT / "openmath" / "mcdx" / "xsd").glob("*.xsd"))
        assert len(xsd_files) >= 4
        assert (REPO_ROOT / "schemas" / "omath.schema.json").is_file()
        assert len(list(EXAMPLES_DIR.glob("*.omath.json"))) >= 35

        manifest_txt = (REPO_ROOT / "MANIFEST.in").read_text(encoding="utf-8")
        for token in ("openmath/py.typed", "openmath/mcdx/xsd", "schemas", "examples", "THIRD_PARTY_NOTICES.md"):
            assert token in manifest_txt

    def test_setuptools_discovers_all_openmath_subpackages(self) -> None:
        expected = {
            "openmath",
            "openmath.cad",
            "openmath.engine",
            "openmath.exporters",
            "openmath.importers",
            "openmath.mcdx",
            "openmath.standards",
        }
        try:
            import setuptools

            found = set(setuptools.find_packages(where=str(REPO_ROOT), include=["openmath*"]))
        except ImportError:
            found = {
                ".".join(p.parent.relative_to(REPO_ROOT).parts)
                for p in (REPO_ROOT / "openmath").rglob("__init__.py")
            }
        assert expected.issubset(found), f"Missing subpackages: {expected - found}"


class TestOfficialSuite25AndPerformance:
    def test_official_suite_25_cases_and_125_plus_assertions_pass(self) -> None:
        raw = json.loads(OFFICIAL_SUITE.read_text(encoding="utf-8"))
        cases = raw["cases"]
        sheets = [c["sheet"] for c in cases]
        assert len(cases) >= 25
        assert len(set(sheets)) == len(cases), "Official suite must contain unique example sheets"

        for required in (
            "hertz_contact_and_heat_quench_pde.omath.json",
            "winkler_foundation_beam_fem.omath.json",
            "turbine_disk_lame_and_neuber.omath.json",
            "ev_battery_pack_and_cooling.omath.json",
            "cfrp_composite_wing_spar.omath.json",
            "electrical_cable_pue_3ph.omath.json",
            "gearbox_reducer_gost21354.omath.json",
        ):
            assert required in sheets, f"{required} missing from official_suite.omath.test.json"

        rep = run_sheet_tests([str(OFFICIAL_SUITE)])
        assert rep.ok is True, f"Suite failures: {[c.model_dump() for c in rep.cases if not c.passed]}"
        assert rep.total_cases >= 25
        assert rep.passed_cases == rep.total_cases
        assert rep.failed_cases == 0
        assert rep.total_assertions >= 125

    def test_performance_doc_matches_current_version_and_is_clean(self) -> None:
        perf_txt = (REPO_ROOT / "docs" / "PERFORMANCE.md").read_text(encoding="utf-8")
        assert f"`{openmath.__version__}`" in perf_txt
        assert "| 500 |" in perf_txt and "| 1000 |" in perf_txt
        assert "POST /api/evaluate" in perf_txt
        assert "C:\\" not in perf_txt and "F:\\" not in perf_txt and "/Users/" not in perf_txt
