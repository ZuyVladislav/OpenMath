"""Independent security and edge-case regression suite for OpenMath v0.8.4 (Milestone 44).

Covers:
1. Symbolic CAS AST sandbox (`safe_sympify`, `/api/symbolic`, MCP `math_symbolic`) blocking `eval`/dunder/builtins RCE & huge-exponent DoS.
2. Program block sandbox (`program.py`) blocking generator `gi_frame` escape and `np.load`/`loadtxt`/`save`/`ctypeslib` file I/O.
3. Controls AST sandbox (`controls.py`) blocking private `control_var`, string/list repetition OOM, and chained integer power DoS.
4. UserEFI WASM binary decoder (`user_efi.py`) blocking 4-billion-locals OOM bomb and invalid valtypes cleanly via `WasmSandboxError`.
5. ExcelComponent / `.xlsx` / `.sm` XML entity expansion (XXE) & 17B-cell range OOM & Windows multi-dot device names & PNG/BMP image bombs.
6. Chart Component (`plotting.py`) blocking SVG/XSS attribute injection via `plot_series_styles` across XY and Boxplot while keeping XML valid.
7. Protect Area AES-256-GCM lossless `.omath -> .mcdx -> .omath` round-trip unlocking (custom `area.id` AAD preservation), `--` XML comment escaping, and native `<ws:traceStyle>` import.
8. FastAPI HTTP & WebSocket sandbox isolation (`session_id` validation, WS file-I/O sandbox, `/api/test/run` path confinement, SPA backslash traversal guard).
"""

from __future__ import annotations

import io
import pathlib
import struct
import zipfile

import numpy as np
import pytest
from fastapi.testclient import TestClient
from lxml import etree

from openmath.area_crypto import AreaDecryptionError, lock_worksheet_area, unlock_worksheet_area
from openmath.engine.controls import ControlSandboxError, resolve_control_binding, run_control_script
from openmath.engine.evaluator import evaluate_worksheet
from openmath.engine.excel_component import evaluate_grid_excel_component, recalculate_embedded_xlsx
from openmath.engine.excel_io import resolve_sandboxed_io_path, write_csv_matrix
from openmath.engine.image_processing import _decode_bmp, _decode_png, _decode_pnm
from openmath.engine.program import SecurityError, execute_program_block
from openmath.engine.symbolic_advanced import safe_sympify
from openmath.engine.user_efi import WasmModule, WasmSandboxError, _uleb128, _wasm_section
from openmath.mcdx.reader import read_mcdx
from openmath.mcdx.validator import validate_mcdx_archive
from openmath.mcdx.writer import write_mcdx
from openmath.mcp_server import dispatch_tool_call, handle_jsonrpc_message
from openmath.models import Region, Worksheet
from openmath.server import create_app


def test_symbolic_cas_blocks_rce_and_dos_vectors() -> None:
    malicious_exprs = [
        "().__class__.__base__.__subclasses__()",
        "__import__('os').system('echo pwned')",
        "eval('2 + 2')",
        "open('pyproject.toml')",
        "[x for x in (1, 2, 3)]",
        "(lambda x: x)(5)",
        "x.__class__",
        "10**1000000",
    ]
    for payload in malicious_exprs:
        with pytest.raises(ValueError):
            safe_sympify(payload)

    # Verify sheet symbolic region and REST /api/symbolic reject RCE payloads safely
    ws = Worksheet(
        title="CAS Sandbox Check",
        regions=[Region(id="s1", kind="math", operator="symbolic", expression="().__class__.__base__ -> simplify")],
    )
    ev = evaluate_worksheet(ws)
    assert ev.regions[0].result is not None and ev.regions[0].result.ok is False

    client = TestClient(create_app())
    r_bad = client.post("/api/symbolic", json={"expression": "__import__('os')", "modifiers": ["simplify"]})
    assert r_bad.status_code == 400

    # Variable name injection in symbolic context must be rejected
    r_var_inj = client.post(
        "/api/symbolic",
        json={"expression": "a + 1", "variables": {"a := 1\nb": "5"}},
    )
    assert r_var_inj.status_code == 400

    # MCP math_symbolic rejects RCE while keeping legitimate rational & transform CAS working
    with pytest.raises(ValueError, match="Disallowed builtin"):
        dispatch_tool_call("math_symbolic", {"expression": "open('README.md')"})
    rpc_bad = handle_jsonrpc_message(
        {
            "jsonrpc": "2.0",
            "id": 99,
            "method": "tools/call",
            "params": {"name": "math_symbolic", "arguments": {"expression": "open('README.md')"}},
        }
    )
    assert rpc_bad is not None and rpc_bad["result"]["isError"] is True

    mcp_ok = dispatch_tool_call(
        "math_symbolic",
        {"expression": "1 / (s * (s + 2))", "modifiers": ["parfrac", "s", "invlaplace", "s", "t"]},
    )
    assert mcp_ok["ok"] is True and "exp(-2*t)" in mcp_ok["result_text"]


def test_program_sandbox_blocks_generator_gi_frame_and_numpy_file_io() -> None:
    # Generator frame escape attempt
    gen_reg = Region(
        id="p_gen",
        kind="program",
        program_lang="python",
        program_target="out",
        program_code="g = (x for x in [1])\nout = 1",
    )
    with pytest.raises(SecurityError):
        execute_program_block(gen_reg, {})

    # Direct frame attribute access attempt
    attr_reg = Region(
        id="p_attr",
        kind="program",
        program_lang="python",
        program_target="out",
        program_code="out = np.loadtxt('pyproject.toml')",
    )
    with pytest.raises(SecurityError):
        execute_program_block(attr_reg, {})

    # Legitimate numerical NumPy usage inside Python program block continues to work
    ok_reg = Region(
        id="p_ok",
        kind="program",
        program_lang="python",
        program_target="out",
        program_code="A = np.array([[2.0, 0.0], [0.0, 4.0]])\nout = float(np.linalg.det(A))",
    )
    val, _ = execute_program_block(ok_reg, {})
    assert val == pytest.approx(8.0)


def test_controls_sandbox_blocks_dunder_var_and_memory_cpu_dos() -> None:
    bad_ctrl = Region(id="c1", kind="control", control_type="slider", control_var="__builtins__", control_value=5)
    with pytest.raises(ControlSandboxError):
        resolve_control_binding(bad_ctrl)

    with pytest.raises(ControlSandboxError):
        run_control_script("s = 'A' * 10000000", {"value": 1})

    with pytest.raises(ControlSandboxError):
        run_control_script("arr = [0] * 1000000", {"value": 1})

    with pytest.raises(ControlSandboxError):
        run_control_script("x = 10 ** 900\ny = x ** 900", {"value": 1})


def test_userefi_wasm_decoder_blocks_locals_oom_and_bad_valtype() -> None:
    # Craft tiny WASM module declaring 0xFFFFFFFF (4,294,967,295) local variables in Code section
    type_sec = _wasm_section(1, _uleb128(1) + b"\x60\x00\x01\x7c")
    func_sec = _wasm_section(3, _uleb128(1) + _uleb128(0))
    huge_locals_body = _uleb128(1) + _uleb128(0xFFFFFFFF) + b"\x7c\x44" + struct.pack("<d", 1.0) + b"\x0b"
    code_sec = _wasm_section(10, _uleb128(1) + _uleb128(len(huge_locals_body)) + huge_locals_body)
    evil_wasm = b"\x00asm" + struct.pack("<I", 1) + type_sec + func_sec + code_sec

    with pytest.raises(WasmSandboxError, match="local variable count"):
        WasmModule(evil_wasm)

    # Unknown value type byte raises WasmSandboxError (not raw KeyError)
    bad_type_sec = _wasm_section(1, _uleb128(1) + b"\x60\x01\x01\x00")
    with pytest.raises(WasmSandboxError, match="value type"):
        WasmModule(b"\x00asm" + struct.pack("<I", 1) + bad_type_sec)


def test_excel_xxe_range_cap_win_device_and_image_bombs(tmp_path: pathlib.Path) -> None:
    # 1. Massive cell range in ExcelComponent formula does not OOM
    res = evaluate_grid_excel_component(
        [["=SUM(A1:XFD1048576)"]],
        outputs=[{"name": "tot", "cell_range": "A1"}],
    )
    assert any("safety limit" in err for err in res["errors"])

    # 2. XXE entity inside embedded .xlsx sharedStrings is NOT expanded
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(
            "xl/workbook.xml",
            b'<?xml version="1.0"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            b'<sheets><sheet name="Sheet1" sheetId="1" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" r:id="rId1"/></sheets></workbook>',
        )
        zf.writestr(
            "xl/sharedStrings.xml",
            b'<?xml version="1.0"?><!DOCTYPE sst [<!ENTITY xxe "EXPANDED_SECRET">]>'
            b'<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><si><t>&xxe;</t></si></sst>',
        )
        zf.writestr(
            "xl/worksheets/sheet1.xml",
            b'<?xml version="1.0"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            b'<sheetData><row r="1"><c r="A1" t="s"><v>0</v></c></row></sheetData></worksheet>',
        )
    rec = recalculate_embedded_xlsx(buf.getvalue(), outputs=[{"name": "cell_a1", "cell_range": "A1"}])
    assert rec["outputs"].get("cell_a1") != "EXPANDED_SECRET"

    # 3. Windows reserved device name with multiple dots is blocked
    with pytest.raises(PermissionError, match="device name"):
        resolve_sandboxed_io_path("CON.backup.csv", sandbox_root=tmp_path)

    # 4. Oversized PNG/BMP/PNM headers are rejected before multi-GB allocation
    fake_ihdr = struct.pack(">IIBBBBB", 50000, 50000, 8, 2, 0, 0, 0)
    fake_png = b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + fake_ihdr + b"\x00\x00\x00\x00"
    with pytest.raises(ValueError, match="PNG dimensions"):
        _decode_png(fake_png)

    fake_bmp = struct.pack("<2sIHHI", b"BM", 100, 0, 0, 54) + struct.pack(
        "<IIIHHIIIIII", 40, 30000, 30000, 1, 24, 0, 0, 2835, 2835, 0, 0
    )
    with pytest.raises(ValueError, match="BMP dimensions"):
        _decode_bmp(fake_bmp)

    with pytest.raises(ValueError, match="PNM dimensions"):
        _decode_pnm(b"P5\n40000 40000\n255\n\x00")


def test_chart_component_sanitizes_svg_style_injection() -> None:
    xss_color = '"/><script>alert(1)</script><rect fill="'
    xss_dash = '2,2" onload="alert(1)'
    ws = Worksheet(
        title="SVG XSS Audit",
        regions=[
            Region(id="m1", kind="math", expression="v := matrix([[1], [2], [3], [4], [9]])", y=10),
            Region(
                id="p_xy",
                kind="plot",
                plot_type="xy",
                plot_exprs=["x^2"],
                plot_series_styles=[{"label": "<b>Curve</b>", "color": xss_color, "dash": xss_dash}],
                y=30,
            ),
            Region(
                id="p_box",
                kind="plot",
                plot_type="boxplot",
                plot_exprs=["v"],
                plot_series_styles=[{"label": "<script>x</script>", "color": xss_color}],
                y=120,
            ),
        ],
    )
    ev = evaluate_worksheet(ws)
    for pid in ("p_xy", "p_box"):
        svg = next(r.result.plot_svg for r in ev.regions if r.id == pid and r.result)
        assert svg is not None
        assert "<script>" not in svg and "onload=" not in svg
        # Must parse as strictly well-formed XML (required for browser & DOCX <asvg:svgBlip>)
        etree.fromstring(svg.encode("utf-8"))


def test_protect_area_mcdx_roundtrip_unlock_and_double_hyphen_comments(tmp_path: pathlib.Path) -> None:
    ws = Worksheet(
        title="Protect Area & Double-Hyphen Roundtrip",
        regions=[
            Region(
                id="custom_secret_area",
                kind="area",
                page=1,
                x=15,
                y=20,
                area_title="Секция 1 -- Закрытая методика",
                area_height_mm=60.0,
            ),
            Region(id="sec_f1", kind="math", page=1, x=20, y=35, expression="k_sec := 42"),
            Region(
                id="ctrl1",
                kind="control",
                page=1,
                x=20,
                y=95,
                control_type="slider",
                control_var="gain",
                control_label="Gain -- A",
                control_value=5,
                control_script="value = value - -1",
            ),
            Region(
                id="tbl1",
                kind="table",
                page=1,
                x=20,
                y=125,
                table_name="T_gost",
                headers=["Марка", "Примечание"],
                rows=[["С245", "--"]],
            ),
            Region(
                id="plt1",
                kind="plot",
                page=1,
                x=20,
                y=165,
                plot_type="xy",
                plot_title="График -- проверка",
                plot_exprs=["x - -2"],
            ),
        ],
    )
    locked_ws = lock_worksheet_area(ws, "custom_secret_area", "StrongPass!2026", iterations=12_000)
    mcdx_path = tmp_path / "protected_roundtrip.mcdx"
    write_mcdx(locked_ws, mcdx_path)
    val_rep = validate_mcdx_archive(mcdx_path)
    assert val_rep["valid"] is True, val_rep["errors"]

    restored_ws = read_mcdx(mcdx_path)
    area_reg = next(r for r in restored_ws.regions if r.kind == "area")
    assert area_reg.id == "custom_secret_area"
    assert area_reg.area_locked is True
    assert area_reg.area_title == "Секция 1 -- Закрытая методика"

    ctrl_reg = next(r for r in restored_ws.regions if r.kind == "control")
    assert ctrl_reg.control_label == "Gain -- A" and "value - -1" in (ctrl_reg.control_script or "")

    tbl_reg = next(r for r in restored_ws.regions if r.kind == "table")
    assert tbl_reg.rows[0][1] == "--"

    plt_reg = next(r for r in restored_ws.regions if r.kind == "plot")
    assert plt_reg.plot_title == "График -- проверка" and plt_reg.plot_exprs == ["x - -2"]

    # Wrong password still fails with AreaDecryptionError
    with pytest.raises(AreaDecryptionError):
        unlock_worksheet_area(restored_ws, area_reg.id, "WrongPassword")

    # Right password unlocks cleanly after .mcdx round-trip and restores child formula!
    unlocked_ws = unlock_worksheet_area(restored_ws, area_reg.id, "StrongPass!2026")
    ev_unlocked = evaluate_worksheet(unlocked_ws)
    restored_math = next(r for r in ev_unlocked.regions if r.expression == "k_sec := 42")
    assert restored_math is not None


def test_http_and_websocket_sandbox_and_path_traversal_guards(tmp_path: pathlib.Path) -> None:
    outside_csv = tmp_path / "outside_secret.csv"
    write_csv_matrix(outside_csv, [[999.0]])
    sandbox_dir = tmp_path / "sandbox"
    sandbox_dir.mkdir()
    write_csv_matrix(sandbox_dir / "allowed.csv", [[12.5]])

    outside_suite = tmp_path / "outside.omath.test.json"
    outside_suite.write_text("[]", encoding="utf-8")

    client = TestClient(create_app(data_root=sandbox_dir))

    # 1. Invalid session_id with path traversal rejected with HTTP 400
    r_sid = client.post("/api/sessions", json={"session_id": "../evil_session"})
    assert r_sid.status_code == 400

    # 2. /api/test/run blocks paths outside EXAMPLES_DIR and sandbox_dir
    r_test_escape = client.post("/api/test/run", json={"paths": [str(outside_suite)]})
    assert r_test_escape.status_code == 403

    r_case_escape = client.post(
        "/api/test/run",
        json={"cases": [{"name": "escape", "sheet": "../../pyproject.toml", "assertions": []}]},
    )
    assert r_case_escape.status_code == 403

    # 3. WebSocket session evaluation enforces excel_sandbox_context(sandbox_dir)
    r_create = client.post("/api/sessions", json={"session_id": "ws_sec_01"})
    assert r_create.status_code == 200
    with client.websocket_connect("/api/sessions/ws_sec_01/ws") as ws_conn:
        init_msg = ws_conn.receive_json()
        assert init_msg["type"] == "snapshot"

        # Escape attempt via WebSocket upsert_region
        ws_conn.send_json(
            {
                "action": "upsert_region",
                "region": {
                    "id": "r_esc",
                    "kind": "math",
                    "operator": "define_eval",
                    "expression": 'X := READCSV("../outside_secret.csv")',
                    "page": 1,
                    "x": 20,
                    "y": 20,
                },
            }
        )
        upd_bad = ws_conn.receive_json()
        reg_bad = upd_bad["worksheet"]["regions"][0]
        assert reg_bad["result"]["ok"] is False
        assert "Access denied" in (reg_bad["result"].get("error") or "")

        # Allowed relative file inside sandbox works over WebSocket
        ws_conn.send_json(
            {
                "action": "upsert_region",
                "region": {
                    "id": "r_esc",
                    "kind": "math",
                    "operator": "define_eval",
                    "expression": 'X := READCSV("allowed.csv")',
                    "page": 1,
                    "x": 20,
                    "y": 20,
                },
            }
        )
        upd_ok = ws_conn.receive_json()
        reg_ok = upd_ok["worksheet"]["regions"][0]
        assert reg_ok["result"]["ok"] is True
        assert reg_ok["result"]["value"] == [[12.5]]

    # 4. SPA static catch-all never serves files outside web/dist on backslash traversal
    r_spa = client.get("/..%5c..%5cpyproject.toml")
    assert "[build-system]" not in r_spa.text


def test_standalone_packaging_scripts_and_meipass_resolvers(monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path) -> None:
    import sys
    import tomllib

    from openmath import template_gallery

    repo_root = pathlib.Path(__file__).resolve().parent.parent

    # 1. Verify pyproject.toml declares all runtime packages required by v0.8.0-v0.8.4
    pyproj = tomllib.loads((repo_root / "pyproject.toml").read_text(encoding="utf-8"))
    deps = " ".join(pyproj["project"]["dependencies"]).lower()
    for pkg in ("cryptography", "pillow", "websockets", "python-multipart", "scipy", "sympy", "pint"):
        assert pkg in deps, f"Missing runtime dependency in pyproject.toml: {pkg}"

    # 2. Verify THIRD_PARTY_NOTICES.md documents cryptography, Pillow, websockets, python-multipart
    notices = (repo_root / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")
    for item in ("cryptography", "Pillow", "websockets", "python-multipart"):
        assert item in notices, f"Missing dependency notice in THIRD_PARTY_NOTICES.md: {item}"

    # 3. Verify Dockerfile ARG matches current SemVer 0.9.3
    dockerfile = (repo_root / "Dockerfile").read_text(encoding="utf-8")
    assert "ARG OPENMATH_VERSION=0.9.3" in dockerfile

    # 4. Verify Windows and Linux standalone packaging scripts keep PyInstaller flags synchronized
    win_ps1 = (repo_root / "packaging" / "windows" / "build_windows_portable.ps1").read_text(encoding="utf-8")
    lin_sh = (repo_root / "packaging" / "linux" / "build_linux_bundle.sh").read_text(encoding="utf-8")
    for script_txt in (win_ps1, lin_sh):
        assert "--collect-submodules openmath" in script_txt
        assert "--collect-submodules uvicorn" in script_txt
        assert "--collect-submodules cryptography" in script_txt
        assert "--hidden-import websockets" in script_txt
        assert "--hidden-import _cffi_backend" in script_txt
        assert "--hidden-import PIL.Image" in script_txt
        assert "schemas" in script_txt

    # 5. Verify _MEIPASS resolution in frozen PyInstaller mode
    fake_meipass = tmp_path / "_internal"
    (fake_meipass / "examples").mkdir(parents=True)
    monkeypatch.delenv("OPENMATH_ROOT", raising=False)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(fake_meipass), raising=False)
    assert template_gallery._examples_dir() == fake_meipass / "examples"

