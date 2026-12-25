"""Tests for publication exporters: LaTeX (.tex), Markdown (.md), and standalone offline HTML (.html)."""

from __future__ import annotations

import pathlib

import pytest
from fastapi.testclient import TestClient

from openmath.batch import load_template
from openmath.cli import main as cli_main
from openmath.exporters import (
    export_html,
    export_latex,
    export_markdown,
    worksheet_to_html,
    worksheet_to_latex,
    worksheet_to_markdown,
)
from openmath.mcp_server import handle_jsonrpc_message
from openmath.server import create_app

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
EXAMPLES_DIR = REPO_ROOT / "examples"

KEY_EXAMPLES = [
    EXAMPLES_DIR / "beam_bending_sopromat.omath.json",
    EXAMPLES_DIR / "bode_and_vector_field.omath.json",
    EXAMPLES_DIR / "sp63_rc_beam_flexure.omath.json",
    EXAMPLES_DIR / "shaft_machine_design.omath.json",
    EXAMPLES_DIR / "enir_construction_earthwork.omath.json",
]


@pytest.mark.parametrize("example_path", KEY_EXAMPLES, ids=lambda p: p.name)
def test_latex_markdown_html_export_on_official_examples(
    example_path: pathlib.Path,
    tmp_path: pathlib.Path,
) -> None:
    ws = load_template(example_path)

    # 1. LaTeX (.tex + exported SVG figures when plots exist)
    tex_out = tmp_path / f"{example_path.stem}.tex"
    export_latex(ws, tex_out)
    assert tex_out.is_file()
    tex_txt = tex_out.read_text(encoding="utf-8")
    assert r"\documentclass[12pt,a4paper]{article}" in tex_txt
    assert r"\usepackage{amsmath,amssymb}" in tex_txt
    assert r"\usepackage{booktabs}" in tex_txt
    assert r"\begin{equation}" in tex_txt
    assert r"\end{document}" in tex_txt
    if any(r.kind == "plot" for r in ws.regions):
        assert r"\begin{figure}" in tex_txt
        fig_dir = tmp_path / f"{example_path.stem}_figures"
        svgs = list(fig_dir.glob("*.svg"))
        assert len(svgs) >= 1
        assert "<svg" in svgs[0].read_text(encoding="utf-8")
    if any(r.kind == "table" for r in ws.regions):
        assert r"\toprule" in tex_txt and r"\bottomrule" in tex_txt

    # 2. Markdown (.md with KaTeX $$...$$, GFM tables, embedded data-URI SVGs)
    md_out = tmp_path / f"{example_path.stem}.md"
    export_markdown(ws, md_out, embed_svg_mode="data_uri")
    assert md_out.is_file()
    md_txt = md_out.read_text(encoding="utf-8")
    assert md_txt.startswith("# ")
    assert "$$\n" in md_txt
    if any(r.kind == "plot" for r in ws.regions):
        assert "data:image/svg+xml;base64," in md_txt
    if any(r.kind == "table" for r in ws.regions):
        assert "| --- |" in md_txt
    if any(r.kind == "program" for r in ws.regions):
        assert "```mathcad" in md_txt

    # 3. Standalone offline HTML (.html with native MathML + inline SVG + classic monochrome CSS)
    html_out = tmp_path / f"{example_path.stem}.html"
    export_html(ws, html_out)
    assert html_out.is_file()
    html_txt = html_out.read_text(encoding="utf-8")
    assert html_txt.startswith("<!DOCTYPE html>")
    assert '<math xmlns="http://www.w3.org/1998/Math/MathML"' in html_txt
    assert "http://" not in html_txt.replace("http://www.w3.org/1998/Math/MathML", "").replace("http://www.w3.org/2000/svg", "")
    assert "https://" not in html_txt
    if any(r.kind == "plot" for r in ws.regions):
        assert "<svg" in html_txt
    if ws.page_settings.gost_frame:
        assert "om-gost-stamp" in html_txt


def test_markdown_file_svg_mode_and_latex_units(tmp_path: pathlib.Path) -> None:
    ws = load_template(EXAMPLES_DIR / "sp63_rc_beam_flexure.omath.json")

    tex_src, figs = worksheet_to_latex(ws)
    assert r"\mathrm{MPa}" in tex_src
    assert r"\mathrm{kN}" in tex_src
    assert len(figs) == 1

    md_out = tmp_path / "rc_beam.md"
    export_markdown(ws, md_out, embed_svg_mode="file")
    assert (tmp_path / "rc_beam_figures" / "fig_1.svg").is_file()
    assert "rc_beam_figures/fig_1.svg" in md_out.read_text(encoding="utf-8")

    html_src = worksheet_to_html(ws)
    assert "<math" in html_src and "<svg" in html_src


def test_cli_convert_and_export_latex_md_html(tmp_path: pathlib.Path) -> None:
    src = EXAMPLES_DIR / "beam_bending_sopromat.omath.json"

    for ext, marker in [
        (".tex", r"\begin{document}"),
        (".md", "$$"),
        (".html", "<!DOCTYPE html>"),
    ]:
        out_conv = tmp_path / f"conv{ext}"
        assert cli_main(["convert", str(src), str(out_conv)]) == 0
        assert marker in out_conv.read_text(encoding="utf-8")

        out_exp = tmp_path / f"exp{ext}"
        assert cli_main(["export", str(src), "-o", str(out_exp)]) == 0
        assert marker in out_exp.read_text(encoding="utf-8")


def test_rest_api_and_mcp_publication_exporters(tmp_path: pathlib.Path) -> None:
    client = TestClient(create_app())
    ws = load_template(EXAMPLES_DIR / "bode_and_vector_field.omath.json")
    payload = ws.model_dump()

    r_tex = client.post("/api/export/latex", json=payload)
    assert r_tex.status_code == 200
    assert r"\documentclass" in r_tex.text
    assert r"\begin{figure}" in r_tex.text

    r_md = client.post("/api/export/markdown", json=payload)
    assert r_md.status_code == 200
    assert "data:image/svg+xml;base64," in r_md.text

    r_html = client.post("/api/export/html", json=payload)
    assert r_html.status_code == 200
    assert "<!DOCTYPE html>" in r_html.text
    assert "<svg" in r_html.text
    assert '<math xmlns="http://www.w3.org/1998/Math/MathML"' in r_html.text

    # MCP math_export supports latex, markdown, html
    for fmt, ext in [("latex", ".tex"), ("markdown", ".md"), ("html", ".html")]:
        dst = tmp_path / f"mcp_out{ext}"
        resp = handle_jsonrpc_message(
            {
                "jsonrpc": "2.0",
                "id": 99,
                "method": "tools/call",
                "params": {
                    "name": "math_export",
                    "arguments": {
                        "path": str(EXAMPLES_DIR / "sp63_rc_beam_flexure.omath.json"),
                        "format": fmt,
                        "out_path": str(dst),
                    },
                },
            }
        )
        assert resp is not None and not resp["result"]["isError"]
        assert dst.is_file() and dst.stat().st_size > 400
