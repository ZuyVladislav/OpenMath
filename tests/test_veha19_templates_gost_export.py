"""Milestone 19 tests: curated gallery of 16 industrial templates with GOST PDF & clean OMML DOCX validation."""

from __future__ import annotations

import pathlib

import pytest

from openmath.template_gallery import (
    INDUSTRIAL_TEMPLATES,
    export_template_gost_package,
    list_industrial_templates,
)


def test_gallery_has_at_least_15_templates_covering_core_domains() -> None:
    specs = list_industrial_templates()
    assert len(specs) >= 15
    cats = {s.category for s in specs}
    for req in ("Балки и рамы", "Фермы", "Валы", "Подшипники", "Шестерни", "Соединения", "Сосуды", "Теплообмен", "Гидравлика", "Электропривод"):
        assert req in cats, f"Missing domain category: {req}"


@pytest.mark.parametrize("spec", INDUSTRIAL_TEMPLATES, ids=lambda s: s.id)
def test_template_gost_pdf_and_clean_omml_docx(spec, tmp_path: pathlib.Path) -> None:
    res = export_template_gost_package(spec.id, tmp_path)
    assert res["eval_errors"] == [], f"{spec.id} evaluation errors: {res['eval_errors']}"

    # Valid GOST PDF output
    pdf_bytes = pathlib.Path(res["pdf_path"]).read_bytes()
    assert pdf_bytes.startswith(b"%PDF-"), f"{spec.id} PDF header invalid"
    assert res["pdf_bytes"] > 2000, f"{spec.id} PDF unexpectedly small"

    # Valid clean OMML DOCX (zero <w:shd>, Word 365 compatible)
    audit = res["docx_audit"]
    assert audit["ok"] is True, f"{spec.id} DOCX audit failed: {audit}"
    assert audit["shading_count"] == 0, f"{spec.id} DOCX contains shading (<w:shd>): {audit['shading_count']}"
    assert audit["omath_count"] > 0, f"{spec.id} DOCX has no native OMML equations"
    assert audit["word365_compatible"] is True, f"{spec.id} DOCX failed Word 365 check: {audit}"
