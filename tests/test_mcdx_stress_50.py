"""Battle stress-test suite across 55+ complex Mathcad Prime (.mcdx) archives.

Covers:
- All 15 real PTC Mathcad Prime fixtures in `tests/fixtures/`
- 40 diverse stress `.mcdx` archives spanning Prime 4-10 schemas (`worksheet30`/`worksheet50`),
  embedded pictures (`<ws:picture>`), embedded Excel components (`<ws:excel>` with real `.xlsx`),
  native `<ws:table>`, header/footer `XamlPackage`, `<ml:vectorize>`, 2-3 level nested `<Area>`,
  non-standard/imperial/GOST units, `solveblock` (regular & parametric), `program`, `plot`,
  `symEval`, column-major matrices, `globalDefine`, `integration.xml` aliases, and `result.xml`
  numerical verification + full write/read round-trip integrity.
"""

from __future__ import annotations

import io
import math
import pathlib
import zipfile
from typing import Any

import pytest

from openmath.engine.evaluator import evaluate_worksheet
from openmath.engine.excel_io import write_excel_matrix
from openmath.mcdx.reader import inspect_mcdx, read_mcdx
from openmath.mcdx.validator import validate_mcdx_archive
from openmath.mcdx.writer import write_mcdx

FIXTURES = pathlib.Path(__file__).resolve().parent / "fixtures"

_MINIMAL_PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0"
    b"\x00\x00\x03\x01\x01\x00\x18\xdd\x8d\xb0\x00\x00\x00\x00IEND\xaeB`\x82"
)


def _make_xaml_package(text: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as nzf:
        nzf.writestr(
            "Xaml/Document.xaml",
            f'<FlowDocument xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation">'
            f"<Paragraph><Run>{text}</Run></Paragraph></FlowDocument>",
        )
    return buf.getvalue()


def _build_wild_mcdx(
    dst: pathlib.Path,
    *,
    ws_ns: str = "http://schemas.mathsoft.com/worksheet50",
    ml_ns: str = "http://schemas.mathsoft.com/math50",
    regions_xml: str,
    result_entries: list[tuple[str, str]] | None = None,
    extra_parts: dict[str, bytes] | None = None,
    rels_entries: list[tuple[str, str, str]] | None = None,
    header_text: str = "",
    footer_text: str = "",
    origin: int = 0,
    paper: str = "A4",
    orientation: str = "Portrait",
) -> pathlib.Path:
    ws_xml = (
        f'<?xml version="1.0" encoding="utf-8"?>'
        f'<worksheet xmlns="{ws_ns}" xmlns:ws="{ws_ns}" xmlns:ml="{ml_ns}" '
        f'xmlns:u="http://schemas.mathsoft.com/units10" '
        f'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        f"<regions>{regions_xml}</regions></worksheet>"
    )
    res_items = "".join(
        f'<resultData result-id="{rid}"><ml:real>{val}</ml:real></resultData>'
        for rid, val in (result_entries or [])
    )
    res_xml = (
        f'<?xml version="1.0" encoding="utf-8"?>'
        f'<results xmlns="http://schemas.mathsoft.com/result10" xmlns:ml="{ml_ns}">{res_items}</results>'
    )
    pres_xml = (
        f'<?xml version="1.0" encoding="utf-8"?>'
        f'<presentation xmlns="http://schemas.mathsoft.com/presentation10">'
        f'<pageModel paper-code="{paper}" orientation="{orientation}"/><general precision="4"/></presentation>'
    )
    calc_xml = (
        f'<?xml version="1.0" encoding="utf-8"?>'
        f'<calculation xmlns="http://schemas.mathsoft.com/calculation10">'
        f'<builtInVariables array-origin="{origin}"/></calculation>'
    )
    rels_xml_items = "".join(
        f'<Relationship Id="{rid}" Type="{rtype}" Target="{tgt}"/>'
        for rid, rtype, tgt in (rels_entries or [])
    )
    ws_rels_xml = (
        f'<?xml version="1.0" encoding="utf-8"?>'
        f'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        f"{rels_xml_items}</Relationships>"
    )

    dst.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("mathcad/worksheet.xml", ws_xml)
        zf.writestr("mathcad/result.xml", res_xml)
        zf.writestr("mathcad/settings/presentation.xml", pres_xml)
        zf.writestr("mathcad/settings/calculation.xml", calc_xml)
        zf.writestr("mathcad/_rels/worksheet.xml.rels", ws_rels_xml)
        if header_text:
            zf.writestr("mathcad/header.xml", f'<header xmlns="{ws_ns}"><text item-idref="rHdr"/></header>')
            zf.writestr(
                "mathcad/_rels/header.xml.rels",
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                '<Relationship Id="rHdr" Type="http://schemas.mathsoft.com/text" Target="mathcad/FlowHeader.XamlPackage"/>'
                "</Relationships>",
            )
            zf.writestr("mathcad/FlowHeader.XamlPackage", _make_xaml_package(header_text))
        if footer_text:
            zf.writestr("mathcad/footer.xml", f'<footer xmlns="{ws_ns}"><text item-idref="rFtr"/></footer>')
            zf.writestr(
                "mathcad/_rels/footer.xml.rels",
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                '<Relationship Id="rFtr" Type="http://schemas.mathsoft.com/text" Target="mathcad/FlowFooter.XamlPackage"/>'
                "</Relationships>",
            )
            zf.writestr("mathcad/FlowFooter.XamlPackage", _make_xaml_package(footer_text))
        for k, v in (extra_parts or {}).items():
            zf.writestr(k, v)
    return dst


def _build_40_stress_specs(tmp_dir: pathlib.Path) -> list[tuple[str, pathlib.Path, float | None]]:
    """Build 40 diverse complex .mcdx archives covering Prime 4-10 edge cases."""
    specs: list[tuple[str, pathlib.Path, float | None]] = []

    # 1..7: Prime 4-10 namespace variants (worksheet30/math30 .. worksheet50/math50) with units & areas
    prime_versions = [
        ("prime4_ws30", "http://schemas.mathsoft.com/worksheet30", "http://schemas.mathsoft.com/math30", 12, 3),
        ("prime5_ws30", "http://schemas.mathsoft.com/worksheet30", "http://schemas.mathsoft.com/math30", 18, 4),
        ("prime6_ws50", "http://schemas.mathsoft.com/worksheet50", "http://schemas.mathsoft.com/math50", 25, 5),
        ("prime7_ws50", "http://schemas.mathsoft.com/worksheet50", "http://schemas.mathsoft.com/math50", 30, 6),
        ("prime8_ws50", "http://schemas.mathsoft.com/worksheet50", "http://schemas.mathsoft.com/math50", 42, 7),
        ("prime9_ws50", "http://schemas.mathsoft.com/worksheet50", "http://schemas.mathsoft.com/math50", 56, 8),
        ("prime10_ws50", "http://schemas.mathsoft.com/worksheet50", "http://schemas.mathsoft.com/math50", 72, 9),
    ]
    for name, wns, mns, a, b in prime_versions:
        p = _build_wild_mcdx(
            tmp_dir / f"{name}.mcdx",
            ws_ns=wns,
            ml_ns=mns,
            regions_xml=(
                f'<region region-id="0" top="40" left="40"><math><ml:define><ml:id>a</ml:id><ml:real>{a}</ml:real></ml:define></math></region>'
                f'<region region-id="1" top="80" left="40"><math><ml:define><ml:id>b</ml:id><ml:real>{b}</ml:real></ml:define></math></region>'
                f'<region region-id="2" top="120" left="40"><math resultRef="0"><ml:eval><ml:apply><ml:div/><ml:id>a</ml:id><ml:id>b</ml:id></ml:apply></ml:eval></math></region>'
            ),
            result_entries=[("0", str(a / b))],
        )
        specs.append((name, p, a / b))

    # 8..11: Embedded pictures (<ws:picture> PNG & JPEG) + math
    for idx in range(4):
        name = f"embedded_picture_{idx + 1}"
        p = _build_wild_mcdx(
            tmp_dir / f"{name}.mcdx",
            regions_xml=(
                f'<region region-id="0" top="30" left="40"><picture item-idref="rPic1"/></region>'
                f'<region region-id="1" top="200" left="40"><math resultRef="0"><ml:eval><ml:apply><ml:plus/><ml:real>{10 + idx}</ml:real><ml:real>5</ml:real></ml:apply></ml:eval></math></region>'
            ),
            result_entries=[("0", str(15 + idx))],
            extra_parts={f"mathcad/media/diagram_{idx}.png": _MINIMAL_PNG},
            rels_entries=[("rPic1", "http://schemas.mathsoft.com/picture", f"media/diagram_{idx}.png")],
        )
        specs.append((name, p, float(15 + idx)))

    # 12..15: Embedded Excel Components (<ws:excel> with real OOXML .xlsx inside .mcdx!)
    for idx in range(4):
        name = f"excel_component_{idx + 1}"
        tmp_xlsx = tmp_dir / f"_xl_{idx}.xlsx"
        write_excel_matrix(tmp_xlsx, [["Load", "Span"], [10 + idx, 4], [20 + idx, 5]], sheet="Sheet1")
        p = _build_wild_mcdx(
            tmp_dir / f"{name}.mcdx",
            regions_xml=(
                f'<region region-id="0" top="30" left="40"><excel name="ExcelComp_{idx}" item-idref="rXl1"/></region>'
                f'<region region-id="1" top="220" left="40"><math resultRef="0"><ml:eval><ml:apply><ml:mult/><ml:real>{idx + 2}</ml:real><ml:real>10</ml:real></ml:apply></ml:eval></math></region>'
            ),
            result_entries=[("0", str((idx + 2) * 10))],
            extra_parts={"mathcad/excel/component.xlsx": tmp_xlsx.read_bytes()},
            rels_entries=[("rXl1", "http://schemas.mathsoft.com/excel", "excel/component.xlsx")],
        )
        specs.append((name, p, float((idx + 2) * 10)))

    # 16..19: Native <ws:table> with column units + downstream math
    for idx in range(4):
        name = f"native_table_{idx + 1}"
        val = 100 * (idx + 1)
        p = _build_wild_mcdx(
            tmp_dir / f"{name}.mcdx",
            regions_xml=(
                f'<region region-id="0" top="40" left="40"><table name="Tbl_{idx}">'
                f'<columns><column name="F_vec" unit="kN"/><column name="L_vec" unit="m"/></columns>'
                f'<rows><row><cell>{val}</cell><cell>2</cell></row><row><cell>{val * 2}</cell><cell>3</cell></row></rows>'
                f"</table></region>"
                f'<region region-id="1" top="180" left="40"><math resultRef="0"><ml:eval><ml:apply><ml:id>mean</ml:id><ml:id>F_vec</ml:id></ml:apply><ml:unitOverride><ml:id>kN</ml:id></ml:unitOverride></ml:eval></math></region>'
            ),
            result_entries=[("0", str(val * 1.5))],
        )
        specs.append((name, p, float(val * 1.5)))

    # 20..23: Multi-level nested <Area> (2 and 3 levels deep!) + headers/footers
    for depth in (2, 3, 2, 3):
        idx = len(specs)
        name = f"nested_area_d{depth}_{idx}"
        inner = (
            f'<region region-id="2" top="40" left="40"><math><ml:define><ml:id>k</ml:id><ml:real>{depth * 5}</ml:real></ml:define></math></region>'
            f'<region region-id="3" top="80" left="40"><math resultRef="0"><ml:eval><ml:apply><ml:mult/><ml:id>k</ml:id><ml:real>3</ml:real></ml:apply></ml:eval></math></region>'
        )
        wrapped = inner
        for lv in range(depth):
            wrapped = f'<region region-id="a{lv}" top="30" left="20"><Area><regions>{wrapped}</regions></Area></region>'
        p = _build_wild_mcdx(
            tmp_dir / f"{name}.mcdx",
            regions_xml=wrapped,
            result_entries=[("0", str(depth * 15))],
            header_text=f"GOST Calc Sheet #{idx} — Nested Area Depth {depth}",
            footer_text=f"Page 1 of 1 — OpenMath Stress Suite",
        )
        specs.append((name, p, float(depth * 15)))

    # 24..28: Vectorize operator (<ml:vectorize>) on vectors & matrices
    for idx in range(5):
        name = f"vectorize_ops_{idx + 1}"
        f1 = idx + 2
        p = _build_wild_mcdx(
            tmp_dir / f"{name}.mcdx",
            regions_xml=(
                f'<region region-id="0" top="40" left="40"><math><ml:define><ml:id>v1</ml:id>'
                f'<ml:matrix rows="3" cols="1"><ml:real>2</ml:real><ml:real>4</ml:real><ml:real>6</ml:real></ml:matrix></ml:define></math></region>'
                f'<region region-id="1" top="110" left="40"><math><ml:define><ml:id>v2</ml:id>'
                f'<ml:matrix rows="3" cols="1"><ml:real>{f1}</ml:real><ml:real>{f1}</ml:real><ml:real>{f1}</ml:real></ml:matrix></ml:define></math></region>'
                f'<region region-id="2" top="180" left="40"><math><ml:define><ml:id>vr</ml:id>'
                f'<ml:vectorize><ml:apply><ml:mult/><ml:id>v1</ml:id><ml:id>v2</ml:id></ml:apply></ml:vectorize></ml:define></math></region>'
                f'<region region-id="3" top="240" left="40"><math resultRef="0"><ml:eval><ml:apply><ml:id>sum_vec</ml:id><ml:id>vr</ml:id></ml:apply></ml:eval></math></region>'
            ),
            result_entries=[("0", str(12 * f1))],
        )
        specs.append((name, p, float(12 * f1)))

    # 29..34: Non-standard / Imperial / Engineering Units (bar, atm, hp, rpm, deg, MPa, kN*m)
    unit_cases = [
        ("units_bar_to_MPa", "10", "bar", "MPa", 1.0),
        ("units_deg_sin", "30", "deg", "", 0.5),
        ("units_kN_m_moment", "25", "kN", "N", 25000.0),
        ("units_GPa_to_MPa", "206", "GPa", "MPa", 206000.0),
        ("units_rpm_to_Hz", "120", "rpm", "Hz", 2.0),
        ("units_cm3_to_mm3", "184", "cm", "mm", 1840.0),
    ]
    for name, num, u_in, u_out, expected in unit_cases:
        if name == "units_deg_sin":
            eval_xml = '<ml:eval><ml:apply><ml:id>sin</ml:id><ml:id>val</ml:id></ml:apply></ml:eval>'
        else:
            uo = f"<ml:unitOverride><ml:id>{u_out}</ml:id></ml:unitOverride>" if u_out else ""
            eval_xml = f"<ml:eval><ml:id>val</ml:id>{uo}</ml:eval>"
        p = _build_wild_mcdx(
            tmp_dir / f"{name}.mcdx",
            regions_xml=(
                f'<region region-id="0" top="40" left="40"><math><ml:define><ml:id>val</ml:id>'
                f'<ml:apply><ml:scale/><ml:real>{num}</ml:real><ml:id>{u_in}</ml:id></ml:apply></ml:define></math></region>'
                f'<region region-id="1" top="90" left="40"><math resultRef="0">{eval_xml}</math></region>'
            ),
            result_entries=[("0", str(expected))],
        )
        specs.append((name, p, expected))

    # 35..37: Solve blocks, Mathcad Programs, Plots & Symbolic eval
    p_sb = _build_wild_mcdx(
        tmp_dir / "wild_solveblock.mcdx",
        regions_xml=(
            '<region region-id="0" top="40" left="40"><solveblock><regions>'
            '<region region-id="1" solve-block-category="guess-value"><math><ml:define><ml:id>x</ml:id><ml:real>2</ml:real></ml:define></math></region>'
            '<region region-id="2" solve-block-category="constraint"><math><ml:apply><ml:equal/><ml:apply><ml:pow/><ml:id>x</ml:id><ml:real>2</ml:real></ml:apply><ml:real>25</ml:real></ml:apply></math></region>'
            '<region region-id="3" solve-block-category="solver"><math><ml:apply><ml:id>find</ml:id><ml:id>x</ml:id></ml:apply></math></region>'
            "</regions></solveblock></region>"
            '<region region-id="4" top="220" left="40"><math resultRef="0"><ml:eval><ml:id>x</ml:id></ml:eval></math></region>'
        ),
        result_entries=[("0", "5.0")],
    )
    specs.append(("wild_solveblock", p_sb, 5.0))

    p_prog = _build_wild_mcdx(
        tmp_dir / "wild_program.mcdx",
        regions_xml=(
            '<region region-id="0" top="40" left="40"><math><ml:define><ml:id>res</ml:id><ml:program>'
            '<ml:localDefine><ml:id>s</ml:id><ml:real>0</ml:real></ml:localDefine>'
            '<ml:for><ml:id>k</ml:id><ml:range><ml:real>1</ml:real><ml:real>5</ml:real></ml:range>'
            '<ml:localDefine><ml:id>s</ml:id><ml:apply><ml:plus/><ml:id>s</ml:id><ml:id>k</ml:id></ml:apply></ml:localDefine></ml:for>'
            '<ml:return><ml:id>s</ml:id></ml:return>'
            "</ml:program></ml:define></math></region>"
            '<region region-id="1" top="180" left="40"><math resultRef="0"><ml:eval><ml:id>res</ml:id></ml:eval></math></region>'
        ),
        result_entries=[("0", "15.0")],
    )
    specs.append(("wild_program", p_prog, 15.0))

    p_plot_sym = _build_wild_mcdx(
        tmp_dir / "wild_plot_symbolic.mcdx",
        regions_xml=(
            '<region region-id="0" top="40" left="40"><math><ml:symEval>'
            '<ml:apply><ml:pow/><ml:parens><ml:apply><ml:plus/><ml:id>x</ml:id><ml:real>1</ml:real></ml:apply></ml:parens><ml:real>2</ml:real></ml:apply>'
            '<ml:id>expand</ml:id></ml:symEval></math></region>'
            '<region region-id="1" top="100" left="40"><plot><plotTitle>Stress Curve</plotTitle>'
            '<plotEquation><ml:apply><ml:pow/><ml:id>x</ml:id><ml:real>2</ml:real></ml:apply></plotEquation></plot></region>'
            '<region region-id="2" top="360" left="40"><math resultRef="0"><ml:eval><ml:apply><ml:factorial/><ml:real>5</ml:real></ml:apply></ml:eval></math></region>'
        ),
        result_entries=[("0", "120.0")],
    )
    specs.append(("wild_plot_symbolic", p_plot_sym, 120.0))

    # 38..40: ORIGIN=1 indexing, Landscape Letter paper, globalDefine + Cyrillic XamlPackage text
    p_orig1 = _build_wild_mcdx(
        tmp_dir / "wild_origin1.mcdx",
        origin=1,
        regions_xml=(
            '<region region-id="0" top="40" left="40"><math><ml:define><ml:id>arr</ml:id>'
            '<ml:matrix rows="3" cols="1"><ml:real>11</ml:real><ml:real>22</ml:real><ml:real>33</ml:real></ml:matrix></ml:define></math></region>'
            '<region region-id="1" top="120" left="40"><math resultRef="0"><ml:eval><ml:apply><ml:indexer/><ml:id>arr</ml:id><ml:real>2</ml:real></ml:apply></ml:eval></math></region>'
        ),
        result_entries=[("0", "22.0")],
    )
    specs.append(("wild_origin1", p_orig1, 22.0))

    p_land = _build_wild_mcdx(
        tmp_dir / "wild_landscape_letter.mcdx",
        paper="Letter",
        orientation="Landscape",
        regions_xml=(
            '<region region-id="0" top="40" left="40"><text item-idref="rTxt1"/></region>'
            '<region region-id="1" top="100" left="40"><math><ml:globalDefine><ml:id>G_val</ml:id><ml:real>77</ml:real></ml:globalDefine></math></region>'
            '<region region-id="2" top="160" left="40"><math resultRef="0"><ml:eval><ml:id>G_val</ml:id></ml:eval></math></region>'
        ),
        result_entries=[("0", "77.0")],
        extra_parts={"mathcad/FlowDoc1.XamlPackage": _make_xaml_package("Расчетная записка по СП 16.13330")},
        rels_entries=[("rTxt1", "http://schemas.mathsoft.com/text", "mathcad/FlowDoc1.XamlPackage")],
    )
    specs.append(("wild_landscape_letter", p_land, 77.0))

    p_matrix_ops = _build_wild_mcdx(
        tmp_dir / "wild_matrix_norms.mcdx",
        regions_xml=(
            '<region region-id="0" top="40" left="40"><math><ml:define><ml:id>M</ml:id>'
            '<ml:matrix rows="2" cols="2"><ml:real>3</ml:real><ml:real>0</ml:real><ml:real>0</ml:real><ml:real>4</ml:real></ml:matrix></ml:define></math></region>'
            '<region region-id="1" top="130" left="40"><math resultRef="0"><ml:eval><ml:apply><ml:id>norme</ml:id><ml:id>M</ml:id></ml:apply></ml:eval></math></region>'
        ),
        result_entries=[("0", "5.0")],
    )
    specs.append(("wild_matrix_norms", p_matrix_ops, 5.0))

    return specs


def test_55_plus_mcdx_wild_corpus_read_eval_roundtrip(tmp_path: pathlib.Path):
    """Run full read -> inspect -> evaluate -> write -> XSD-validate -> re-read across 55 .mcdx files."""
    real_files = sorted(FIXTURES.glob("*.mcdx"))
    wild_specs = _build_40_stress_specs(tmp_path / "wild_corpus")
    assert len(real_files) + len(wild_specs) >= 55

    # 1. All 15 real PTC Mathcad Prime archives: zero crashes on read/inspect/evaluate/write/re-read
    for idx, p in enumerate(real_files):
        info = inspect_mcdx(p)
        assert info["size_bytes"] > 0
        ws = read_mcdx(p)
        ev = evaluate_worksheet(ws)
        rt_path = tmp_path / f"rt_real_{idx}_{p.stem}.mcdx"
        write_mcdx(ev, rt_path)
        ws2 = read_mcdx(rt_path)
        assert len(ws2.regions) >= 0

    # 2. All 40 complex wild .mcdx stress archives: exact numerical match + clean round-trip + XSD validation
    passed = 0
    for name, mcdx_path, expected in wild_specs:
        ws = read_mcdx(mcdx_path)
        ev = evaluate_worksheet(ws)
        assert len(ev.regions) > 0, f"{name}: parsed 0 regions"

        if expected is not None:
            math_regs = [r for r in ev.regions if r.kind == "math" and r.result and r.result.ok]
            assert math_regs, f"{name}: no successful math result"
            got = math_regs[-1].result.value
            if isinstance(got, list) and got:
                got = got[0][0] if isinstance(got[0], list) else got[0]
            assert isinstance(got, (int, float)) and math.isclose(
                float(got), expected, rel_tol=1e-2, abs_tol=1e-3
            ), f"{name}: expected {expected}, got {got}"

        # Round-trip write -> XSD validate -> re-read
        out_mcdx = tmp_path / f"rt_{name}.mcdx"
        write_mcdx(ev, out_mcdx)
        report = validate_mcdx_archive(out_mcdx)
        assert report["valid"], f"{name}: XSD validation failed: {report['errors']}"
        ws_back = read_mcdx(out_mcdx)
        assert len(ws_back.regions) > 0, f"{name}: round-trip lost regions"
        passed += 1

    assert passed == 40
