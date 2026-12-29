"""Clean-room Apache-2.0 compatibility extensions for thermodynamic fluid constants
(NIST Chemistry WebBook / ASHRAE Standard 34 reference data) and basic EFI test utilities.

All values are standard public scientific constants; zero third-party DLLs or proprietary code.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np


@dataclass(frozen=True)
class FluidConstants:
    """Public NIST/ASHRAE thermodynamic reference constants for a pure refrigerant or fluid."""

    name: str
    molar_mass: float  # g/mol (kg/kmol)
    t_triple: float  # K
    t_nbp: float  # normal boiling point, K
    t_crit: float  # critical temperature, K
    p_crit: float  # critical pressure, MPa
    rho_crit: float  # critical density, kg/m^3
    acentric: float  # Pitzer acentric factor (-)
    dipole: float  # dipole moment, Debye


# Public NIST Chemistry WebBook / ASHRAE 34 thermodynamic constants (SI / MPa / K / kg/m^3)
_FLUID_DB: dict[str, FluidConstants] = {
    "R22": FluidConstants("R22", 86.468, 115.73, 232.34, 369.295, 4.9900, 523.84216696, 0.22082, 1.458),
    "R12": FluidConstants("R12", 120.913, 116.099, 243.398, 385.12, 4.1361, 564.999969053, 0.17948, 0.510),
    "R134A": FluidConstants("R134a", 102.032, 169.85, 247.076, 374.21, 4.05928, 511.90, 0.32684, 2.058),
    "R32": FluidConstants("R32", 52.024, 136.34, 221.499, 351.255, 5.782, 424.0, 0.2769, 1.978),
    "R125": FluidConstants("R125", 120.021, 172.52, 225.06, 339.173, 3.6177, 573.58, 0.3052, 1.563),
    "R143A": FluidConstants("R143a", 84.041, 161.34, 225.91, 345.857, 3.7610, 431.0, 0.2615, 2.340),
    "R290": FluidConstants("R290", 44.0956, 85.525, 231.036, 369.89, 4.2512, 220.48, 0.1521, 0.084),
    "R600A": FluidConstants("R600a", 58.1222, 113.73, 261.40, 407.81, 3.629, 225.5, 0.1840, 0.132),
    "R717": FluidConstants("R717", 17.0303, 195.495, 239.823, 405.40, 11.333, 225.0, 0.25601, 1.470),
    "AMMONIA": FluidConstants("R717", 17.0303, 195.495, 239.823, 405.40, 11.333, 225.0, 0.25601, 1.470),
    "R744": FluidConstants("R744", 44.0098, 216.592, 194.685, 304.1282, 7.3773, 467.6, 0.22394, 0.0),
    "CO2": FluidConstants("R744", 44.0098, 216.592, 194.685, 304.1282, 7.3773, 467.6, 0.22394, 0.0),
    "R718": FluidConstants("Water", 18.01528, 273.16, 373.124, 647.096, 22.064, 322.0, 0.3443, 1.855),
    "WATER": FluidConstants("Water", 18.01528, 273.16, 373.124, 647.096, 22.064, 322.0, 0.3443, 1.855),
    "N2": FluidConstants("Nitrogen", 28.01348, 63.151, 77.355, 126.192, 3.3958, 313.3, 0.0372, 0.0),
    "O2": FluidConstants("Oxygen", 31.9988, 54.361, 90.188, 154.581, 5.043, 436.14, 0.0222, 0.0),
    "AR": FluidConstants("Argon", 39.948, 83.8058, 87.302, 150.687, 4.863, 535.6, -0.00219, 0.0),
    "CH4": FluidConstants("Methane", 16.0428, 90.6941, 111.667, 190.564, 4.5992, 162.66, 0.01142, 0.0),
}

# Universal gas constant (CODATA 2018 exact), J/(mol*K)
_R_UNIV = 8.31446261815324


def build_extensions_compat_builtins() -> dict[str, Any]:
    """Return clean-room Apache-2.0 thermodynamic & EFI utility built-ins for an evaluation session."""
    # Default active 2-component fluid slot registry (1-based indexing matching refrigerant table conventions)
    active_fluids: list[FluidConstants] = [_FLUID_DB["R22"], _FLUID_DB["R12"]]

    def _mag(x: Any) -> Any:
        return x.magnitude if hasattr(x, "magnitude") else x

    def _get_fluid(idx: Any) -> FluidConstants | None:
        try:
            k = int(round(float(_mag(idx))))
        except Exception:
            return None
        if 1 <= k <= len(active_fluids):
            return active_fluids[k - 1]
        return None

    def rfp_set_fluids(*names: Any) -> int:
        """Configure active refrigerant/fluid slots by NIST/ASHRAE name (e.g. rfp_set_fluids('R134a', 'R32'))."""
        nonlocal active_fluids
        parsed: list[FluidConstants] = []
        for nm in names:
            key = str(nm).strip().upper().replace(".FLD", "")
            if "\\" in key:
                key = key.rsplit("\\", 1)[-1]
            if "/" in key:
                key = key.rsplit("/", 1)[-1]
            if key in _FLUID_DB:
                parsed.append(_FLUID_DB[key])
        if parsed:
            active_fluids = parsed
        return len(active_fluids)

    def name_i(idx: Any) -> str:
        fl = _get_fluid(idx)
        return fl.name if fl is not None else "not defined"

    def mu_i(idx: Any) -> float:
        fl = _get_fluid(idx)
        if fl is None:
            raise ValueError(f"Fluid index {idx} is not defined")
        return fl.molar_mass

    def t_tp_i(idx: Any) -> float:
        fl = _get_fluid(idx)
        if fl is None:
            raise ValueError(f"Fluid index {idx} is not defined")
        return fl.t_triple

    def t_nb_i(idx: Any) -> float:
        fl = _get_fluid(idx)
        if fl is None:
            raise ValueError(f"Fluid index {idx} is not defined")
        return fl.t_nbp

    def t_c_i(idx: Any) -> float:
        fl = _get_fluid(idx)
        if fl is None:
            raise ValueError(f"Fluid index {idx} is not defined")
        return fl.t_crit

    def p_c_i(idx: Any) -> float:
        fl = _get_fluid(idx)
        if fl is None:
            raise ValueError(f"Fluid index {idx} is not defined")
        return fl.p_crit

    def rho_c_i(idx: Any) -> float:
        fl = _get_fluid(idx)
        if fl is None:
            raise ValueError(f"Fluid index {idx} is not defined")
        return fl.rho_crit

    def r_i(idx: Any) -> float:
        fl = _get_fluid(idx)
        if fl is None:
            raise ValueError(f"Fluid index {idx} is not defined")
        return (_R_UNIV * 1000.0) / fl.molar_mass

    def z_c_i(idx: Any) -> float:
        fl = _get_fluid(idx)
        if fl is None:
            raise ValueError(f"Fluid index {idx} is not defined")
        r_spec = (_R_UNIV * 1000.0) / fl.molar_mass
        return (fl.p_crit * 1e6) / (r_spec * fl.rho_crit * fl.t_crit)

    def acf_i(idx: Any) -> float:
        fl = _get_fluid(idx)
        if fl is None:
            raise ValueError(f"Fluid index {idx} is not defined")
        return fl.acentric

    def dip_i(idx: Any) -> float:
        fl = _get_fluid(idx)
        if fl is None:
            raise ValueError(f"Fluid index {idx} is not defined")
        return fl.dipole

    def x_kg(mole_fracs: Any) -> np.ndarray:
        """Convert molar fractions vector to mass fractions using active fluid molar masses."""
        z = np.asarray(_mag(mole_fracs), dtype=float).ravel()
        mm = np.array([active_fluids[i].molar_mass for i in range(min(len(z), len(active_fluids)))], dtype=float)
        if len(mm) < len(z):
            mm = np.pad(mm, (0, len(z) - len(mm)), constant_values=1.0)
        w = z * mm
        s = float(np.sum(w))
        return w / s if s > 0 else w

    def x_mol(mass_fracs: Any) -> np.ndarray:
        """Convert mass fractions vector to molar fractions using active fluid molar masses."""
        w = np.asarray(_mag(mass_fracs), dtype=float).ravel()
        mm = np.array([active_fluids[i].molar_mass for i in range(min(len(w), len(active_fluids)))], dtype=float)
        if len(mm) < len(w):
            mm = np.pad(mm, (0, len(w) - len(mm)), constant_values=1.0)
        n = w / mm
        s = float(np.sum(n))
        return n / s if s > 0 else n

    # Clean-room pure math/string EFI compatibility helpers (zero external DLL calls)
    def _echo(val: Any) -> str:
        return str(val)

    def _efi_sum(a: Any, b: Any) -> Any:
        return a + b

    def _efi_double(z: Any) -> Any:
        return 2 * z

    def _efi_cplx_grid(rows: Any, cols: Any) -> np.ndarray:
        r = max(1, int(round(float(_mag(rows)))))
        c = max(1, int(round(float(_mag(cols)))))
        mat = np.zeros((r, c), dtype=complex if c > 1 else float)
        for i in range(r):
            for j in range(c):
                mat[i, j] = complex(i, j) if c > 1 else float(i)
        return mat

    def _efi_transpose(m: Any) -> np.ndarray:
        arr = np.asarray(_mag(m))
        if arr.ndim == 1:
            return arr.reshape(1, -1)
        return arr.T

    return {
        # Refrigerant / fluid reference table functions (NIST/ASHRAE clean-room)
        "rfp_set_fluids": rfp_set_fluids,
        "name_i": name_i,
        "μ_i": mu_i,
        "mu_i": mu_i,
        "T_tp_i": t_tp_i,
        "T_nb_i": t_nb_i,
        "T_nbp_i": t_nb_i,
        "T_c_i": t_c_i,
        "T_cr_i": t_c_i,
        "p_c_i": p_c_i,
        "P_cr_i": p_c_i,
        "ρ_c_i": rho_c_i,
        "rho_c_i": rho_c_i,
        "z_c_i": z_c_i,
        "acf_i": acf_i,
        "dip_i": dip_i,
        "R_i": r_i,
        "x_kg": x_kg,
        "x_mol": x_mol,
        # Pure math/string EFI helpers
        "csecho": _echo,
        "vbecho": _echo,
        "cppecho": _echo,
        "cppsum": _efi_sum,
        "vbsum": _efi_sum,
        "cstest1": _efi_double,
        "vbtest1": _efi_double,
        "cstest3": _efi_cplx_grid,
        "vbtest3": _efi_cplx_grid,
        "cstranspose": _efi_transpose,
    }
