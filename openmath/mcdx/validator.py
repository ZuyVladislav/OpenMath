"""XSD and OPC structural validator for PTC Mathcad Prime (.mcdx) archives."""

from __future__ import annotations

import pathlib
import sys
import zipfile
from typing import Any

from lxml import etree

XSD_DIR = (
    pathlib.Path(getattr(sys, "_MEIPASS")) / "openmath" / "mcdx" / "xsd"
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS")
    else pathlib.Path(__file__).resolve().parent / "xsd"
)
_SAFE_XML_PARSER = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False, dtd_validation=False)


def validate_mcdx_archive(path: str | pathlib.Path) -> dict[str, Any]:
    """Validate an .mcdx archive's OPC structure and XML parts against Mathcad Prime XSD schemas."""
    p = pathlib.Path(path).resolve()
    errors: list[str] = []
    checked_parts: list[str] = []

    required_entries = {
        "[Content_Types].xml",
        "_rels/.rels",
        "mathcad/worksheet.xml",
        "mathcad/result.xml",
        "mathcad/integration.xml",
        "mathcad/settings/presentation.xml",
        "mathcad/settings/calculation.xml",
        "docProps/core.xml",
        "docProps/app.xml",
    }

    with zipfile.ZipFile(p, "r") as zf:
        names = set(zf.namelist())
        missing = sorted(required_entries - names)
        if missing:
            errors.append(f"Missing required OPC entries: {', '.join(missing)}")

        # Parse all XML parts to guarantee well-formed XML
        for entry in sorted(names):
            if entry.endswith(".xml") or entry.endswith(".rels"):
                try:
                    etree.fromstring(zf.read(entry), parser=_SAFE_XML_PARSER)
                    checked_parts.append(entry)
                except etree.XMLSyntaxError as exc:
                    errors.append(f"XML syntax error in {entry}: {exc}")

        # Validate key parts against available XSD schemas
        schema_pairs = [
            ("mathcad/worksheet.xml", XSD_DIR / "worksheet50.xsd"),
            ("mathcad/result.xml", XSD_DIR / "result10.xsd"),
            ("mathcad/settings/presentation.xml", XSD_DIR / "presentation10.xsd"),
        ]
        for entry, xsd_path in schema_pairs:
            if entry in names and xsd_path.exists():
                try:
                    schema_doc = etree.parse(str(xsd_path), parser=_SAFE_XML_PARSER)
                    schema = etree.XMLSchema(schema_doc)
                    doc = etree.fromstring(zf.read(entry), parser=_SAFE_XML_PARSER)
                    if not schema.validate(doc):
                        for log_item in schema.error_log:
                            errors.append(f"XSD ({entry}:{log_item.line}): {log_item.message}")
                except Exception as exc:
                    # Schema cross-imports may need base_url resolution
                    errors.append(f"XSD validation error on {entry}: {exc}")

    return {
        "valid": len(errors) == 0,
        "file": str(p),
        "checked_parts": checked_parts,
        "errors": errors,
    }
