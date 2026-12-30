"""Open, sandboxed UserEFI (External Function Interface) for C / Rust / WebAssembly plugins.

Pure Apache-2.0 WebAssembly 1.0 binary interpreter and registry allowing engineers to extend
OpenMath with compiled C (`clang --target=wasm32`) or Rust (`rustc --target=wasm32-unknown-unknown`)
numerical functions without loading untrusted native `.dll`/`.so` binaries into the host process:
- Strict execution sandbox: instruction fuel limit, call depth limit, bounded linear memory (<= 1 MiB)
- Zero filesystem, network, or host syscalls inside WASM execution
- Automatic Pint unit conversion on inputs and outputs via `UserEfiSpec`
- Declarative C header (`efi_c_header`) and Rust/WASM (`efi_rust_template`) SDK scaffolding
"""

from __future__ import annotations

import base64
import hashlib
import math
import re
import struct
import threading
from dataclasses import dataclass, field
from typing import Any

import pint

from openmath.units import get_ureg

_VALID_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")
_WASM_MAGIC = b"\x00asm"
_WASM_VERSION = 1
_MAX_WASM_BYTES = 2 * 1024 * 1024  # 2 MiB binary cap
_MAX_SECTION_ITEMS = 4096
_MAX_LOCALS_PER_FUNC = 4096
_MAX_MEMORY_PAGES = 16  # 16 * 64 KiB = 1 MiB hard cap
_MAX_CALL_DEPTH = 64
_DEFAULT_MAX_FUEL = 100_000
_HARD_MAX_FUEL = 1_000_000

_VALTYPE_MAP = {
    0x7F: "i32",
    0x7E: "i64",
    0x7D: "f32",
    0x7C: "f64",
}
_VALTYPE_REV = {v: k for k, v in _VALTYPE_MAP.items()}


class WasmSandboxError(RuntimeError):
    """Raised when a UserEFI WebAssembly module violates sandbox or decode constraints."""


def _decode_valtype(byte_val: int) -> str:
    vt = _VALTYPE_MAP.get(byte_val)
    if vt is None:
        raise WasmSandboxError(f"Unsupported WASM value type byte: 0x{byte_val:02x}")
    return vt


class _WasmReader:
    def __init__(self, data: bytes) -> None:
        self.data = data
        self.pos = 0

    def remaining(self) -> int:
        return len(self.data) - self.pos

    def read_bytes(self, n: int) -> bytes:
        if n < 0 or self.pos + n > len(self.data):
            raise WasmSandboxError("Unexpected EOF while decoding WASM binary")
        out = self.data[self.pos : self.pos + n]
        self.pos += n
        return out

    def read_u8(self) -> int:
        return self.read_bytes(1)[0]

    def read_u32(self) -> int:
        result = 0
        shift = 0
        for _ in range(5):
            b = self.read_u8()
            result |= (b & 0x7F) << shift
            if (b & 0x80) == 0:
                return result
            shift += 7
        raise WasmSandboxError("Malformed u32 LEB128 in WASM")

    def read_s32(self) -> int:
        result = 0
        shift = 0
        b = 0
        for _ in range(5):
            b = self.read_u8()
            result |= (b & 0x7F) << shift
            shift += 7
            if (b & 0x80) == 0:
                break
        if shift < 32 and (b & 0x40):
            result |= -(1 << shift)
        return result

    def read_s64(self) -> int:
        result = 0
        shift = 0
        b = 0
        for _ in range(10):
            b = self.read_u8()
            result |= (b & 0x7F) << shift
            shift += 7
            if (b & 0x80) == 0:
                break
        if shift < 64 and (b & 0x40):
            result |= -(1 << shift)
        return result

    def read_f32(self) -> float:
        return float(struct.unpack("<f", self.read_bytes(4))[0])

    def read_f64(self) -> float:
        return float(struct.unpack("<d", self.read_bytes(8))[0])

    def read_name(self) -> str:
        n = self.read_u32()
        return self.read_bytes(n).decode("utf-8")


@dataclass
class _FuncType:
    params: list[str]
    results: list[str]


@dataclass
class _WasmFuncBody:
    locals_types: list[str]
    code: bytes


class _ReturnSignal(Exception):
    pass


class _BranchSignal(Exception):
    def __init__(self, depth: int) -> None:
        self.depth = depth


def _i32(v: int) -> int:
    v &= 0xFFFFFFFF
    return v - 0x100000000 if v >= 0x80000000 else v


def _u32(v: int) -> int:
    return v & 0xFFFFFFFF


def _i64(v: int) -> int:
    v &= 0xFFFFFFFFFFFFFFFF
    return v - 0x10000000000000000 if v >= 0x8000000000000000 else v


def _u64(v: int) -> int:
    return v & 0xFFFFFFFFFFFFFFFF


def _f32(v: float) -> float:
    return float(struct.unpack("<f", struct.pack("<f", float(v)))[0])


def _trunc_to_int(v: float) -> int:
    if math.isnan(v) or math.isinf(v):
        raise WasmSandboxError("Invalid float-to-int conversion (NaN/Inf)")
    return int(math.trunc(v))


class WasmModule:
    """Minimal, deterministic WebAssembly 1.0 module loader & sandboxed interpreter."""

    def __init__(self, wasm_bytes: bytes) -> None:
        if len(wasm_bytes) > _MAX_WASM_BYTES:
            raise WasmSandboxError(f"WASM binary size {len(wasm_bytes)} exceeds {_MAX_WASM_BYTES} bytes cap")
        if len(wasm_bytes) < 8 or wasm_bytes[:4] != _WASM_MAGIC:
            raise WasmSandboxError("Invalid WebAssembly magic header (expected \\x00asm)")
        ver = struct.unpack_from("<I", wasm_bytes, 4)[0]
        if ver != _WASM_VERSION:
            raise WasmSandboxError(f"Unsupported WebAssembly version: {ver}")

        self.types: list[_FuncType] = []
        self.func_type_indices: list[int] = []
        self.exports: dict[str, tuple[int, int]] = {}
        self.bodies: list[_WasmFuncBody] = []
        self.memory_init_pages: int = 0
        self.globals_init: list[tuple[str, bool, Any]] = []
        self.data_segments: list[tuple[int, bytes]] = []

        r = _WasmReader(wasm_bytes[8:])
        while r.remaining() > 0:
            sec_id = r.read_u8()
            sec_len = r.read_u32()
            sec_data = r.read_bytes(sec_len)
            sr = _WasmReader(sec_data)
            if sec_id == 1:  # Type
                cnt = sr.read_u32()
                if cnt > _MAX_SECTION_ITEMS:
                    raise WasmSandboxError("WASM Type section count exceeds sandbox cap")
                for _ in range(cnt):
                    form = sr.read_u8()
                    if form != 0x60:
                        raise WasmSandboxError(f"Unsupported WASM type form: 0x{form:02x}")
                    p_cnt = sr.read_u32()
                    if p_cnt > 256:
                        raise WasmSandboxError("WASM function parameter count exceeds 256")
                    params = [_decode_valtype(sr.read_u8()) for _ in range(p_cnt)]
                    r_cnt = sr.read_u32()
                    if r_cnt > 16:
                        raise WasmSandboxError("WASM function result count exceeds 16")
                    results = [_decode_valtype(sr.read_u8()) for _ in range(r_cnt)]
                    self.types.append(_FuncType(params=params, results=results))
            elif sec_id == 2:  # Import
                cnt = sr.read_u32()
                if cnt > 0:
                    raise WasmSandboxError("Sandbox forbids host imports in UserEFI WASM modules")
            elif sec_id == 3:  # Function
                cnt = sr.read_u32()
                if cnt > _MAX_SECTION_ITEMS:
                    raise WasmSandboxError("WASM Function section count exceeds sandbox cap")
                for _ in range(cnt):
                    self.func_type_indices.append(sr.read_u32())
            elif sec_id == 5:  # Memory
                cnt = sr.read_u32()
                if cnt > 1:
                    raise WasmSandboxError("Only a single linear memory is supported")
                if cnt == 1:
                    flags = sr.read_u8()
                    init_p = sr.read_u32()
                    if flags & 1:
                        _max_p = sr.read_u32()
                    if init_p > _MAX_MEMORY_PAGES:
                        raise WasmSandboxError(f"WASM memory request {init_p} pages exceeds sandbox cap {_MAX_MEMORY_PAGES}")
                    self.memory_init_pages = init_p
            elif sec_id == 6:  # Global
                cnt = sr.read_u32()
                if cnt > _MAX_SECTION_ITEMS:
                    raise WasmSandboxError("WASM Global section count exceeds sandbox cap")
                for _ in range(cnt):
                    vtype = _decode_valtype(sr.read_u8())
                    mut = bool(sr.read_u8())
                    op = sr.read_u8()
                    if op == 0x41:
                        val: Any = _i32(sr.read_s32())
                    elif op == 0x42:
                        val = _i64(sr.read_s64())
                    elif op == 0x43:
                        val = sr.read_f32()
                    elif op == 0x44:
                        val = sr.read_f64()
                    else:
                        raise WasmSandboxError(f"Unsupported global init opcode: 0x{op:02x}")
                    end_op = sr.read_u8()
                    if end_op != 0x0B:
                        raise WasmSandboxError("Expected end (0x0B) after global init")
                    self.globals_init.append((vtype, mut, val))
            elif sec_id == 7:  # Export
                cnt = sr.read_u32()
                if cnt > _MAX_SECTION_ITEMS:
                    raise WasmSandboxError("WASM Export section count exceeds sandbox cap")
                for _ in range(cnt):
                    name = sr.read_name()
                    kind = sr.read_u8()
                    idx = sr.read_u32()
                    self.exports[name] = (kind, idx)
            elif sec_id == 10:  # Code
                cnt = sr.read_u32()
                if cnt > _MAX_SECTION_ITEMS:
                    raise WasmSandboxError("WASM Code section count exceeds sandbox cap")
                for _ in range(cnt):
                    body_len = sr.read_u32()
                    body_bytes = sr.read_bytes(body_len)
                    br = _WasmReader(body_bytes)
                    decl_cnt = br.read_u32()
                    if decl_cnt > _MAX_LOCALS_PER_FUNC:
                        raise WasmSandboxError("WASM local declaration groups exceed sandbox cap")
                    local_types: list[str] = []
                    for _ in range(decl_cnt):
                        l_cnt = br.read_u32()
                        l_type = _decode_valtype(br.read_u8())
                        if len(local_types) + l_cnt > _MAX_LOCALS_PER_FUNC:
                            raise WasmSandboxError(
                                f"WASM function local variable count exceeds sandbox cap ({_MAX_LOCALS_PER_FUNC})"
                            )
                        local_types.extend([l_type] * l_cnt)
                    code = br.read_bytes(br.remaining())
                    self.bodies.append(_WasmFuncBody(locals_types=local_types, code=code))
            elif sec_id == 11:  # Data
                cnt = sr.read_u32()
                if cnt > _MAX_SECTION_ITEMS:
                    raise WasmSandboxError("WASM Data section count exceeds sandbox cap")
                for _ in range(cnt):
                    mode = sr.read_u32()
                    if mode != 0:
                        raise WasmSandboxError("Only active data segments (mode 0) are supported")
                    op = sr.read_u8()
                    if op != 0x41:
                        raise WasmSandboxError("Expected i32.const offset in data segment")
                    offset = sr.read_s32()
                    if sr.read_u8() != 0x0B:
                        raise WasmSandboxError("Expected end in data segment offset")
                    seg_len = sr.read_u32()
                    seg_bytes = sr.read_bytes(seg_len)
                    self.data_segments.append((offset, seg_bytes))
            # Custom (0) or optional sections are safely ignored

        if len(self.func_type_indices) != len(self.bodies):
            raise WasmSandboxError("WASM function count mismatch between Function and Code sections")
        for tidx in self.func_type_indices:
            if not (0 <= tidx < len(self.types)):
                raise WasmSandboxError(f"WASM function references invalid type index {tidx}")

    def exported_functions(self) -> dict[str, _FuncType]:
        out: dict[str, _FuncType] = {}
        for name, (kind, idx) in self.exports.items():
            if kind == 0 and 0 <= idx < len(self.func_type_indices):
                out[name] = self.types[self.func_type_indices[idx]]
        return out

    def invoke(self, export_name: str, args: list[Any], *, max_fuel: int = _DEFAULT_MAX_FUEL) -> Any:
        if export_name not in self.exports:
            raise KeyError(f"Exported WASM function '{export_name}' not found")
        kind, func_idx = self.exports[export_name]
        if kind != 0:
            raise WasmSandboxError(f"Export '{export_name}' is not a function")
        fuel_budget = min(max(1, int(max_fuel)), _HARD_MAX_FUEL)

        mem = bytearray(self.memory_init_pages * 65536)
        for off, seg in self.data_segments:
            if off < 0 or off + len(seg) > len(mem):
                raise WasmSandboxError("Data segment out of bounds")
            mem[off : off + len(seg)] = seg
        globals_state = [g[2] for g in self.globals_init]
        state = {"fuel": fuel_budget, "depth": 0, "mem": mem, "globals": globals_state}
        results = self._call_func(func_idx, args, state)
        if not results:
            return 0.0
        return results[0] if len(results) == 1 else results

    def _call_func(self, func_idx: int, raw_args: list[Any], state: dict[str, Any]) -> list[Any]:
        state["depth"] += 1
        if state["depth"] > _MAX_CALL_DEPTH:
            raise WasmSandboxError(f"WASM call stack depth exceeded limit ({_MAX_CALL_DEPTH})")
        try:
            ftype = self.types[self.func_type_indices[func_idx]]
            if len(raw_args) != len(ftype.params):
                raise TypeError(f"WASM function expects {len(ftype.params)} args, got {len(raw_args)}")
            body = self.bodies[func_idx]
            locals_vals: list[Any] = []
            for p_type, val in zip(ftype.params, raw_args):
                locals_vals.append(self._coerce(val, p_type))
            for l_type in body.locals_types:
                locals_vals.append(0 if l_type in ("i32", "i64") else 0.0)

            stack: list[Any] = []
            reader = _WasmReader(body.code)
            try:
                self._exec_seq(reader, stack, locals_vals, state)
            except _ReturnSignal:
                pass
            except _BranchSignal:
                pass
            res_n = len(ftype.results)
            if res_n == 0:
                return []
            if len(stack) < res_n:
                raise WasmSandboxError("WASM function returned insufficient stack values")
            return [self._coerce(v, t) for v, t in zip(stack[-res_n:], ftype.results)]
        finally:
            state["depth"] -= 1

    @staticmethod
    def _coerce(val: Any, vtype: str) -> Any:
        if vtype == "i32":
            return _i32(int(val))
        if vtype == "i64":
            return _i64(int(val))
        if vtype == "f32":
            return _f32(float(val))
        return float(val)

    def _skip_block(self, r: _WasmReader, stop_on_else: bool = False) -> int:
        depth = 0
        while r.remaining() > 0:
            op = r.read_u8()
            if op in (0x02, 0x03, 0x04):
                _bt = r.read_u8()
                depth += 1
            elif op == 0x05 and depth == 0 and stop_on_else:
                return 0x05
            elif op == 0x0B:
                if depth == 0:
                    return 0x0B
                depth -= 1
            else:
                self._skip_immediates(r, op)
        raise WasmSandboxError("Unterminated WASM control block")

    @staticmethod
    def _skip_immediates(r: _WasmReader, op: int) -> None:
        if op in (0x0C, 0x0D, 0x10, 0x20, 0x21, 0x22, 0x23, 0x24):
            r.read_u32()
        elif op == 0x41:
            r.read_s32()
        elif op == 0x42:
            r.read_s64()
        elif op == 0x43:
            r.read_bytes(4)
        elif op == 0x44:
            r.read_bytes(8)
        elif 0x28 <= op <= 0x3E:
            r.read_u32()
            r.read_u32()
        elif op in (0x3F, 0x40):
            r.read_u8()

    def _exec_seq(
        self,
        r: _WasmReader,
        stack: list[Any],
        locals_vals: list[Any],
        state: dict[str, Any],
        stop_on_else: bool = False,
    ) -> int:
        mem: bytearray = state["mem"]
        while r.remaining() > 0:
            state["fuel"] -= 1
            if state["fuel"] < 0:
                raise WasmSandboxError("WASM execution halted: instruction fuel limit exceeded")
            op = r.read_u8()

            if op == 0x00:  # unreachable
                raise WasmSandboxError("WASM trap: unreachable instruction executed")
            if op == 0x01:  # nop
                continue
            if op == 0x02:  # block
                _bt = r.read_u8()
                try:
                    self._exec_seq(r, stack, locals_vals, state)
                except _BranchSignal as br:
                    if br.depth == 0:
                        self._skip_block(r)
                    else:
                        raise _BranchSignal(br.depth - 1) from None
                continue
            if op == 0x03:  # loop
                _bt = r.read_u8()
                loop_start = r.pos
                while True:
                    r.pos = loop_start
                    try:
                        self._exec_seq(r, stack, locals_vals, state)
                        break
                    except _BranchSignal as br:
                        if br.depth == 0:
                            continue
                        raise _BranchSignal(br.depth - 1) from None
                continue
            if op == 0x04:  # if
                _bt = r.read_u8()
                cond = int(stack.pop())
                try:
                    if cond != 0:
                        ended = self._exec_seq(r, stack, locals_vals, state, stop_on_else=True)
                        if ended == 0x05:
                            self._skip_block(r)
                    else:
                        skipped = self._skip_block(r, stop_on_else=True)
                        if skipped == 0x05:
                            self._exec_seq(r, stack, locals_vals, state)
                except _BranchSignal as br:
                    if br.depth == 0:
                        self._skip_block(r)
                    else:
                        raise _BranchSignal(br.depth - 1) from None
                continue
            if op == 0x05:  # else
                if stop_on_else:
                    return 0x05
                return 0x05
            if op == 0x0B:  # end
                return 0x0B
            if op == 0x0C:  # br
                depth = r.read_u32()
                raise _BranchSignal(depth)
            if op == 0x0D:  # br_if
                depth = r.read_u32()
                if int(stack.pop()) != 0:
                    raise _BranchSignal(depth)
                continue
            if op == 0x0F:  # return
                raise _ReturnSignal()
            if op == 0x10:  # call
                fidx = r.read_u32()
                ft = self.types[self.func_type_indices[fidx]]
                n_p = len(ft.params)
                call_args = stack[-n_p:] if n_p else []
                if n_p:
                    del stack[-n_p:]
                res = self._call_func(fidx, call_args, state)
                stack.extend(res)
                continue
            if op == 0x1A:  # drop
                stack.pop()
                continue
            if op == 0x1B:  # select
                c = int(stack.pop())
                v2 = stack.pop()
                v1 = stack.pop()
                stack.append(v1 if c != 0 else v2)
                continue
            if op == 0x20:  # local.get
                stack.append(locals_vals[r.read_u32()])
                continue
            if op == 0x21:  # local.set
                locals_vals[r.read_u32()] = stack.pop()
                continue
            if op == 0x22:  # local.tee
                idx = r.read_u32()
                locals_vals[idx] = stack[-1]
                continue
            if op == 0x23:  # global.get
                stack.append(state["globals"][r.read_u32()])
                continue
            if op == 0x24:  # global.set
                idx = r.read_u32()
                state["globals"][idx] = stack.pop()
                continue

            # Memory load/store (i32/i64/f32/f64)
            if op in (0x28, 0x29, 0x2A, 0x2B):
                _align = r.read_u32()
                offset = r.read_u32()
                addr = _u32(int(stack.pop())) + offset
                fmt, size = {0x28: ("<i", 4), 0x29: ("<q", 8), 0x2A: ("<f", 4), 0x2B: ("<d", 8)}[op]
                if addr + size > len(mem):
                    raise WasmSandboxError("WASM memory load out of bounds")
                stack.append(struct.unpack_from(fmt, mem, addr)[0])
                continue
            if op in (0x36, 0x37, 0x38, 0x39):
                _align = r.read_u32()
                offset = r.read_u32()
                val = stack.pop()
                addr = _u32(int(stack.pop())) + offset
                fmt, size = {0x36: ("<i", 4), 0x37: ("<q", 8), 0x38: ("<f", 4), 0x39: ("<d", 8)}[op]
                if addr + size > len(mem):
                    raise WasmSandboxError("WASM memory store out of bounds")
                struct.pack_into(fmt, mem, addr, val)
                continue

            # Constants
            if op == 0x41:
                stack.append(_i32(r.read_s32()))
                continue
            if op == 0x42:
                stack.append(_i64(r.read_s64()))
                continue
            if op == 0x43:
                stack.append(r.read_f32())
                continue
            if op == 0x44:
                stack.append(r.read_f64())
                continue

            # i32 comparisons
            if op == 0x45:
                stack.append(1 if _i32(int(stack.pop())) == 0 else 0)
                continue
            if 0x46 <= op <= 0x4F:
                b, a = int(stack.pop()), int(stack.pop())
                sa, sb = _i32(a), _i32(b)
                ua, ub = _u32(a), _u32(b)
                cmp_res = {
                    0x46: sa == sb,
                    0x47: sa != sb,
                    0x48: sa < sb,
                    0x49: ua < ub,
                    0x4A: sa > sb,
                    0x4B: ua > ub,
                    0x4C: sa <= sb,
                    0x4D: ua <= ub,
                    0x4E: sa >= sb,
                    0x4F: ua >= ub,
                }[op]
                stack.append(1 if cmp_res else 0)
                continue

            # f32 / f64 comparisons
            if 0x5B <= op <= 0x66:
                b, a = float(stack.pop()), float(stack.pop())
                sub = (op - 0x5B) % 6
                cmp_res = (a == b, a != b, a < b, a > b, a <= b, a >= b)[sub]
                stack.append(1 if cmp_res else 0)
                continue

            # i32 arithmetic
            if 0x6A <= op <= 0x78:
                b, a = _i32(int(stack.pop())), _i32(int(stack.pop()))
                if op == 0x6A:
                    stack.append(_i32(a + b))
                elif op == 0x6B:
                    stack.append(_i32(a - b))
                elif op == 0x6C:
                    stack.append(_i32(a * b))
                elif op == 0x6D:
                    if b == 0:
                        raise WasmSandboxError("Integer division by zero")
                    stack.append(_i32(int(a / b)))
                elif op == 0x6E:
                    if b == 0:
                        raise WasmSandboxError("Unsigned integer division by zero")
                    stack.append(_i32(_u32(a) // _u32(b)))
                elif op == 0x6F:
                    if b == 0:
                        raise WasmSandboxError("Integer remainder by zero")
                    stack.append(_i32(a - int(a / b) * b))
                elif op == 0x71:
                    stack.append(_i32(a & b))
                elif op == 0x72:
                    stack.append(_i32(a | b))
                elif op == 0x73:
                    stack.append(_i32(a ^ b))
                elif op == 0x74:
                    stack.append(_i32(a << (b & 31)))
                elif op == 0x75:
                    stack.append(_i32(a >> (b & 31)))
                elif op == 0x76:
                    stack.append(_i32(_u32(a) >> (b & 31)))
                else:
                    raise WasmSandboxError(f"Unsupported i32 opcode: 0x{op:02x}")
                continue

            # f32 arithmetic (0x8B..0x98)
            if 0x8B <= op <= 0x98:
                if op <= 0x91:
                    a = float(stack.pop())
                    val_f = {
                        0x8B: abs(a),
                        0x8C: -a,
                        0x8D: math.ceil(a),
                        0x8E: math.floor(a),
                        0x8F: math.trunc(a),
                        0x90: round(a),
                        0x91: math.sqrt(a) if a >= 0 else math.nan,
                    }[op]
                    stack.append(_f32(val_f))
                else:
                    b, a = float(stack.pop()), float(stack.pop())
                    val_f = {
                        0x92: a + b,
                        0x93: a - b,
                        0x94: a * b,
                        0x95: a / b if b != 0 else math.copysign(math.inf, a),
                        0x96: min(a, b),
                        0x97: max(a, b),
                        0x98: math.copysign(a, b),
                    }[op]
                    stack.append(_f32(val_f))
                continue

            # f64 arithmetic (0x99..0xA6)
            if 0x99 <= op <= 0xA6:
                if op <= 0x9F:
                    a = float(stack.pop())
                    val_f = {
                        0x99: abs(a),
                        0x9A: -a,
                        0x9B: math.ceil(a),
                        0x9C: math.floor(a),
                        0x9D: math.trunc(a),
                        0x9E: round(a),
                        0x9F: math.sqrt(a) if a >= 0 else math.nan,
                    }[op]
                    stack.append(float(val_f))
                else:
                    b, a = float(stack.pop()), float(stack.pop())
                    val_f = {
                        0xA0: a + b,
                        0xA1: a - b,
                        0xA2: a * b,
                        0xA3: a / b if b != 0 else math.copysign(math.inf, a),
                        0xA4: min(a, b),
                        0xA5: max(a, b),
                        0xA6: math.copysign(a, b),
                    }[op]
                    stack.append(float(val_f))
                continue

            # Conversions
            if op == 0xA7:  # i32.wrap_i64
                stack.append(_i32(int(stack.pop())))
                continue
            if op in (0xA8, 0xAA):  # i32.trunc_f32_s / i32.trunc_f64_s
                stack.append(_i32(_trunc_to_int(float(stack.pop()))))
                continue
            if op == 0xB2:  # f32.convert_i32_s
                stack.append(_f32(float(_i32(int(stack.pop())))))
                continue
            if op == 0xB6:  # f32.demote_f64
                stack.append(_f32(float(stack.pop())))
                continue
            if op in (0xB7, 0xB8, 0xB9, 0xBA):  # f64.convert_i*
                stack.append(float(int(stack.pop())))
                continue
            if op == 0xBB:  # f64.promote_f32
                stack.append(float(stack.pop()))
                continue

            raise WasmSandboxError(f"Unsupported WASM opcode: 0x{op:02x}")
        return 0x0B


# ---------------------------------------------------------------------------
# Minimal WASM binary encoder helper (useful for tests & SDK examples)
# ---------------------------------------------------------------------------


def _uleb128(n: int) -> bytes:
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        if n:
            out.append(b | 0x80)
        else:
            out.append(b)
            break
    return bytes(out)


def _wasm_section(sec_id: int, payload: bytes) -> bytes:
    return bytes([sec_id]) + _uleb128(len(payload)) + payload


def build_simple_wasm_module(
    export_name: str,
    param_types: list[str],
    return_type: str,
    body_ops: bytes,
    local_types: list[str] | None = None,
) -> bytes:
    """Assemble a valid single-function WebAssembly 1.0 binary module from raw bytecode ops."""
    p_bytes = bytes(_VALTYPE_REV[t] for t in param_types)
    r_bytes = bytes([_VALTYPE_REV[return_type]]) if return_type else b""
    type_sec = _wasm_section(
        1,
        _uleb128(1) + b"\x60" + _uleb128(len(p_bytes)) + p_bytes + _uleb128(len(r_bytes)) + r_bytes,
    )
    func_sec = _wasm_section(3, _uleb128(1) + _uleb128(0))
    name_b = export_name.encode("utf-8")
    export_sec = _wasm_section(7, _uleb128(1) + _uleb128(len(name_b)) + name_b + b"\x00" + _uleb128(0))

    locs = local_types or []
    loc_decl = _uleb128(len(locs)) + b"".join(_uleb128(1) + bytes([_VALTYPE_REV[t]]) for t in locs)
    func_body = loc_decl + body_ops + b"\x0b"
    code_sec = _wasm_section(10, _uleb128(1) + _uleb128(len(func_body)) + func_body)
    return _WASM_MAGIC + struct.pack("<I", _WASM_VERSION) + type_sec + func_sec + export_sec + code_sec


# ---------------------------------------------------------------------------
# UserEFI Registry & C / Rust SDK Scaffolding
# ---------------------------------------------------------------------------


@dataclass
class UserEfiSpec:
    """Metadata and execution contract for a registered UserEFI external function."""

    name: str
    runtime: str = "wasm"  # wasm | rust_wasm | c_wasm
    export_name: str = ""
    param_types: list[str] = field(default_factory=list)
    return_type: str = "f64"
    param_units: list[str] = field(default_factory=list)
    return_unit: str = ""
    description: str = ""
    sha256: str = ""
    max_fuel: int = _DEFAULT_MAX_FUEL

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "runtime": self.runtime,
            "export_name": self.export_name,
            "param_types": list(self.param_types),
            "return_type": self.return_type,
            "param_units": list(self.param_units),
            "return_unit": self.return_unit,
            "description": self.description,
            "sha256": self.sha256,
            "max_fuel": self.max_fuel,
        }


class UserEfiRegistry:
    """Thread-safe registry of sandboxed UserEFI WASM functions."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._entries: dict[str, tuple[UserEfiSpec, WasmModule]] = {}

    def register_wasm(
        self,
        name: str,
        wasm_bytes: bytes,
        *,
        export_name: str = "",
        runtime: str = "wasm",
        param_units: list[str] | None = None,
        return_unit: str = "",
        description: str = "",
        max_fuel: int = _DEFAULT_MAX_FUEL,
    ) -> UserEfiSpec:
        """Validate and register a compiled WebAssembly UserEFI function."""
        clean_name = str(name).strip()
        if not _VALID_IDENT_RE.match(clean_name):
            raise ValueError(f"Invalid UserEFI function identifier: {name!r}")
        if runtime == "native_dll":
            raise PermissionError(
                "Direct native .dll/.so loading is disabled in the OpenMath UserEFI sandbox; "
                "compile C/C++/Rust functions to WebAssembly (--target=wasm32) instead."
            )
        if runtime not in ("wasm", "rust_wasm", "c_wasm"):
            raise ValueError(f"Unsupported UserEFI runtime {runtime!r} (expected wasm, rust_wasm, or c_wasm)")

        mod = WasmModule(wasm_bytes)
        exports = mod.exported_functions()
        if not exports:
            raise WasmSandboxError("WASM module has no exported functions")
        target_export = export_name.strip() or (clean_name if clean_name in exports else next(iter(exports)))
        if target_export not in exports:
            raise WasmSandboxError(f"WASM export '{target_export}' not found (available: {sorted(exports)})")

        ftype = exports[target_export]
        ret_type = ftype.results[0] if ftype.results else "f64"
        p_units = list(param_units or [])
        if p_units and len(p_units) != len(ftype.params):
            raise ValueError(f"param_units length ({len(p_units)}) must match parameter count ({len(ftype.params)})")

        spec = UserEfiSpec(
            name=clean_name,
            runtime=runtime,
            export_name=target_export,
            param_types=list(ftype.params),
            return_type=ret_type,
            param_units=p_units,
            return_unit=str(return_unit or "").strip(),
            description=str(description or f"UserEFI WASM function ({target_export})"),
            sha256=hashlib.sha256(wasm_bytes).hexdigest(),
            max_fuel=min(max(1, int(max_fuel)), _HARD_MAX_FUEL),
        )
        with self._lock:
            self._entries[clean_name] = (spec, mod)
        return spec

    def register_wasm_base64(self, name: str, wasm_base64: str, **kwargs: Any) -> UserEfiSpec:
        raw = base64.b64decode(wasm_base64.encode("ascii"), validate=True)
        return self.register_wasm(name, raw, **kwargs)

    def unregister(self, name: str) -> bool:
        with self._lock:
            return self._entries.pop(str(name).strip(), None) is not None

    def list_functions(self) -> list[dict[str, Any]]:
        with self._lock:
            return [spec.to_dict() for spec, _ in self._entries.values()]

    def get_info(self, name: str) -> dict[str, Any]:
        with self._lock:
            pair = self._entries.get(str(name).strip())
            if pair is None:
                raise KeyError(f"UserEFI function '{name}' is not registered")
            return pair[0].to_dict()

    def call(self, name: str, *args: Any) -> Any:
        with self._lock:
            pair = self._entries.get(str(name).strip())
            if pair is None:
                raise KeyError(f"UserEFI function '{name}' is not registered")
            spec, mod = pair

        converted: list[Any] = []
        for idx, arg in enumerate(args):
            expected_unit = spec.param_units[idx] if idx < len(spec.param_units) else ""
            if isinstance(arg, pint.Quantity):
                val = arg.to(expected_unit).magnitude if expected_unit else arg.magnitude
            else:
                val = arg
            converted.append(val)

        raw_out = mod.invoke(spec.export_name, converted, max_fuel=spec.max_fuel)
        if spec.return_unit:
            return get_ureg().Quantity(raw_out, spec.return_unit)
        return raw_out

    def as_builtins(self) -> dict[str, Any]:
        """Return callable wrappers for all currently registered UserEFI functions."""
        with self._lock:
            items = list(self._entries.items())
        out: dict[str, Any] = {}
        for fn_name, (spec, _) in items:
            def _make_wrapper(_name: str, _doc: str):
                def _wrapped(*args: Any) -> Any:
                    return self.call(_name, *args)

                _wrapped.__name__ = _name
                _wrapped.__doc__ = _doc
                return _wrapped

            out[fn_name] = _make_wrapper(fn_name, spec.description)
        return out


DEFAULT_EFI_REGISTRY = UserEfiRegistry()


def efi_list() -> list[str]:
    """Return sorted names of all currently registered UserEFI functions."""
    return sorted(item["name"] for item in DEFAULT_EFI_REGISTRY.list_functions())


def efi_info(name: str) -> dict[str, Any]:
    """Return metadata, signature, units, and SHA-256 hash of a registered UserEFI function."""
    return DEFAULT_EFI_REGISTRY.get_info(name)


def efi_call(name: str, *args: Any) -> Any:
    """Invoke a registered sandboxed UserEFI WebAssembly function by name."""
    return DEFAULT_EFI_REGISTRY.call(name, *args)


def efi_c_header(func_name: str = "my_efi_fn") -> str:
    """Generate a ready-to-compile C99 WebAssembly (`clang --target=wasm32`) UserEFI template."""
    fn = str(func_name).strip() or "my_efi_fn"
    return (
        "/* OpenMath UserEFI C99 -> WebAssembly template (Apache-2.0) */\n"
        "/* Build: clang --target=wasm32 -O2 -nostdlib -Wl,--no-entry -Wl,--export-all -o plugin.wasm plugin.c */\n"
        "#pragma once\n"
        f'__attribute__((export_name("{fn}")))\n'
        f"double {fn}(double x, double y) {{\n"
        "    return x * x + y * y;\n"
        "}\n"
    )


def efi_rust_template(func_name: str = "my_efi_fn") -> str:
    """Generate a ready-to-compile Rust (`wasm32-unknown-unknown`) UserEFI template."""
    fn = str(func_name).strip() or "my_efi_fn"
    return (
        "// OpenMath UserEFI Rust -> WebAssembly template (Apache-2.0)\n"
        "// Build: rustc --target wasm32-unknown-unknown --crate-type cdylib -O plugin.rs -o plugin.wasm\n"
        "#[no_mangle]\n"
        f"pub extern \"C\" fn {fn}(x: f64, y: f64) -> f64 {{\n"
        "    (x * x + y * y).sqrt()\n"
        "}\n"
    )


def make_user_efi_builtins() -> dict[str, Any]:
    """Return UserEFI inspection/invocation builtins plus all registered WASM user functions."""
    builtins_map: dict[str, Any] = {
        "efi_list": efi_list,
        "efi_info": efi_info,
        "efi_call": efi_call,
        "efi_c_header": efi_c_header,
        "efi_rust_template": efi_rust_template,
    }
    builtins_map.update(DEFAULT_EFI_REGISTRY.as_builtins())
    return builtins_map
