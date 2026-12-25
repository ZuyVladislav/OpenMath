"""Tests for `openmath.toml` project config (`openmath init`), expanded MCP tools, and PDF Outline bookmarks."""

from __future__ import annotations

import json
import pathlib

from openmath import Sheet
from openmath.cli import main as cli_main
from openmath.config import find_project_config, init_project_config, load_project_config
from openmath.exporters.pdf_exporter import export_pdf
from openmath.mcp_server import handle_jsonrpc_message
from openmath.portfolio import build_project_bundle
from openmath.scaffold import scaffold_project

ROOT = pathlib.Path(__file__).resolve().parents[1]


class TestProjectConfigToml:
    def test_init_discover_and_inherit_in_new_and_bundle(self, tmp_path: pathlib.Path) -> None:
        proj_root = tmp_path / "kb_project"
        sub_dir = proj_root / "calcs" / "section_a"
        sub_dir.mkdir(parents=True)

        # Create via CLI `openmath init`
        rc = cli_main(
            [
                "init",
                "--dir",
                str(proj_root),
                "--org",
                "КБ Машиностроения",
                "--author",
                "Иванов И.И.",
                "--checker",
                "Петров П.П.",
                "--title-page",
            ]
        )
        assert rc == 0
        cfg_file = proj_root / "openmath.toml"
        assert cfg_file.is_file()

        # Upward discovery from deeply nested subfolder
        found = find_project_config(sub_dir)
        assert found == cfg_file.resolve()

        cfg = load_project_config(sub_dir)
        assert cfg.organization == "КБ Машиностроения"
        assert cfg.author == "Иванов И.И."
        assert cfg.checker == "Петров П.П."
        assert cfg.include_title_page is True

        # `scaffold_project` inherits GOST stamp defaults from openmath.toml
        out_sheet = sub_dir / "beam.omath.json"
        scaffold_project("gost-report", out_sheet)
        loaded = Sheet.from_file(out_sheet)
        assert loaded.worksheet.author == "Иванов И.И."
        assert loaded.worksheet.page_settings.gost_stamp.organization == "КБ Машиностроения"
        assert loaded.worksheet.page_settings.gost_stamp.checker == "Петров П.П."
        assert loaded.worksheet.page_settings.include_title_page is True

        # `build_project_bundle` picks up organization from openmath.toml
        bundle_dir = sub_dir / "bundle_out"
        manifest = build_project_bundle([out_sheet], bundle_dir, strict=True)
        assert manifest["organization"] == "КБ Машиностроения"
        assert "КБ Машиностроения" in (bundle_dir / "index.html").read_text(encoding="utf-8")


class TestExpandedMcpSuite:
    def _call_tool(self, name: str, arguments: dict) -> dict:
        resp = handle_jsonrpc_message(
            {
                "jsonrpc": "2.0",
                "id": 10,
                "method": "tools/call",
                "params": {"name": name, "arguments": arguments},
            }
        )
        assert resp is not None and "result" in resp
        assert not resp["result"].get("isError", False), f"MCP error: {resp}"
        return resp["result"]["structuredContent"]

    def test_design_checks_tool(self) -> None:
        ec3 = str(ROOT / "examples" / "eurocode3_steel_beam.omath.json")
        res = self._call_tool("design_checks", {"path": ec3})
        assert res["ok"] is True
        assert res["passed"] is True
        assert res["report"]["total_checks"] >= 2

    def test_sign_and_verify_tool(self, tmp_path: pathlib.Path) -> None:
        ws_file = tmp_path / "signed_sheet.omath.json"
        (
            Sheet("MCP Signoff Sheet")
            .define("a := 5 m")
            .define_eval("b := 2 * a", unit="m")
            .to_json(ws_file)
        )
        res_sign = self._call_tool(
            "sign_and_verify",
            {"action": "sign", "path": str(ws_file), "author": "ГИП", "role": "Утвердил"},
        )
        assert res_sign["ok"] is True
        assert res_sign["signoff"]["author"] == "ГИП"

        res_ver = self._call_tool("sign_and_verify", {"action": "verify", "path": str(ws_file)})
        assert res_ver["ok"] is True
        assert res_ver["passed"] is True

    def test_search_standards_tool(self) -> None:
        res_ec = self._call_tool("search_standards", {"query": "eurocode", "limit": 10})
        names_ec = {item["name"] for item in res_ec["results"]}
        assert "eurocode_ipe" in names_ec
        assert "eurocode_steel" in names_ec

        res_pipe = self._call_tool("search_standards", {"query": "pipe", "limit": 15})
        names_pipe = {item["name"] for item in res_pipe["results"]}
        assert "pipe_wall_thickness" in names_pipe

        res_fem = self._call_tool("search_standards", {"query": "fem_", "limit": 15})
        assert res_fem["count"] >= 3


class TestPdfOutlineBookmarks:
    def test_pdf_contains_outlines_for_title_page_and_headings(self, tmp_path: pathlib.Path) -> None:
        sheet = (
            Sheet("Расчет с оглавлением PDF", author="Инженер", gost_frame=True)
            .heading("1. Исходные данные")
            .define("F := 50 kN")
            .define("A := 250 mm^2")
            .heading("2. Проверка прочности")
            .define_eval("sigma := F / A", unit="MPa")
            .evaluate()
        )
        sheet.worksheet.page_settings.include_title_page = True

        pdf_path = export_pdf(sheet.worksheet, tmp_path / "bookmarked.pdf")
        raw = pdf_path.read_bytes()
        assert raw.startswith(b"%PDF")
        # ReportLab writes /Outlines catalog entry and outline tree nodes when addOutlineEntry is invoked
        assert b"/Outlines" in raw
        assert b"/Count" in raw
        assert b"/First" in raw
        assert b"/Last" in raw
