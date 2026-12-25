"""Bidirectional parametric CAD bridges for OpenMath (KOMPAS-3D, FreeCAD, JSON manifest)."""

from openmath.cad.base import (
    CadBridge,
    CadBridgeError,
    CadDocumentError,
    CadParameter,
    CadSyncReport,
    CadUnavailableError,
    CadUnitConversionError,
    convert_parameter_for_cad,
    extract_unit_from_comment,
    is_angle_unit,
    is_length_unit,
    normalize_cad_parameters,
)
from openmath.cad.freecad_bridge import (
    FREECAD_PARTDESIGN_PROPS,
    FREECAD_PROPERTY_UNITS,
    FREECAD_SKETCH_CONSTRAINT_TYPES,
    FreeCADBridge,
    create_fcstd_template,
    generate_recompute_macro,
)
from openmath.cad.json_bridge import CAD_MANIFEST_SCHEMA, JsonManifestBridge
from openmath.cad.kompas3d import (
    KOMPAS_API5_TOP_PART,
    Kompas3DBridge,
    KompasComAdapter,
    KompasRawVariable,
    Win32KompasAdapter,
)
from openmath.cad.sync import (
    batch_cad_variants,
    batch_cad_variants_zip_bytes,
    detect_cad_bridge,
    export_worksheet_to_cad,
    extract_worksheet_cad_parameters,
    import_cad_to_worksheet,
)

__all__ = [
    "CAD_MANIFEST_SCHEMA",
    "FREECAD_PARTDESIGN_PROPS",
    "FREECAD_PROPERTY_UNITS",
    "FREECAD_SKETCH_CONSTRAINT_TYPES",
    "KOMPAS_API5_TOP_PART",
    "CadBridge",
    "CadBridgeError",
    "CadDocumentError",
    "CadParameter",
    "CadSyncReport",
    "CadUnavailableError",
    "CadUnitConversionError",
    "FreeCADBridge",
    "JsonManifestBridge",
    "Kompas3DBridge",
    "KompasComAdapter",
    "KompasRawVariable",
    "Win32KompasAdapter",
    "batch_cad_variants",
    "batch_cad_variants_zip_bytes",
    "convert_parameter_for_cad",
    "create_fcstd_template",
    "detect_cad_bridge",
    "export_worksheet_to_cad",
    "extract_unit_from_comment",
    "extract_worksheet_cad_parameters",
    "generate_recompute_macro",
    "import_cad_to_worksheet",
    "is_angle_unit",
    "is_length_unit",
    "normalize_cad_parameters",
]
