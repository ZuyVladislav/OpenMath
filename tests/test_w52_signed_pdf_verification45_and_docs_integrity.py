"""Wave W52 tests: signed PDF/HTML SHA-256 barcode stamp, 45-case Verification Book & docs/*.md integrity audit."""

from __future__ import annotations

import json
import pathlib
import re

import pytest
from fastapi.testclient import TestClient

from openmath import Sheet
from openmath.cli import main as cli_main
from openmath.engine.evaluator import evaluate_worksheet
from openmath.exporters.html_exporter import export_html, worksheet_to_html
from openmath.exporters.pdf_exporter import export_pdf
from openmath.mcp_server import TOOLS_SPEC
from openmath.models import Worksheet
from openmath.server import app, create_app
from openmath.signoff import build_integrity_stamp_summary, sha256_barcode_bits
from openmath.verification import run_verification_benchmarks

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
DOCS_DIR = REPO_ROOT / "docs"
BEAM_EXAMPLE = REPO_ROOT / "examples" / "beam_bending_sopromat.omath.json"


class TestSignedPdfAndHtmlIntegrityStamp:
    def test_sha256_barcode_bits_and_integrity_summary(self) -> None:
        ws = evaluate_worksheet(Worksheet.model_validate(json.loads(BEAM_EXAMPLE.read_text(encoding="utf-8"))))
        summary = build_integrity_stamp_summary(ws)
        assert len(summary["combined_sha256"]) == 64
        assert summary["audit_grade"] == "A"
        assert summary["audit_score"] >= 90
        assert summary["checks_total"] >= 1
        assert summary["checks_ok"] is True

        bits = sha256_barcode_bits(summary["combined_sha256"])
        assert len(bits) > 100
        assert set(bits).issubset({0, 1})
        assert bits[:5] == [1, 0, 1, 1, 0]
        assert bits[-4:] == [1, 1, 0, 1]

    def test_signed_pdf_and_html_exports_cli_sdk_and_api(self, tmp_path: pathlib.Path) -> None:
        ws = evaluate_worksheet(Worksheet.model_validate(json.loads(BEAM_EXAMPLE.read_text(encoding="utf-8"))))
        digest = build_integrity_stamp_summary(ws)["combined_sha256"]

        # Unsigned vs signed PDF (signed PDF is valid and larger due to stamp & barcode vectors)
        pdf_plain = export_pdf(ws, tmp_path / "plain.pdf", signed=False)
        pdf_signed = export_pdf(ws, tmp_path / "signed.pdf", signed=True)
        assert pdf_plain.read_bytes().startswith(b"%PDF-")
        assert pdf_signed.read_bytes().startswith(b"%PDF-")
        assert pdf_signed.stat().st_size > pdf_plain.stat().st_size

        # Signed HTML contains SHA-256 hash, Grade, Design Checks, and monochrome SVG barcode
        html_signed = worksheet_to_html(ws, auto_evaluate=False, signed=True)
        assert "ШТАМП ПОДЛИННОСТИ И ВЕРИФИКАЦИИ РАСЧЁТА (SHA-256)" in html_signed
        assert digest in html_signed
        assert "Grade A" in html_signed
        assert 'aria-label="SHA-256 barcode"' in html_signed
        assert "<svg" in html_signed

        html_plain = worksheet_to_html(ws, auto_evaluate=False, signed=False)
        assert "om-integrity-stamp" not in html_plain

        html_file = export_html(ws, tmp_path / "signed.html", auto_evaluate=False, signed=True)
        assert digest in html_file.read_text(encoding="utf-8")

        # SDK Sheet.to_pdf(signed=True) & Sheet.to_html(signed=True)
        s = Sheet.from_worksheet(ws)
        sdk_pdf = s.to_pdf(tmp_path / "sdk_signed.pdf", signed=True)
        assert sdk_pdf.is_file() and sdk_pdf.read_bytes().startswith(b"%PDF-")
        sdk_html = s.to_html(signed=True)
        assert isinstance(sdk_html, str) and digest in sdk_html

        # CLI `openmath export ... --signed`
        cli_pdf = tmp_path / "cli_signed.pdf"
        cli_html = tmp_path / "cli_signed.html"
        assert cli_main(["export", str(BEAM_EXAMPLE), "-o", str(cli_pdf), "--signed"]) == 0
        assert cli_main(["export", str(BEAM_EXAMPLE), "-o", str(cli_html), "--signed"]) == 0
        assert cli_pdf.read_bytes().startswith(b"%PDF-")
        assert digest in cli_html.read_text(encoding="utf-8")

        # REST API `POST /api/export/pdf?signed=true` & `POST /api/export/html?signed=true`
        client = TestClient(create_app())
        r_pdf = client.post("/api/export/pdf?signed=true", json=ws.model_dump())
        assert r_pdf.status_code == 200
        assert r_pdf.content.startswith(b"%PDF-")
        assert len(r_pdf.content) > pdf_plain.stat().st_size

        r_html = client.post("/api/export/html?signed=true", json=ws.model_dump())
        assert r_html.status_code == 200
        assert digest in r_html.text


class TestVerificationBook45:
    def test_verification_book_45_cases_hertz_sif_and_pde_heat(self) -> None:
        rep = run_verification_benchmarks()
        assert rep.ok is True, f"Failed cases: {[c.model_dump() for c in rep.cases if not c.passed]}"
        assert rep.total_cases >= 45
        assert rep.passed_cases == rep.total_cases
        assert rep.failed_cases == 0

        by_id = {c.id: c for c in rep.cases}
        for cid in ("VB-43", "VB-44", "VB-45"):
            assert cid in by_id and by_id[cid].passed is True

        assert by_id["VB-43"].rel_error_pct <= 0.001
        assert by_id["VB-44"].rel_error_pct <= 0.001
        assert by_id["VB-45"].rel_error_pct <= 0.5

        doc = (DOCS_DIR / "VERIFICATION_BOOK.md").read_text(encoding="utf-8")
        for cid in ("VB-43", "VB-44", "VB-45"):
            assert cid in doc
        assert f"{rep.passed_cases}/{rep.total_cases} PASSED" in doc


class TestDocsIntegrityAudit:
    def test_all_docs_markdown_no_broken_relative_links_and_no_local_paths(self) -> None:
        md_files = sorted(DOCS_DIR.glob("*.md"))
        assert len(md_files) >= 10

        link_re = re.compile(r"\[[^\]]+\]\(([^)]+)\)")
        local_path_re = re.compile(r"(?:[A-Za-z]:\\|/Users/|/home/|file://)")
        broken_links: list[str] = []
        local_path_hits: list[str] = []

        for md in md_files:
            content = md.read_text(encoding="utf-8")
            # Strip fenced code blocks before scanning Markdown links
            stripped = re.sub(r"```.*?```", "", content, flags=re.DOTALL)
            if local_path_re.search(content):
                local_path_hits.append(md.name)
            for m in link_re.finditer(stripped):
                target = m.group(1).strip().split("#", 1)[0].split("?", 1)[0].strip()
                if not target or target.startswith(("http://", "https://", "mailto:", "#")):
                    continue
                resolved = (md.parent / target).resolve()
                if not resolved.exists():
                    broken_links.append(f"{md.name} -> {target}")

        assert not local_path_hits, f"Local developer paths found in docs: {local_path_hits}"
        assert not broken_links, f"Broken relative Markdown links in docs: {broken_links}"

    def test_cli_and_api_reference_covers_all_new_cli_rest_and_mcp_tools(self) -> None:
        ref_txt = (DOCS_DIR / "CLI_AND_API_REFERENCE.md").read_text(encoding="utf-8")

        for cli_cmd in (
            "openmath audit",
            "openmath doctor",
            "openmath verify-benchmarks",
            "openmath handbook",
            "openmath gallery",
            "openmath test",
            "openmath ci-init",
            "openmath convert-dir",
            "openmath bom",
            "--gost-frame",
            "--latex-template",
            "--signed",
            "--pdf",
        ):
            assert cli_cmd in ref_txt, f"CLI command/flag '{cli_cmd}' missing from CLI_AND_API_REFERENCE.md"

        # Every live REST path in OpenAPI must be documented
        live_paths = set(app.openapi()["paths"].keys())
        missing_rest = sorted(p for p in live_paths if p not in ref_txt)
        assert not missing_rest, f"Undocumented REST endpoints in CLI_AND_API_REFERENCE.md: {missing_rest}"

        # Every live MCP tool must be documented
        live_mcp = [t["name"] for t in TOOLS_SPEC]
        missing_mcp = [name for name in live_mcp if name not in ref_txt]
        assert not missing_mcp, f"Undocumented MCP tools in CLI_AND_API_REFERENCE.md: {missing_mcp}"
