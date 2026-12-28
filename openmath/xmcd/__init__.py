"""Mathcad 12/13/14/15 (.xmcd XML) reader and inspector for OpenMath."""

from openmath.xmcd.reader import (
    inspect_xmcd,
    parse_xmcd_xml,
    read_xmcd,
    read_xmcd_with_cached_results,
)

__all__ = [
    "inspect_xmcd",
    "parse_xmcd_xml",
    "read_xmcd",
    "read_xmcd_with_cached_results",
]
