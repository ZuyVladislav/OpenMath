"""PTC Mathcad Prime (.mcdx) OPC/XML namespaces and constants."""

from __future__ import annotations

WS_NS = "http://schemas.mathsoft.com/worksheet50"
ML_NS = "http://schemas.mathsoft.com/math50"
U_NS = "http://schemas.mathsoft.com/units10"
P_NS = "http://schemas.mathsoft.com/provenance10"
RES_NS = "http://schemas.mathsoft.com/result10"
PRES_NS = "http://schemas.ptc.com/mathcad/settings/presentation10"
CALC_NS = "http://schemas.ptc.com/mathcad/settings/calculation10"
INT_NS = "http://schemas.ptc.com/integration10"
XAML_NS = "http://schemas.microsoft.com/winfx/2006/xaml/presentation"
REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
CT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"
R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
VE_NS = "http://schemas.openxmlformats.org/markup-compatibility/2006"
XSI_NS = "http://www.w3.org/2001/XMLSchema-instance"
XML_NS = "http://www.w3.org/XML/1998/namespace"
CP_NS = "http://schemas.openxmlformats.org/package/2006/metadata/core-properties"
DC_NS = "http://purl.org/dc/elements/1.1/"
APP_NS = "http://schemas.mathsoft.com/extended-properties"

# Mathcad Prime stores region positions in 96-DPI device-independent pixels (DIP)
PX_PER_MM = 96.0 / 25.4
A4_HEIGHT_PX = 297.0 * PX_PER_MM


def localname(tag: str) -> str:
    """Strip Clark-notation namespace prefix from an XML tag."""
    if not isinstance(tag, str):
        return ""
    if tag.startswith("{"):
        return tag.split("}", 1)[1]
    return tag
