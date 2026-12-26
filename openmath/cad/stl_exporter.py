"""Compatibility alias re-exporting pure-Python 3D STL mesh builders from `openmath.cad.stl_export`."""

from openmath.cad.stl_export import (
    STL_PART_KINDS,
    build_gost_part_stl,
    export_gost_part_stl,
    resolve_stl_dimensions,
    serialize_stl_ascii,
    serialize_stl_binary,
    validate_stl_mesh,
)

__all__ = [
    "STL_PART_KINDS",
    "build_gost_part_stl",
    "export_gost_part_stl",
    "resolve_stl_dimensions",
    "serialize_stl_ascii",
    "serialize_stl_binary",
    "validate_stl_mesh",
]
