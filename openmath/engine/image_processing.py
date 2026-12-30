"""Image processing and 2D spectral builtins for OpenMath (Apache-2.0, NumPy + SciPy).

Provides Mathcad-compatible image I/O and 2D signal/image filters with strict
path-sandbox enforcement via `resolve_sandboxed_io_path`:
- `READRGB`, `WRITERGB`, `READBMP`, `WRITEBMP` (pure built-in BMP/PNG/PPM/PGM codecs)
- `rgb_to_gray`, `convol2d`, `median2d` (`median_filter2d`), `gaussian_blur`
- `sobel`, `canny`, `fft2d`, `ifft2d`, `dct2d`, `idct2d`, `threshold_otsu`
"""

from __future__ import annotations

import pathlib
import struct
import zlib
from typing import Any

import numpy as np
import pint
from scipy import fft as sp_fft
from scipy import ndimage as sp_ndimage
from scipy import signal as sp_signal

from openmath.engine.excel_io import resolve_sandboxed_io_path

ALLOWED_IMAGE_EXTENSIONS = frozenset({".bmp", ".png", ".ppm", ".pgm"})
_MAX_IMAGE_PIXELS = 16_777_216  # 4096 x 4096 safety cap against decompression bombs


def _as_2d_float(img: Any, name: str = "img") -> np.ndarray:
    """Convert input array/Quantity to a 2D float64 NumPy matrix."""
    raw = img.magnitude if isinstance(img, pint.Quantity) else img
    arr = np.asarray(raw, dtype=float)
    if arr.ndim == 1:
        arr = arr.reshape(1, -1)
    if arr.ndim != 2:
        raise ValueError(f"{name} expects a 2D matrix, got shape {arr.shape}")
    if arr.size == 0:
        raise ValueError(f"{name} cannot be empty")
    return arr


def _as_scalar_float(val: Any) -> float:
    raw = val.magnitude if isinstance(val, pint.Quantity) else val
    arr = np.asarray(raw, dtype=float).ravel()
    if arr.size == 0:
        raise ValueError("Expected scalar numeric argument")
    return float(arr[0])


def _as_scalar_int(val: Any) -> int:
    return int(round(_as_scalar_float(val)))


# ---------------------------------------------------------------------------
# Pure Apache-2.0 BMP (8-bit grayscale & 24/32-bit RGB) and PNG/PPM/PGM codecs
# ---------------------------------------------------------------------------


def _encode_bmp_24(rgb: np.ndarray) -> bytes:
    """Encode an (H, W, 3) uint8 RGB array into an uncompressed 24-bit Windows BMP."""
    h, w, ch = rgb.shape
    if ch != 3:
        raise ValueError("24-bit BMP requires 3 channels (H, W, 3)")
    row_stride = (w * 3 + 3) & ~3
    pad = row_stride - w * 3
    pixel_size = row_stride * h
    file_size = 54 + pixel_size

    file_hdr = struct.pack("<2sIHHI", b"BM", file_size, 0, 0, 54)
    dib_hdr = struct.pack(
        "<IIIHHIIIIII",
        40,  # BITMAPINFOHEADER size
        w,
        h,  # positive height = bottom-up rows
        1,  # planes
        24,  # bits per pixel
        0,  # BI_RGB
        pixel_size,
        2835,  # 72 DPI X
        2835,  # 72 DPI Y
        0,
        0,
    )
    # BMP stores BGR bottom-to-top
    bgr_flipped = np.ascontiguousarray(rgb[::-1, :, ::-1], dtype=np.uint8)
    if pad == 0:
        body = bgr_flipped.tobytes()
    else:
        pad_bytes = b"\x00" * pad
        body = b"".join(bgr_flipped[r].tobytes() + pad_bytes for r in range(h))
    return file_hdr + dib_hdr + body


def _encode_bmp_8(gray: np.ndarray) -> bytes:
    """Encode an (H, W) uint8 grayscale array into an uncompressed 8-bit paletted BMP."""
    h, w = gray.shape
    row_stride = (w + 3) & ~3
    pad = row_stride - w
    pixel_size = row_stride * h
    palette_size = 256 * 4
    offset = 54 + palette_size
    file_size = offset + pixel_size

    file_hdr = struct.pack("<2sIHHI", b"BM", file_size, 0, 0, offset)
    dib_hdr = struct.pack(
        "<IIIHHIIIIII",
        40,
        w,
        h,
        1,
        8,
        0,
        pixel_size,
        2835,
        2835,
        256,
        256,
    )
    palette = b"".join(struct.pack("<BBBB", i, i, i, 0) for i in range(256))
    flipped = np.ascontiguousarray(gray[::-1, :], dtype=np.uint8)
    if pad == 0:
        body = flipped.tobytes()
    else:
        pad_bytes = b"\x00" * pad
        body = b"".join(flipped[r].tobytes() + pad_bytes for r in range(h))
    return file_hdr + dib_hdr + palette + body


def _decode_bmp(data: bytes) -> tuple[np.ndarray, bool]:
    """Decode uncompressed 8/24/32-bit BMP into (array, is_rgb).

    Returns (H, W, 3) uint8 when `is_rgb` is True, or (H, W) uint8 when grayscale.
    """
    if len(data) < 54 or data[:2] != b"BM":
        raise ValueError("Invalid BMP header")
    pixel_offset = struct.unpack_from("<I", data, 10)[0]
    dib_size = struct.unpack_from("<I", data, 14)[0]
    if dib_size < 40:
        raise ValueError(f"Unsupported BMP DIB header size: {dib_size}")
    w, raw_h, planes, bpp, compression = struct.unpack_from("<iiHHI", data, 18)
    if planes != 1 or compression != 0:
        raise ValueError(f"Unsupported BMP format (planes={planes}, compression={compression})")
    if w <= 0 or raw_h == 0:
        raise ValueError(f"Invalid BMP dimensions: {w}x{raw_h}")
    top_down = raw_h < 0
    h = abs(raw_h)
    if w > 16384 or h > 16384 or w * h > _MAX_IMAGE_PIXELS:
        raise ValueError(f"BMP dimensions {w}x{h} exceed safety cap ({_MAX_IMAGE_PIXELS} pixels)")

    if bpp == 8:
        palette_offset = 14 + dib_size
        palette_count = max(0, (pixel_offset - palette_offset) // 4)
        palette_rgb = None
        if palette_count >= 256 and palette_offset + 256 * 4 <= len(data):
            pal = np.frombuffer(data, dtype=np.uint8, count=256 * 4, offset=palette_offset).reshape(256, 4)
            # Check if palette is grayscale (B == G == R)
            if not (np.array_equal(pal[:, 0], pal[:, 1]) and np.array_equal(pal[:, 1], pal[:, 2])):
                palette_rgb = pal[:, [2, 1, 0]]
        row_stride = (w + 3) & ~3
        if pixel_offset + (h - 1) * row_stride + w > len(data):
            raise ValueError("Truncated 8-bit BMP pixel buffer")
        rows = np.empty((h, w), dtype=np.uint8)
        for r in range(h):
            src_pos = pixel_offset + r * row_stride
            dst_r = r if top_down else (h - 1 - r)
            rows[dst_r] = np.frombuffer(data, dtype=np.uint8, count=w, offset=src_pos)
        if palette_rgb is not None:
            return palette_rgb[rows], True
        return rows, False

    if bpp in (24, 32):
        ch = bpp // 8
        row_stride = (w * ch + 3) & ~3
        if pixel_offset + (h - 1) * row_stride + w * ch > len(data):
            raise ValueError("Truncated 24/32-bit BMP pixel buffer")
        rgb = np.empty((h, w, 3), dtype=np.uint8)
        for r in range(h):
            src_pos = pixel_offset + r * row_stride
            dst_r = r if top_down else (h - 1 - r)
            row_raw = np.frombuffer(data, dtype=np.uint8, count=w * ch, offset=src_pos).reshape(w, ch)
            rgb[dst_r, :, 0] = row_raw[:, 2]
            rgb[dst_r, :, 1] = row_raw[:, 1]
            rgb[dst_r, :, 2] = row_raw[:, 0]
        return rgb, True

    raise ValueError(f"Unsupported BMP bit depth: {bpp}")


def _png_chunk(chunk_type: bytes, payload: bytes) -> bytes:
    crc = zlib.crc32(chunk_type + payload) & 0xFFFFFFFF
    return struct.pack(">I", len(payload)) + chunk_type + payload + struct.pack(">I", crc)


def _encode_png(arr: np.ndarray, is_rgb: bool) -> bytes:
    """Encode (H, W) uint8 grayscale or (H, W, 3) uint8 RGB into a standard PNG."""
    if is_rgb:
        h, w, ch = arr.shape
        if ch != 3:
            raise ValueError("RGB PNG requires (H, W, 3)")
        color_type = 2
        raw_rows = b"".join(b"\x00" + np.ascontiguousarray(arr[r], dtype=np.uint8).tobytes() for r in range(h))
    else:
        h, w = arr.shape
        color_type = 0
        raw_rows = b"".join(b"\x00" + np.ascontiguousarray(arr[r], dtype=np.uint8).tobytes() for r in range(h))

    ihdr = struct.pack(">IIBBBBB", w, h, 8, color_type, 0, 0, 0)
    idat = zlib.compress(raw_rows, level=6)
    return b"\x89PNG\r\n\x1a\n" + _png_chunk(b"IHDR", ihdr) + _png_chunk(b"IDAT", idat) + _png_chunk(b"IEND", b"")


def _paeth_predictor(a: int, b: int, c: int) -> int:
    p = a + b - c
    pa = abs(p - a)
    pb = abs(p - b)
    pc = abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    if pb <= pc:
        return b
    return c


def _decode_png(data: bytes) -> tuple[np.ndarray, bool]:
    """Decode standard 8-bit grayscale/RGB/RGBA PNG without external libraries."""
    if len(data) < 33 or data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("Invalid PNG signature")
    pos = 8
    width = height = bit_depth = color_type = 0
    idat_parts: list[bytes] = []
    while pos + 8 <= len(data):
        length = struct.unpack_from(">I", data, pos)[0]
        ctype = data[pos + 4 : pos + 8]
        payload = data[pos + 8 : pos + 8 + length]
        pos += 12 + length
        if ctype == b"IHDR":
            width, height, bit_depth, color_type, comp, filt, interlace = struct.unpack(">IIBBBBB", payload)
            if bit_depth != 8 or comp != 0 or filt != 0 or interlace != 0:
                raise ValueError(
                    f"Unsupported PNG parameters (bit_depth={bit_depth}, color={color_type}, interlace={interlace})"
                )
        elif ctype == b"IDAT":
            idat_parts.append(payload)
        elif ctype == b"IEND":
            break

    bpp_map = {0: 1, 2: 3, 6: 4}
    if color_type not in bpp_map:
        raise ValueError(f"Unsupported PNG color type: {color_type}")
    if width <= 0 or height <= 0 or width > 16384 or height > 16384 or width * height > _MAX_IMAGE_PIXELS:
        raise ValueError(f"Invalid or excessive PNG dimensions: {width}x{height}")
    bpp = bpp_map[color_type]
    stride = width * bpp
    expected_raw = height * (stride + 1)
    dobj = zlib.decompressobj()
    raw = dobj.decompress(b"".join(idat_parts), max_length=expected_raw + 64)
    if dobj.unconsumed_tail:
        raise ValueError("PNG compressed stream exceeds declared image dimensions")
    if len(raw) < expected_raw:
        raise ValueError("Truncated PNG image stream")
    recon = np.zeros((height, stride), dtype=np.uint8)
    idx = 0
    for r in range(height):
        ftype = raw[idx]
        idx += 1
        row_in = raw[idx : idx + stride]
        idx += stride
        cur = bytearray(stride)
        prev = recon[r - 1] if r > 0 else None
        if ftype == 0:
            cur[:] = row_in
        elif ftype == 1:
            for i in range(stride):
                left = cur[i - bpp] if i >= bpp else 0
                cur[i] = (row_in[i] + left) & 0xFF
        elif ftype == 2:
            for i in range(stride):
                up = int(prev[i]) if prev is not None else 0
                cur[i] = (row_in[i] + up) & 0xFF
        elif ftype == 3:
            for i in range(stride):
                left = cur[i - bpp] if i >= bpp else 0
                up = int(prev[i]) if prev is not None else 0
                cur[i] = (row_in[i] + ((left + up) >> 1)) & 0xFF
        elif ftype == 4:
            for i in range(stride):
                left = cur[i - bpp] if i >= bpp else 0
                up = int(prev[i]) if prev is not None else 0
                up_left = int(prev[i - bpp]) if (prev is not None and i >= bpp) else 0
                cur[i] = (row_in[i] + _paeth_predictor(left, up, up_left)) & 0xFF
        else:
            raise ValueError(f"Unknown PNG filter type: {ftype}")
        recon[r] = np.frombuffer(cur, dtype=np.uint8)

    if color_type == 0:
        return recon.reshape(height, width), False
    if color_type == 2:
        return recon.reshape(height, width, 3), True
    return recon.reshape(height, width, 4)[:, :, :3].copy(), True


def _decode_pnm(data: bytes) -> tuple[np.ndarray, bool]:
    """Decode binary PGM (P5) or PPM (P6)."""
    idx = 0
    tokens: list[bytes] = []
    n = len(data)
    while len(tokens) < 4 and idx < n:
        while idx < n and data[idx : idx + 1] in b" \t\r\n":
            idx += 1
        if idx < n and data[idx : idx + 1] == b"#":
            while idx < n and data[idx : idx + 1] != b"\n":
                idx += 1
            continue
        start = idx
        while idx < n and data[idx : idx + 1] not in b" \t\r\n#":
            idx += 1
        if idx > start:
            tokens.append(data[start:idx])
    if len(tokens) < 4:
        raise ValueError("Invalid PNM header")
    magic, w_b, h_b, maxval_b = tokens
    w, h, maxval = int(w_b), int(h_b), int(maxval_b)
    if w <= 0 or h <= 0 or w > 16384 or h > 16384 or w * h > _MAX_IMAGE_PIXELS:
        raise ValueError(f"Invalid or excessive PNM dimensions: {w}x{h}")
    if maxval != 255:
        raise ValueError(f"Unsupported PNM maxval: {maxval}")
    # Skip single whitespace byte after maxval
    idx += 1
    if magic == b"P5":
        if idx + h * w > len(data):
            raise ValueError("Truncated PGM pixel buffer")
        arr = np.frombuffer(data, dtype=np.uint8, count=h * w, offset=idx).reshape(h, w).copy()
        return arr, False
    if magic == b"P6":
        if idx + h * w * 3 > len(data):
            raise ValueError("Truncated PPM pixel buffer")
        arr = np.frombuffer(data, dtype=np.uint8, count=h * w * 3, offset=idx).reshape(h, w, 3).copy()
        return arr, True
    raise ValueError(f"Unsupported PNM magic: {magic!r}")


def _read_image_bytes(resolved: pathlib.Path) -> tuple[np.ndarray, bool]:
    data = resolved.read_bytes()
    ext = resolved.suffix.lower()
    if ext == ".bmp" or data[:2] == b"BM":
        return _decode_bmp(data)
    if ext == ".png" or data[:8] == b"\x89PNG\r\n\x1a\n":
        return _decode_png(data)
    if ext in (".ppm", ".pgm") or data[:2] in (b"P5", b"P6"):
        return _decode_pnm(data)
    raise ValueError(f"Unsupported image format: {ext}")


# ---------------------------------------------------------------------------
# Public Mathcad-compatible Image Processing builtins
# ---------------------------------------------------------------------------


def READRGB(path: str) -> np.ndarray:
    """Read an image file (BMP/PNG/PPM) as a Mathcad-compatible H x (3*W) `[R | G | B]` float matrix."""
    resolved = resolve_sandboxed_io_path(path, allowed_extensions=ALLOWED_IMAGE_EXTENSIONS)
    if not resolved.exists():
        raise FileNotFoundError(f"Image file not found: {resolved.name}")
    arr, is_rgb = _read_image_bytes(resolved)
    if is_rgb:
        r = arr[:, :, 0].astype(float)
        g = arr[:, :, 1].astype(float)
        b = arr[:, :, 2].astype(float)
    else:
        r = g = b = arr.astype(float)
    return np.hstack([r, g, b])


def WRITERGB(path: str, img: Any) -> np.ndarray:
    """Write a Mathcad-compatible H x (3*W) `[R | G | B]` (or H x W x 3) matrix to a BMP/PNG/PPM file."""
    resolved = resolve_sandboxed_io_path(path, allowed_extensions=ALLOWED_IMAGE_EXTENSIONS)
    raw = img.magnitude if isinstance(img, pint.Quantity) else img
    arr = np.asarray(raw, dtype=float)
    if arr.ndim == 3 and arr.shape[2] == 3:
        rgb_u8 = np.clip(np.rint(arr), 0, 255).astype(np.uint8)
        out_2d = np.hstack([rgb_u8[:, :, 0].astype(float), rgb_u8[:, :, 1].astype(float), rgb_u8[:, :, 2].astype(float)])
    elif arr.ndim == 2 and arr.shape[1] % 3 == 0 and arr.shape[1] >= 3:
        w = arr.shape[1] // 3
        r = np.clip(np.rint(arr[:, :w]), 0, 255).astype(np.uint8)
        g = np.clip(np.rint(arr[:, w : 2 * w]), 0, 255).astype(np.uint8)
        b = np.clip(np.rint(arr[:, 2 * w :]), 0, 255).astype(np.uint8)
        rgb_u8 = np.stack([r, g, b], axis=-1)
        out_2d = np.hstack([r.astype(float), g.astype(float), b.astype(float)])
    else:
        raise ValueError(f"WRITERGB expects H x (3*W) or (H, W, 3) array, got shape {arr.shape}")

    resolved.parent.mkdir(parents=True, exist_ok=True)
    ext = resolved.suffix.lower()
    if ext == ".bmp":
        resolved.write_bytes(_encode_bmp_24(rgb_u8))
    elif ext == ".png":
        resolved.write_bytes(_encode_png(rgb_u8, is_rgb=True))
    elif ext == ".ppm":
        h, w, _ = rgb_u8.shape
        header = f"P6\n{w} {h}\n255\n".encode("ascii")
        resolved.write_bytes(header + np.ascontiguousarray(rgb_u8).tobytes())
    else:
        raise ValueError(f"WRITERGB does not support extension '{ext}' (use .bmp, .png, or .ppm)")
    return out_2d


def READBMP(path: str) -> np.ndarray:
    """Read a BMP/PNG/PGM image file as a 2D grayscale H x W float matrix (0..255)."""
    resolved = resolve_sandboxed_io_path(path, allowed_extensions=ALLOWED_IMAGE_EXTENSIONS)
    if not resolved.exists():
        raise FileNotFoundError(f"Image file not found: {resolved.name}")
    arr, is_rgb = _read_image_bytes(resolved)
    if is_rgb:
        gray = 0.299 * arr[:, :, 0].astype(float) + 0.587 * arr[:, :, 1].astype(float) + 0.114 * arr[:, :, 2].astype(float)
        return np.round(gray, 6)
    return arr.astype(float)


def WRITEBMP(path: str, img: Any) -> np.ndarray:
    """Write a 2D grayscale H x W matrix (0..255) to an 8-bit BMP/PNG/PGM file."""
    resolved = resolve_sandboxed_io_path(path, allowed_extensions=ALLOWED_IMAGE_EXTENSIONS)
    arr = _as_2d_float(img, "WRITEBMP")
    gray_u8 = np.clip(np.rint(arr), 0, 255).astype(np.uint8)
    resolved.parent.mkdir(parents=True, exist_ok=True)
    ext = resolved.suffix.lower()
    if ext == ".bmp":
        resolved.write_bytes(_encode_bmp_8(gray_u8))
    elif ext == ".png":
        resolved.write_bytes(_encode_png(gray_u8, is_rgb=False))
    elif ext == ".pgm":
        h, w = gray_u8.shape
        header = f"P5\n{w} {h}\n255\n".encode("ascii")
        resolved.write_bytes(header + np.ascontiguousarray(gray_u8).tobytes())
    else:
        raise ValueError(f"WRITEBMP does not support extension '{ext}' (use .bmp, .png, or .pgm)")
    return gray_u8.astype(float)


def rgb_to_gray(img: Any) -> np.ndarray:
    """Convert a Mathcad H x (3*W) `[R | G | B]` matrix to H x W grayscale (ITU-R BT.601)."""
    arr = _as_2d_float(img, "rgb_to_gray")
    if arr.shape[1] % 3 != 0 or arr.shape[1] < 3:
        raise ValueError(f"rgb_to_gray expects H x (3*W) matrix, got shape {arr.shape}")
    w = arr.shape[1] // 3
    return 0.299 * arr[:, :w] + 0.587 * arr[:, w : 2 * w] + 0.114 * arr[:, 2 * w :]


def convol2d(img: Any, kernel: Any, mode: str = "same") -> np.ndarray:
    """Compute 2D discrete convolution of matrix `img` with `kernel` (`same`, `full`, or `valid`)."""
    a = _as_2d_float(img, "convol2d(img)")
    k = _as_2d_float(kernel, "convol2d(kernel)")
    m = str(mode).strip().lower()
    if m not in ("same", "full", "valid"):
        raise ValueError(f"convol2d mode must be 'same', 'full', or 'valid', got {mode!r}")
    return np.asarray(sp_signal.convolve2d(a, k, mode=m, boundary="fill", fillvalue=0.0), dtype=float)


def median2d(img: Any, size: Any = 3) -> np.ndarray:
    """Apply a 2D median filter of window `size` (odd integer >= 1) to remove salt-and-pepper noise."""
    a = _as_2d_float(img, "median2d")
    sz = _as_scalar_int(size)
    if sz < 1 or sz > 65:
        raise ValueError(f"median2d window size must be in [1, 65], got {sz}")
    return np.asarray(sp_ndimage.median_filter(a, size=sz, mode="nearest"), dtype=float)


def gaussian_blur(img: Any, sigma: Any = 1.0) -> np.ndarray:
    """Apply an isotropic 2D Gaussian low-pass filter with standard deviation `sigma`."""
    a = _as_2d_float(img, "gaussian_blur")
    s = _as_scalar_float(sigma)
    if s < 0.0:
        raise ValueError("gaussian_blur sigma must be >= 0")
    if s == 0.0:
        return a.copy()
    return np.asarray(sp_ndimage.gaussian_filter(a, sigma=s, mode="nearest"), dtype=float)


def sobel(img: Any) -> np.ndarray:
    """Compute 2D Sobel gradient magnitude `sqrt(Gx^2 + Gy^2)` for edge detection."""
    a = _as_2d_float(img, "sobel")
    gx = sp_ndimage.sobel(a, axis=1, mode="nearest")
    gy = sp_ndimage.sobel(a, axis=0, mode="nearest")
    return np.hypot(gx, gy)


def canny(img: Any, sigma: Any = 1.0, low_ratio: Any = 0.1, high_ratio: Any = 0.25) -> np.ndarray:
    """Detect 2D edges via Canny algorithm (Gaussian blur, Sobel, NMS, dual-threshold hysteresis).

    Returns a binary 2D matrix (`0.0` background, `1.0` detected edges).
    """
    a = _as_2d_float(img, "canny")
    s = _as_scalar_float(sigma)
    lo_r = _as_scalar_float(low_ratio)
    hi_r = _as_scalar_float(high_ratio)
    if s < 0.0:
        raise ValueError("canny sigma must be >= 0")
    if not (0.0 <= lo_r <= hi_r <= 1.0):
        raise ValueError("canny requires 0 <= low_ratio <= high_ratio <= 1")

    smoothed = sp_ndimage.gaussian_filter(a, sigma=s, mode="nearest") if s > 0.0 else a.copy()
    gx = sp_ndimage.sobel(smoothed, axis=1, mode="nearest")
    gy = sp_ndimage.sobel(smoothed, axis=0, mode="nearest")
    mag = np.hypot(gx, gy)
    max_mag = float(np.max(mag))
    if max_mag <= 1e-12:
        return np.zeros_like(a, dtype=float)

    angle = (np.degrees(np.arctan2(gy, gx)) + 180.0) % 180.0
    h, w = mag.shape
    nms = np.zeros_like(mag)

    # Non-maximum suppression along quantized gradient direction (0, 45, 90, 135 deg)
    for r in range(1, h - 1):
        for c in range(1, w - 1):
            ang = angle[r, c]
            m = mag[r, c]
            if (ang < 22.5) or (ang >= 157.5):
                n1, n2 = mag[r, c - 1], mag[r, c + 1]
            elif 22.5 <= ang < 67.5:
                n1, n2 = mag[r - 1, c + 1], mag[r + 1, c - 1]
            elif 67.5 <= ang < 112.5:
                n1, n2 = mag[r - 1, c], mag[r + 1, c]
            else:
                n1, n2 = mag[r - 1, c - 1], mag[r + 1, c + 1]
            if m >= n1 and m >= n2:
                nms[r, c] = m

    high_thr = max_mag * hi_r
    low_thr = max_mag * lo_r
    strong = nms >= high_thr
    weak = (nms >= low_thr) & (~strong)

    # Hysteresis edge tracking via 8-connected BFS from strong edge pixels
    edges = strong.copy()
    stack = list(zip(*np.nonzero(strong)))
    while stack:
        cr, cc = stack.pop()
        for dr in (-1, 0, 1):
            for dc in (-1, 0, 1):
                if dr == 0 and dc == 0:
                    continue
                nr, nc = cr + dr, cc + dc
                if 0 <= nr < h and 0 <= nc < w and weak[nr, nc] and not edges[nr, nc]:
                    edges[nr, nc] = True
                    stack.append((nr, nc))

    return edges.astype(float)


def fft2d(img: Any) -> np.ndarray:
    """Compute the 2D Fast Fourier Transform of a 2D image/matrix."""
    raw = img.magnitude if isinstance(img, pint.Quantity) else img
    arr = np.asarray(raw, dtype=complex)
    if arr.ndim != 2:
        raise ValueError(f"fft2d expects a 2D matrix, got shape {arr.shape}")
    return np.fft.fft2(arr)


def ifft2d(spec: Any) -> np.ndarray:
    """Compute the inverse 2D Fast Fourier Transform (returns real matrix if imaginary part is negligible)."""
    raw = spec.magnitude if isinstance(spec, pint.Quantity) else spec
    arr = np.asarray(raw, dtype=complex)
    if arr.ndim != 2:
        raise ValueError(f"ifft2d expects a 2D matrix, got shape {arr.shape}")
    res = np.fft.ifft2(arr)
    if float(np.max(np.abs(res.imag))) < 1e-10 * max(1.0, float(np.max(np.abs(res.real)))):
        return np.real(res).astype(float)
    return res


def dct2d(img: Any) -> np.ndarray:
    """Compute the orthonormal 2D Discrete Cosine Transform (Type-II DCT)."""
    a = _as_2d_float(img, "dct2d")
    return np.asarray(sp_fft.dctn(a, type=2, norm="ortho"), dtype=float)


def idct2d(spec: Any) -> np.ndarray:
    """Compute the inverse orthonormal 2D Discrete Cosine Transform (Type-II IDCT)."""
    a = _as_2d_float(spec, "idct2d")
    return np.asarray(sp_fft.idctn(a, type=2, norm="ortho"), dtype=float)


def threshold_otsu(img: Any) -> np.ndarray:
    """Binarize a 2D grayscale image using Otsu's optimal inter-class variance threshold (`0.0`/`1.0`)."""
    a = _as_2d_float(img, "threshold_otsu")
    lo, hi = float(np.min(a)), float(np.max(a))
    if hi - lo <= 1e-12:
        return np.zeros_like(a, dtype=float)
    hist, bin_edges = np.histogram(a.ravel(), bins=256, range=(lo, hi))
    hist = hist.astype(float)
    centers = 0.5 * (bin_edges[:-1] + bin_edges[1:])
    weight1 = np.cumsum(hist)
    weight2 = np.cumsum(hist[::-1])[::-1]
    mean1 = np.cumsum(hist * centers) / np.maximum(weight1, 1e-12)
    mean2 = (np.cumsum((hist * centers)[::-1]) / np.maximum(weight2[::-1], 1e-12))[::-1]
    var_between = weight1[:-1] * weight2[1:] * (mean1[:-1] - mean2[1:]) ** 2
    thr = float(centers[int(np.argmax(var_between))])
    return (a > thr).astype(float)


def make_image_processing_builtins() -> dict[str, Any]:
    """Return Image Processing builtins for the OpenMath evaluation environment."""
    return {
        "READRGB": READRGB,
        "WRITERGB": WRITERGB,
        "READBMP": READBMP,
        "WRITEBMP": WRITEBMP,
        "rgb_to_gray": rgb_to_gray,
        "convol2d": convol2d,
        "median2d": median2d,
        "median_filter2d": median2d,
        "gaussian_blur": gaussian_blur,
        "sobel": sobel,
        "canny": canny,
        "fft2d": fft2d,
        "ifft2d": ifft2d,
        "dct2d": dct2d,
        "idct2d": idct2d,
        "threshold_otsu": threshold_otsu,
    }
