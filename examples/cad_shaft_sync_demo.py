"""End-to-end demo: bidirectional OpenMath <-> FreeCAD / KOMPAS-3D shaft sync.

Runs completely offline without requiring FreeCAD or KOMPAS-3D to be installed:
1. Loads `examples/shaft_machine_design.omath.json` and computes the reducer shaft.
2. Creates a parametric FreeCAD `.FCStd` model (Spreadsheet + VarSet) and exports computed
   dimensions (`d_calc`, `d_std`, `tau_fact`) + recompute macro `.FCMacro`.
3. Exports a universal JSON parameter manifest (`shaft_params.cad.json`).
4. Simulates a CAD engineer modifying input torque/power parameters in `.FCStd` and imports
   them back into OpenMath with instant recalculation.
5. Prints KOMPAS-3D COM API diagnostics for Windows workstations.
"""

from __future__ import annotations

import pathlib
import sys
import tempfile

_REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from openmath.batch import load_template
from openmath.cad import (
    CadParameter,
    FreeCADBridge,
    Kompas3DBridge,
    create_fcstd_template,
    export_worksheet_to_cad,
    import_cad_to_worksheet,
)


def main() -> None:
    repo_root = pathlib.Path(__file__).resolve().parent.parent
    sheet_path = repo_root / "examples" / "shaft_machine_design.omath.json"
    ws = load_template(sheet_path)

    with tempfile.TemporaryDirectory(prefix="openmath_cad_demo_") as tmp:
        work = pathlib.Path(tmp)
        fcstd_path = work / "reducer_shaft.FCStd"
        manifest_path = work / "shaft_params.cad.json"

        # 1. Create starter parametric FreeCAD model (.FCStd)
        create_fcstd_template(
            fcstd_path,
            [
                CadParameter(name="d_shaft", value=30.0, unit="mm", comment="Стандартный диаметр вала"),
                CadParameter(name="d_calc", value=28.0, unit="mm", comment="Расчетный диаметр вала"),
                CadParameter(name="P", value=18.0, unit="kW", comment="Мощность привода"),
                CadParameter(name="n", value=750.0, unit="rpm", comment="Частота вращения"),
            ],
            container="both",
        )

        # 2. Export computed OpenMath outputs into FreeCAD (.FCStd) + generate .FCMacro
        report_fc = export_worksheet_to_cad(
            ws,
            fcstd_path,
            names=["d_calc", "d_std"],
            name_map={"d_std": "d_shaft"},
            save=True,
            emit_macro=True,
        )
        print("FreeCAD export:", report_fc.updated, "macro:", report_fc.macro_path)

        # 3. Export universal JSON manifest
        report_json = export_worksheet_to_cad(ws, manifest_path, save=True)
        print("JSON manifest parameters:", [f"{p.name}={p.value:g} {p.unit}" for p in report_json.parameters])

        # 4. Simulate engineer raising drive power P to 30 kW in CAD and re-importing into OpenMath
        fc_bridge = FreeCADBridge(mode="archive")
        fc_bridge.write_variables(fcstd_path, {"P": (30.0, "kW")}, save=True, rebuild=False)

        ws_recalc, report_imp = import_cad_to_worksheet(ws, fcstd_path, names=["P"])
        d_std_region = next(r for r in ws_recalc.regions if r.program_target == "d_std")
        print(
            f"Re-imported from FreeCAD ({report_imp.updated}) -> "
            f"recalculated d_std = {d_std_region.result.display_value} {d_std_region.result.unit}"
        )

        # 5. Show KOMPAS-3D COM diagnostics (safe on both Windows and Linux)
        kompas = Kompas3DBridge()
        print("KOMPAS-3D diagnostics:", kompas.diagnostics())


if __name__ == "__main__":
    main()
