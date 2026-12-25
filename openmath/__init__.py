"""OpenMath — Open Source engineering calculation notebook compatible with .mcdx."""

__version__ = "1.0.0"

from openmath.batch import batch_variants
from openmath.engine.evaluator import evaluate_worksheet
from openmath.exporters.docx_exporter import export_docx
from openmath.exporters.pdf_exporter import export_pdf
from openmath.mcdx.reader import inspect_mcdx, read_mcdx
from openmath.mcdx.validator import validate_mcdx_archive
from openmath.mcdx.writer import write_mcdx
from openmath.models import Region, Worksheet

__all__ = [
    "__version__",
    "Worksheet",
    "Region",
    "evaluate_worksheet",
    "read_mcdx",
    "write_mcdx",
    "inspect_mcdx",
    "validate_mcdx_archive",
    "export_pdf",
    "export_docx",
    "batch_variants",
]
