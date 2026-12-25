"""Tests for PageSettings.number_format model field and serialization compatibility."""

from __future__ import annotations

from openmath.models import PageSettings, Worksheet


def test_page_settings_number_format_default_and_roundtrip():
    ps_default = PageSettings()
    assert ps_default.number_format == "general"

    for fmt in ("general", "fixed", "scientific", "engineering"):
        ws = Worksheet(title="Format check", page_settings=PageSettings(number_format=fmt))
        raw = ws.to_json()
        restored = Worksheet.from_json(raw)
        assert restored.page_settings.number_format == fmt
