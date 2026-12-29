"""Unit, worksheet, REST API, and MCP tests for Image Processing, Wavelets/DSP, and UserEFI."""

from __future__ import annotations

import base64
import math
import pathlib

import numpy as np
import pytest
from fastapi.testclient import TestClient

from openmath.engine.evaluator import evaluate_worksheet
from openmath.engine.excel_io import excel_sandbox_context
from openmath.engine.image_processing import (
    READBMP,
    READRGB,
    WRITEBMP,
    WRITERGB,
    canny,
    convol2d,
    dct2d,
    fft2d,
    gaussian_blur,
    idct2d,
    ifft2d,
    median2d,
    rgb_to_gray,
    sobel,
    threshold_otsu,
)
from openmath.units import get_ureg
from openmath.engine.user_efi import (
    DEFAULT_EFI_REGISTRY,
    WasmSandboxError,
    build_simple_wasm_module,
)
from openmath.engine.wavelets_dsp import butter, cheby, dwt, fir, idwt, iir, psd
from openmath.mcp_server import dispatch_tool_call
from openmath.models import Region, Worksheet
from openmath.server import create_app


def _build_hypot_wasm() -> bytes:
    """Assemble WASM `f64 hypot(f64 a, f64 b) = sqrt(a*a + b*b)`."""
    # local.get 0, local.get 0, f64.mul, local.get 1, local.get 1, f64.mul, f64.add, f64.sqrt
    ops = bytes([0x20, 0x00, 0x20, 0x00, 0xA2, 0x20, 0x01, 0x20, 0x01, 0xA2, 0xA0, 0x9F])
    return build_simple_wasm_module("hypot_efi", ["f64", "f64"], "f64", ops)


def _build_sum_to_n_wasm() -> bytes:
    """Assemble WASM `i32 sum_to_n(i32 n)` using a real loop/br_if."""
    # locals: 0=n (param), 1=acc, 2=i
    # loop (0x03 0x40):
    #   acc = acc + i; i = i + 1; br_if 0 (i <= n)
    # end; return acc
    ops = bytes(
        [
            0x03, 0x40,  # loop void
            0x20, 0x01, 0x20, 0x02, 0x6A, 0x21, 0x01,  # acc = acc + i
            0x20, 0x02, 0x41, 0x01, 0x6A, 0x22, 0x02,  # i = i + 1 (tee)
            0x20, 0x00, 0x4C,  # i <= n (i32.le_s)
            0x0D, 0x00,  # br_if 0
            0x0B,  # end loop
            0x20, 0x01,  # local.get acc
        ]
    )
    return build_simple_wasm_module("sum_to_n", ["i32"], "i32", ops, local_types=["i32", "i32"])


def _build_infinite_loop_wasm() -> bytes:
    """Assemble WASM `i32 hang()` containing an unconditional infinite loop."""
    ops = bytes([0x03, 0x40, 0x0C, 0x00, 0x0B, 0x41, 0x00])
    return build_simple_wasm_module("hang", [], "i32", ops)


# ---------------------------------------------------------------------------
# 1. Image Processing tests
# ---------------------------------------------------------------------------


def test_image_io_roundtrip_and_sandbox(tmp_path: pathlib.Path):
    h, w = 5, 7
    r = np.arange(h * w, dtype=float).reshape(h, w) * 5.0
    g = np.full((h, w), 120.0)
    b = np.full((h, w), 200.0)
    rgb_mc = np.hstack([r, g, b])

    with excel_sandbox_context(tmp_path):
        for fname in ("sample.bmp", "sample.png", "sample.ppm"):
            WRITERGB(fname, rgb_mc)
            loaded = READRGB(fname)
            assert loaded.shape == (h, 3 * w)
            assert np.allclose(loaded, rgb_mc, atol=1e-6)

        gray = np.round(rgb_to_gray(rgb_mc))
        for gname in ("gray.bmp", "gray.png", "gray.pgm"):
            WRITEBMP(gname, gray)
            loaded_g = READBMP(gname)
            assert loaded_g.shape == (h, w)
            assert np.allclose(loaded_g, gray, atol=1e-6)

        # Sandbox blocks path traversal & forbidden extensions
        with pytest.raises(PermissionError):
            READRGB("../escape.bmp")
        with pytest.raises(PermissionError):
            WRITERGB("evil.exe", rgb_mc)


def test_image_filters_edges_and_2d_transforms():
    # Salt-and-pepper noise removal via median2d and 2-arg median(img, 3)
    img = np.full((9, 9), 50.0)
    img[4, 4] = 255.0
    den = median2d(img, 3)
    assert den[4, 4] == 50.0

    # convol2d with identity kernel preserves image; blur smooths impulse
    eye = np.array([[0, 0, 0], [0, 1, 0], [0, 0, 0]], dtype=float)
    assert np.allclose(convol2d(img, eye), img)
    blurred = gaussian_blur(img, 1.2)
    assert blurred[4, 4] < 150.0 and blurred[4, 3] > 50.0

    # White square on dark background: Sobel & Canny detect perimeter edges cleanly
    sq = np.zeros((24, 24), dtype=float)
    sq[6:18, 6:18] = 200.0
    grad = sobel(sq)
    assert float(np.max(grad)) > 100.0
    edges = canny(sq, sigma=1.0, low_ratio=0.1, high_ratio=0.3)
    assert edges.shape == sq.shape
    assert set(np.unique(edges)).issubset({0.0, 1.0})
    assert 30 <= float(np.sum(edges)) <= 120
    # Center of square has no edge
    assert edges[12, 12] == 0.0

    # Otsu threshold separates foreground from background
    mask = threshold_otsu(sq)
    assert np.all(mask[7:17, 7:17] == 1.0)
    assert np.all(mask[0:4, 0:4] == 0.0)

    # 2D FFT / IFFT and 2D DCT / IDCT exact reconstruction
    rng = np.random.default_rng(42)
    mat = rng.uniform(0.0, 255.0, size=(8, 8))
    assert np.allclose(ifft2d(fft2d(mat)), mat, atol=1e-10)
    assert np.allclose(idct2d(dct2d(mat)), mat, atol=1e-10)

    # Worksheet integration: both 1D statistical median(v) and 2D median(img, 3) work
    ws = Worksheet(
        title="Image Processing Check",
        regions=[
            Region(id="v1", kind="math", expression="v := [1, 10, 2, 8, 3]", operator="define"),
            Region(id="m1", kind="math", expression="m_stat := median(v)", operator="define_eval"),
            Region(id="m2", kind="math", expression="img := [[50,50,50],[50,255,50],[50,50,50]]", operator="define"),
            Region(id="m3", kind="math", expression="clean := median(img, 3)", operator="define_eval"),
            Region(id="m4", kind="math", expression="c_val := clean[1, 1]", operator="define_eval"),
        ],
    )
    ev = evaluate_worksheet(ws)
    res_map = {r.id: r.result for r in ev.regions}
    assert res_map["m1"].ok and math.isclose(float(res_map["m1"].value), 3.0)
    assert res_map["m4"].ok and math.isclose(float(res_map["m4"].value), 50.0)


# ---------------------------------------------------------------------------
# 2. Wavelets & DSP tests
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("wavelet", ["haar", "db2", "db4", "db6", "sym4"])
def test_dwt_idwt_exact_reconstruction_and_units(wavelet: str):
    ureg = get_ureg()
    t = np.linspace(0.0, 1.0, 64, endpoint=False)
    sig = (np.sin(2.0 * math.pi * 3.0 * t) + 0.5 * np.cos(2.0 * math.pi * 11.0 * t)) * ureg.volt
    coeffs = dwt(sig, wavelet)
    assert isinstance(coeffs, ureg.Quantity)
    rec = idwt(coeffs, wavelet)
    assert isinstance(rec, ureg.Quantity)
    assert np.allclose(rec.to("V").magnitude, sig.to("V").magnitude, atol=1e-11)

    # Also test split (cA, cD) call
    half = coeffs.magnitude.size // 2
    rec_split = idwt(coeffs.magnitude[:half], coeffs.magnitude[half:], wavelet)
    assert np.allclose(rec_split, sig.magnitude, atol=1e-11)


def test_dsp_fir_iir_butter_cheby_psd_and_worksheet():
    ureg = get_ureg()
    fs = 500.0 * ureg.Hz
    t = np.arange(0, 500) / 500.0
    low_tone = np.sin(2.0 * math.pi * 5.0 * t)
    high_tone = 0.8 * np.sin(2.0 * math.pi * 80.0 * t)
    sig = (low_tone + high_tone) * ureg.volt

    # Lowpass at 20 Hz removes 80 Hz tone while preserving 5 Hz tone
    y_fir = fir(sig, 20.0 * ureg.Hz, fs=fs, numtaps=51, btype="low")
    y_but = butter(sig, 20.0 * ureg.Hz, fs=fs, order=4, btype="low")
    y_ch1 = cheby(sig, 20.0 * ureg.Hz, fs=fs, order=4, rp=0.5, btype="low", kind=1)
    y_ch2 = cheby(sig, 20.0 * ureg.Hz, fs=fs, order=4, rp=30.0, btype="low", kind=2)

    sl = slice(60, 440)
    for y_q in (y_fir, y_but, y_ch1, y_ch2):
        assert isinstance(y_q, ureg.Quantity)
        err_rms = float(np.sqrt(np.mean((y_q.to("V").magnitude[sl] - low_tone[sl]) ** 2)))
        assert err_rms < 0.08

    # Direct IIR moving average / first-order exponential filter
    y_iir = iir(sig, [0.2], [1.0, -0.8], zero_phase=True)
    assert isinstance(y_iir, ureg.Quantity)
    assert y_iir.magnitude.shape == (500,)

    # Welch PSD detects dominant 50 Hz spectral peak
    t2 = np.arange(0, 1024) / 1000.0
    tone50 = np.sin(2.0 * math.pi * 50.0 * t2)
    spec = psd(tone50, fs=1000.0 * ureg.Hz, nperseg=256)
    assert spec.ndim == 2 and spec.shape[1] == 2
    peak_freq = float(spec[int(np.argmax(spec[:, 1])), 0])
    assert abs(peak_freq - 50.0) <= 5.0

    # End-to-end worksheet evaluation
    ws = Worksheet(
        title="DSP Worksheet",
        regions=[
            Region(id="s1", kind="math", expression="x := [1, 2, 3, 4, 5, 6, 7, 8]", operator="define"),
            Region(id="s2", kind="math", expression="w := dwt(x, \"db2\")", operator="define_eval"),
            Region(id="s3", kind="math", expression="xr := idwt(w, \"db2\")", operator="define_eval"),
            Region(id="s4", kind="math", expression="err := max(abs(xr - x))", operator="define_eval"),
        ],
    )
    ev = evaluate_worksheet(ws)
    err_r = next(r for r in ev.regions if r.id == "s4")
    assert err_r.result is not None and err_r.result.ok
    assert float(err_r.result.value) < 1e-11


# ---------------------------------------------------------------------------
# 3. UserEFI (C / Rust / WASM Sandbox) tests
# ---------------------------------------------------------------------------


def test_user_efi_wasm_execution_units_sandbox_rest_and_mcp():
    hypot_wasm = _build_hypot_wasm()
    sum_wasm = _build_sum_to_n_wasm()
    hang_wasm = _build_infinite_loop_wasm()

    try:
        # 1. Register WASM function with Pint units and evaluate directly inside a worksheet
        spec = DEFAULT_EFI_REGISTRY.register_wasm(
            "wasm_hypot",
            hypot_wasm,
            export_name="hypot_efi",
            runtime="rust_wasm",
            param_units=["mm", "mm"],
            return_unit="mm",
            description="2D Euclidean hypotenuse in WASM",
        )
        assert spec.param_types == ["f64", "f64"]
        assert spec.return_type == "f64"

        ws = Worksheet(
            title="UserEFI Worksheet",
            regions=[
                Region(id="e1", kind="math", expression="dx := 0.03 m", operator="define"),
                Region(id="e2", kind="math", expression="dy := 40 mm", operator="define"),
                Region(id="e3", kind="math", expression="d_res := wasm_hypot(dx, dy)", operator="define_eval", result_unit="mm"),
            ],
        )
        ev = evaluate_worksheet(ws)
        d_r = next(r for r in ev.regions if r.id == "e3")
        assert d_r.result is not None and d_r.result.ok
        assert math.isclose(float(d_r.result.value), 50.0, rel_tol=1e-9)
        assert d_r.result.unit == "mm"

        # 2. Loop execution and fuel-limit sandbox guard against infinite loops
        DEFAULT_EFI_REGISTRY.register_wasm("wasm_sum", sum_wasm, export_name="sum_to_n")
        assert DEFAULT_EFI_REGISTRY.call("wasm_sum", 10) == 55

        DEFAULT_EFI_REGISTRY.register_wasm("wasm_hang", hang_wasm, export_name="hang", max_fuel=200)
        with pytest.raises(WasmSandboxError, match="fuel"):
            DEFAULT_EFI_REGISTRY.call("wasm_hang")

        # 3. Native .dll/.so loading is explicitly forbidden
        with pytest.raises(PermissionError):
            DEFAULT_EFI_REGISTRY.register_wasm("evil_dll", hypot_wasm, runtime="native_dll")

        # 4. REST API lifecycle
        client = TestClient(create_app())
        b64_hypot = base64.b64encode(hypot_wasm).decode("ascii")
        r_reg = client.post(
            "/api/efi/register",
            json={
                "name": "api_hypot",
                "wasm_base64": b64_hypot,
                "export_name": "hypot_efi",
                "runtime": "c_wasm",
                "return_unit": "m",
            },
        )
        assert r_reg.status_code == 200 and r_reg.json()["ok"] is True

        r_list = client.get("/api/efi/functions")
        assert r_list.status_code == 200
        assert any(f["name"] == "api_hypot" for f in r_list.json()["functions"])

        r_call = client.post("/api/efi/call", json={"name": "api_hypot", "args": [3.0, 4.0]})
        assert r_call.status_code == 200
        assert math.isclose(float(r_call.json()["value"]), 5.0, rel_tol=1e-9)
        assert r_call.json()["unit"] == "meter"

        r_del = client.delete("/api/efi/functions/api_hypot")
        assert r_del.status_code == 200 and r_del.json()["removed"] is True

        # 5. MCP `efi_registry` lifecycle + C/Rust SDK template scaffolding
        tpl_rust = dispatch_tool_call("efi_registry", {"action": "sdk_template", "language": "rust", "name": "stress_vm"})
        assert tpl_rust["ok"] is True and "wasm32-unknown-unknown" in tpl_rust["source"]

        tpl_c = dispatch_tool_call("efi_registry", {"action": "sdk_template", "language": "c", "name": "stress_vm"})
        assert tpl_c["ok"] is True and "--target=wasm32" in tpl_c["source"]

        m_reg = dispatch_tool_call(
            "efi_registry",
            {"action": "register_wasm", "name": "mcp_hypot", "wasm_base64": b64_hypot, "export_name": "hypot_efi"},
        )
        assert m_reg["ok"] is True
        m_call = dispatch_tool_call("efi_registry", {"action": "call", "name": "mcp_hypot", "args": [5.0, 12.0]})
        assert m_call["ok"] is True and math.isclose(float(m_call["value"]), 13.0, rel_tol=1e-9)
        m_unreg = dispatch_tool_call("efi_registry", {"action": "unregister", "name": "mcp_hypot"})
        assert m_unreg["ok"] is True and m_unreg["removed"] is True
    finally:
        for fn in ("wasm_hypot", "wasm_sum", "wasm_hang", "api_hypot", "mcp_hypot"):
            DEFAULT_EFI_REGISTRY.unregister(fn)
