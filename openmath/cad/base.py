"""Base models, Pint unit conversion helpers, and abstract CadBridge interface."""

from __future__ import annotations

import math
import pathlib
import re
from abc import ABC, abstractmethod
from collections.abc import Mapping, Sequence
from typing import Any, Literal

import pint
from pydantic import BaseModel, Field

from openmath.units import (
    format_unit_short,
    get_ureg,
    make_quantity,
    normalize_unit_expr,
    parse_unit,
)


class CadBridgeError(RuntimeError):
    """Base error raised by OpenMath CAD bridges."""


class CadUnavailableError(CadBridgeError):
    """Raised when the requested CAD backend or COM/Python API is not available."""


class CadDocumentError(CadBridgeError):
    """Raised when a CAD document cannot be read, parsed, or saved."""


class CadUnitConversionError(CadBridgeError):
    """Raised when a physical unit cannot be converted for a CAD parameter."""


_ANGLE_UNIT_TOKENS: frozenset[str] = frozenset(
    {
        "rad",
        "radian",
        "radians",
        "deg",
        "degree",
        "degrees",
        "turn",
        "turns",
        "arcmin",
        "arcminute",
        "arcsec",
        "arcsecond",
        "grad",
        "gon",
    }
)

_COMMENT_UNIT_RE = re.compile(r"[\[\(]\s*([^\]\)\r\n]{1,24})\s*[\]\)]")


def is_angle_unit(unit_str: str) -> bool:
    """Return True if unit_str represents a plane angle unit (rad, deg, turn, etc.)."""
    raw = (unit_str or "").strip()
    if not raw:
        return False
    norm = normalize_unit_expr(raw)
    if norm in _ANGLE_UNIT_TOKENS:
        return True
    try:
        u = parse_unit(raw)
    except Exception:
        return False
    ureg = get_ureg()
    if u == ureg.dimensionless:
        return False
    # In Pint, angle units share dimensionless dimensionality, so verify exact base unit names.
    units_dict = getattr(u, "_units", None)
    if units_dict and len(units_dict) == 1:
        (unit_name, power), = units_dict.items()
        if power == 1 and unit_name in _ANGLE_UNIT_TOKENS:
            return True
    return False


def is_length_unit(unit_str: str) -> bool:
    """Return True if unit_str has [length] dimensionality."""
    raw = (unit_str or "").strip()
    if not raw:
        return False
    try:
        u = parse_unit(raw)
    except Exception:
        return False
    ureg = get_ureg()
    return u.dimensionality == ureg.meter.dimensionality


def extract_unit_from_comment(comment: str) -> str:
    """Extract a valid Pint unit from bracketed note hints like 'Диаметр вала [мм]' or '(deg)'."""
    if not comment:
        return ""
    for match in _COMMENT_UNIT_RE.finditer(comment):
        candidate = match.group(1).strip()
        if not candidate or candidate.isdigit():
            continue
        try:
            u = parse_unit(candidate)
        except Exception:
            continue
        if u != get_ureg().dimensionless:
            return format_unit_short(u)
    return ""


def _format_float_compact(val: float) -> str:
    """Format a float cleanly without noisy binary artifacts."""
    if not math.isfinite(val):
        raise CadUnitConversionError(f"Non-finite numeric value: {val!r}")
    if val == 0.0:
        return "0"
    return f"{float(val):.12g}"


class CadParameter(BaseModel):
    """Single parametric CAD variable exchanged between OpenMath and a CAD system."""

    name: str
    value: float
    unit: str = ""
    comment: str = ""
    expression: str = ""
    external: bool = True
    read_only: bool = False

    def as_quantity(self) -> pint.Quantity:
        """Convert parameter value + unit into a Pint Quantity."""
        try:
            return make_quantity(float(self.value), self.unit)
        except Exception as exc:
            raise CadUnitConversionError(
                f"Invalid unit '{self.unit}' on parameter '{self.name}': {exc}"
            ) from exc

    def to_unit(self, target_unit: str, *, assume_source_unit: str = "") -> "CadParameter":
        """Return a new CadParameter converted to target_unit using Pint."""
        src = (self.unit or assume_source_unit or "").strip()
        dst = (target_unit or "").strip()

        if not dst:
            return self.model_copy()

        try:
            dst_parsed = parse_unit(dst)
        except Exception as exc:
            raise CadUnitConversionError(
                f"Unknown target unit '{dst}' for parameter '{self.name}': {exc}"
            ) from exc

        ureg = get_ureg()
        if not src:
            if dst_parsed == ureg.dimensionless:
                return self.model_copy(update={"unit": ""})
            raise CadUnitConversionError(
                f"Cannot convert dimensionless parameter '{self.name}' to '{dst}' without source unit"
            )

        try:
            q_src = make_quantity(float(self.value), src)
            q_dst = q_src.to(dst_parsed)
        except pint.DimensionalityError as exc:
            raise CadUnitConversionError(
                f"Incompatible units for parameter '{self.name}': '{src}' -> '{dst}'"
            ) from exc
        except Exception as exc:
            raise CadUnitConversionError(
                f"Failed to convert parameter '{self.name}' from '{src}' to '{dst}': {exc}"
            ) from exc

        return self.model_copy(
            update={
                "value": float(q_dst.magnitude),
                "unit": format_unit_short(dst_parsed),
            }
        )

    def to_openmath_rhs(self) -> str:
        """Render parameter as an OpenMath assignment right-hand side (e.g. '45 mm')."""
        num = _format_float_compact(float(self.value))
        u = format_unit_short(self.unit) if self.unit else ""
        return f"{num} {u}".strip()


def convert_parameter_for_cad(
    param: CadParameter,
    target_unit: str = "",
    *,
    default_length_unit: str = "mm",
    default_angle_unit: str = "deg",
) -> CadParameter:
    """Convert a parameter into the unit expected by the target CAD document.

    Resolution order:
    1. Explicit `target_unit` (e.g. from `unit_map` or existing CAD property/cell).
       - If `param.unit` is specified, convert strictly via Pint.
       - If `param.unit` is empty, keep the numeric magnitude and tag with `target_unit`.
    2. Automatic CAD engineering defaults when `target_unit` is empty:
       - `[length]` quantities convert to `default_length_unit` (default: `mm`).
       - plane angle quantities convert to `default_angle_unit` (default: `deg`).
    3. All other units (e.g. `MPa`, `N*m`, dimensionless) are preserved as-is.
    """
    dst = (target_unit or "").strip()
    src = (param.unit or "").strip()

    if dst:
        if src:
            return param.to_unit(dst)
        return param.model_copy(update={"unit": format_unit_short(dst)})

    if not src:
        return param.model_copy()

    if default_length_unit and is_length_unit(src):
        return param.to_unit(default_length_unit)
    if default_angle_unit and is_angle_unit(src):
        return param.to_unit(default_angle_unit)
    return param.model_copy(update={"unit": format_unit_short(src)})


def normalize_cad_parameters(
    params: Sequence[CadParameter] | Mapping[str, Any],
) -> list[CadParameter]:
    """Normalize a list of CadParameter or a mapping into a list[CadParameter]."""
    if isinstance(params, Mapping):
        out: list[CadParameter] = []
        for name, item in params.items():
            if isinstance(item, CadParameter):
                out.append(item.model_copy(update={"name": str(name)}))
            elif isinstance(item, pint.Quantity):
                out.append(
                    CadParameter(
                        name=str(name),
                        value=float(item.magnitude),
                        unit=format_unit_short(item.units),
                    )
                )
            elif isinstance(item, (tuple, list)) and len(item) >= 2:
                comment = str(item[2]) if len(item) >= 3 else ""
                out.append(
                    CadParameter(
                        name=str(name),
                        value=float(item[0]),
                        unit=str(item[1] or ""),
                        comment=comment,
                    )
                )
            elif isinstance(item, Mapping) and "value" in item:
                out.append(
                    CadParameter(
                        name=str(name),
                        value=float(item["value"]),
                        unit=str(item.get("unit") or item.get("units") or ""),
                        comment=str(item.get("comment") or ""),
                        expression=str(item.get("expression") or ""),
                        external=bool(item.get("external", True)),
                        read_only=bool(item.get("read_only", False)),
                    )
                )
            elif isinstance(item, (int, float)) and not isinstance(item, bool):
                out.append(CadParameter(name=str(name), value=float(item), unit=""))
            else:
                raise CadBridgeError(
                    f"Unsupported parameter value for '{name}': {item!r}"
                )
        return out

    result: list[CadParameter] = []
    for item in params:
        if isinstance(item, CadParameter):
            result.append(item)
        elif isinstance(item, Mapping):
            result.append(CadParameter.model_validate(item))
        else:
            raise CadBridgeError(f"Expected CadParameter, got {type(item).__name__}")
    return result


class CadSyncReport(BaseModel):
    """Structured result returned by CAD export/import operations."""

    backend: str
    document: str
    direction: Literal["export", "import"]
    mode: str = ""
    updated: list[str] = Field(default_factory=list)
    skipped: list[str] = Field(default_factory=list)
    missing_in_target: list[str] = Field(default_factory=list)
    rebuilt: bool = False
    saved: bool = False
    macro_path: str | None = None
    parameters: list[CadParameter] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class CadBridge(ABC):
    """Unified bidirectional parametric CAD bridge interface."""

    backend_name: str = "generic"
    supported_extensions: tuple[str, ...] = ()

    @abstractmethod
    def is_available(self) -> bool:
        """Return True if this CAD bridge can operate in the current environment."""

    def diagnostics(self) -> dict[str, Any]:
        """Return environment diagnostic details for troubleshooting."""
        return {
            "backend": self.backend_name,
            "available": self.is_available(),
            "supported_extensions": list(self.supported_extensions),
        }

    @abstractmethod
    def read_variables(
        self,
        doc_path: str | pathlib.Path,
        *,
        unit_map: Mapping[str, str] | None = None,
    ) -> list[CadParameter]:
        """Read external/parametric variables from a CAD document."""

    @abstractmethod
    def write_variables(
        self,
        doc_path: str | pathlib.Path,
        params: Sequence[CadParameter] | Mapping[str, Any],
        *,
        rebuild: bool = True,
        save: bool = False,
        unit_map: Mapping[str, str] | None = None,
    ) -> CadSyncReport:
        """Write computed OpenMath parameters into a CAD document."""
