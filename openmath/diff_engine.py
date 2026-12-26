"""Compatibility alias re-exporting semantic revision diff & monochrome PDF report API from `openmath.diff`."""

from openmath.diff import (
    DiffStatus,
    RegionDiffItem,
    WorksheetDiffReport,
    diff_to_html,
    diff_to_markdown,
    diff_to_pdf,
    diff_worksheets,
    format_diff_text,
)

__all__ = [
    "DiffStatus",
    "RegionDiffItem",
    "WorksheetDiffReport",
    "diff_worksheets",
    "format_diff_text",
    "diff_to_markdown",
    "diff_to_html",
    "diff_to_pdf",
]
