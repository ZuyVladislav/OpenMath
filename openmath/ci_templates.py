"""CI/CD pipeline template generator for engineering design bureaus (`openmath ci-init`).

Generates production-ready GitHub Actions (`.github/workflows/openmath-check.yml`) and
GitLab CI (`.gitlab-ci.yml`) pipelines that automatically execute:
1. `openmath lint --strict` — dimensional & formula hygiene verification
2. `openmath test --junit-xml` — regression test suite with JUnit XML reporting
3. `openmath audit` — quality grading (Grade A/B) and Design Checks verification
4. `openmath bundle` — automated publishing of PDF, DOCX (OMML), and GOST BOM deliverables

Pure Python, zero external or GPL dependencies.
"""

from __future__ import annotations

import pathlib
from typing import Any, Literal

CI_PROVIDERS: tuple[str, ...] = ("github", "gitlab")


def render_github_actions_workflow(
    *,
    python_version: str = "3.11",
    sheets_dir: str = "calculations",
    suite_path: str = "calculations/suite.omath.test.json",
    bundle_dir: str = "dist/openmath-bundle",
    project_name: str = "Engineering Calculations",
) -> str:
    """Render a ready-to-run `.github/workflows/openmath-check.yml` workflow."""
    s_dir = sheets_dir.strip().rstrip("/") or "calculations"
    return f"""name: OpenMath Engineering Verification

on:
  push:
    branches: [main, master]
  pull_request:
  workflow_dispatch:

concurrency:
  group: openmath-check-${{{{ github.ref }}}}
  cancel-in-progress: true

jobs:
  verify-calculations:
    name: Lint, Test, Audit & Bundle ({project_name})
    runs-on: ubuntu-latest
    timeout-minutes: 20

    steps:
      - name: Checkout repository
        uses: actions/checkout@v4

      - name: Set up Python {python_version}
        uses: actions/setup-python@v5
        with:
          python-version: "{python_version}"
          cache: pip

      - name: Install OpenMath CLI
        run: |
          python -m pip install --upgrade pip
          if [ -f pyproject.toml ]; then
            pip install -e .
          else
            pip install openmath
          fi

      - name: Strict engineering lint
        run: |
          shopt -s nullglob
          SHEETS=({s_dir}/*.omath.json {s_dir}/*.mcdx)
          if [ ${{#SHEETS[@]}} -eq 0 ]; then
            echo "No calculation sheets found in {s_dir}/"
            exit 0
          fi
          for f in "${{SHEETS[@]}}"; do
            echo "Linting $f ..."
            openmath lint --strict "$f"
          done

      - name: Run calculation regression tests (JUnit XML)
        run: |
          mkdir -p reports
          if [ -f "{suite_path}" ]; then
            openmath test "{suite_path}" --junit-xml reports/openmath-junit.xml
          else
            echo "Suite file {suite_path} not found; skipping openmath test."
          fi

      - name: Audit calculation quality & Design Checks
        run: |
          shopt -s nullglob
          for f in {s_dir}/*.omath.json {s_dir}/*.mcdx; do
            echo "Auditing $f ..."
            openmath audit "$f"
          done

      - name: Build project bundle (PDF, DOCX, GOST BOM)
        run: |
          if [ -d "{s_dir}" ]; then
            openmath bundle "{s_dir}" --out-dir "{bundle_dir}" --title "{project_name}" --formats pdf,docx,bom
          fi

      - name: Upload JUnit report & engineering deliverables
        if: always()
        uses: actions/upload-artifact@v4
        with:
          name: openmath-engineering-deliverables
          path: |
            reports/
            {bundle_dir}/
          if-no-files-found: ignore
"""


def render_gitlab_ci_config(
    *,
    python_version: str = "3.11",
    sheets_dir: str = "calculations",
    suite_path: str = "calculations/suite.omath.test.json",
    bundle_dir: str = "dist/openmath-bundle",
    project_name: str = "Engineering Calculations",
) -> str:
    """Render a ready-to-run `.gitlab-ci.yml` pipeline for GitLab engineering repositories."""
    s_dir = sheets_dir.strip().rstrip("/") or "calculations"
    return f"""stages:
  - lint
  - test
  - audit
  - bundle

default:
  image: python:{python_version}-slim
  cache:
    key: openmath-pip-cache
    paths:
      - .cache/pip
  before_script:
    - export PIP_CACHE_DIR="$CI_PROJECT_DIR/.cache/pip"
    - python -m pip install --upgrade pip
    - if [ -f pyproject.toml ]; then pip install -e .; else pip install openmath; fi

openmath-lint:
  stage: lint
  script:
    - |
      for f in {s_dir}/*.omath.json {s_dir}/*.mcdx; do
        [ -e "$f" ] || continue
        echo "Linting $f ..."
        openmath lint --strict "$f"
      done

openmath-test:
  stage: test
  script:
    - mkdir -p reports
    - |
      if [ -f "{suite_path}" ]; then
        openmath test "{suite_path}" --junit-xml reports/openmath-junit.xml
      else
        echo "Suite file {suite_path} not found; skipping openmath test."
      fi
  artifacts:
    when: always
    paths:
      - reports/openmath-junit.xml
    reports:
      junit: reports/openmath-junit.xml

openmath-audit:
  stage: audit
  script:
    - |
      for f in {s_dir}/*.omath.json {s_dir}/*.mcdx; do
        [ -e "$f" ] || continue
        echo "Auditing $f ..."
        openmath audit "$f"
      done

openmath-bundle:
  stage: bundle
  script:
    - |
      if [ -d "{s_dir}" ]; then
        openmath bundle "{s_dir}" --out-dir "{bundle_dir}" --title "{project_name}" --formats pdf,docx,bom
      fi
  artifacts:
    when: always
    expire_in: 30 days
    paths:
      - {bundle_dir}/
"""


def default_ci_output_path(provider: str) -> pathlib.Path:
    p = (provider or "").strip().lower()
    if p == "github":
        return pathlib.Path(".github/workflows/openmath-check.yml")
    if p == "gitlab":
        return pathlib.Path(".gitlab-ci.yml")
    raise ValueError(f"Unsupported CI provider '{provider}'. Expected one of: {', '.join(CI_PROVIDERS)}.")


def generate_ci_config(
    provider: Literal["github", "gitlab"] | str,
    output_path: str | pathlib.Path | None = None,
    *,
    python_version: str = "3.11",
    sheets_dir: str = "calculations",
    suite_path: str = "calculations/suite.omath.test.json",
    bundle_dir: str = "dist/openmath-bundle",
    project_name: str = "Engineering Calculations",
    write: bool = True,
) -> dict[str, Any]:
    """Render and optionally write a GitHub Actions or GitLab CI verification pipeline."""
    prov = (provider or "").strip().lower()
    if prov == "github":
        content = render_github_actions_workflow(
            python_version=python_version,
            sheets_dir=sheets_dir,
            suite_path=suite_path,
            bundle_dir=bundle_dir,
            project_name=project_name,
        )
    elif prov == "gitlab":
        content = render_gitlab_ci_config(
            python_version=python_version,
            sheets_dir=sheets_dir,
            suite_path=suite_path,
            bundle_dir=bundle_dir,
            project_name=project_name,
        )
    else:
        raise ValueError(f"Unsupported CI provider '{provider}'. Expected one of: {', '.join(CI_PROVIDERS)}.")

    dst = pathlib.Path(output_path) if output_path else default_ci_output_path(prov)
    resolved = dst.resolve()
    if write:
        resolved.parent.mkdir(parents=True, exist_ok=True)
        resolved.write_text(content, encoding="utf-8", newline="\n")

    return {
        "provider": prov,
        "output_path": str(resolved),
        "size_bytes": len(content.encode("utf-8")),
        "written": bool(write),
        "content": content,
    }


__all__ = [
    "CI_PROVIDERS",
    "default_ci_output_path",
    "generate_ci_config",
    "render_github_actions_workflow",
    "render_gitlab_ci_config",
]
