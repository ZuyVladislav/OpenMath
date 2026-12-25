"""Bidirectional parametric CAD bridges for OpenMath (KOMPAS-3D, FreeCAD, DXF R12, OpenSCAD, JSON)."""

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
from openmath.cad.doctor import format_cad_doctor_text, run_cad_doctor
from openmath.cad.dxf_profile import (
    DXF_PROFILE_KINDS,
    build_gost_profile_dxf,
    export_gost_profile_dxf,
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
from openmath.cad.openscad_bridge import (
    OpenSCADBridge,
    generate_openscad_from_worksheet,
    render_openscad_source,
)
from openmath.cad.sync import (
    batch_cad_variants,
    batch_cad_variants_zip_bytes,
    detect_cad_bridge,
    export_worksheet_to_cad,
    extract_worksheet_cad_parameters,
    import_cad_to_worksheet,
)
from openmath.cad.templates import (
    TEMPLATE_CATALOG,
    CadTemplateSpec,
    generate_cad_template,
    get_template_parameters,
    list_cad_templates,
)

__all__ = [
    "CAD_MANIFEST_SCHEMA",
    "DXF_PROFILE_KINDS",
    "FREECAD_PARTDESIGN_PROPS",
    "FREECAD_PROPERTY_UNITS",
    "FREECAD_SKETCH_CONSTRAINT_TYPES",
    "KOMPAS_API5_TOP_PART",
    "TEMPLATE_CATALOG",
    "CadBridge",
    "CadBridgeError",
    "CadDocumentError",
    "CadParameter",
    "CadSyncReport",
    "CadTemplateSpec",
    "CadUnavailableError",
    "CadUnitConversionError",
    "FreeCADBridge",
    "JsonManifestBridge",
    "Kompas3DBridge",
    "KompasComAdapter",
    "KompasRawVariable",
    "OpenSCADBridge",
    "Win32KompasAdapter",
    "batch_cad_variants",
    "batch_cad_variants_zip_bytes",
    "build_gost_profile_dxf",
    "convert_parameter_for_cad",
    "create_fcstd_template",
    "detect_cad_bridge",
    "export_gost_profile_dxf",
    "export_worksheet_to_cad",
    "extract_unit_from_comment",
    "extract_worksheet_cad_parameters",
    "format_cad_doctor_text",
    "generate_cad_template",
    "generate_openscad_from_worksheet",
    "generate_recompute_macro",
    "get_template_parameters",
    "import_cad_to_worksheet",
    "is_angle_unit",
    "is_length_unit",
    "list_cad_templates",
    "normalize_cad_parameters",
    "render_openscad_source",
    "run_cad_doctor",
]
