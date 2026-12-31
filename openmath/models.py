"""Pydantic models for the OpenMath worksheet format (.omath.json)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator


class GostStamp(BaseModel):
    """Optional GOST 2.104-2006 / SPDS title block metadata."""

    document_code: str = ""
    title: str = ""
    organization: str = ""
    author: str = ""
    checker: str = ""
    sheet_number: int = 1
    sheets_total: int = 1


class PageSettings(BaseModel):
    """Page layout settings for A4 canvas and PDF/DOCX export."""

    paper_size: Literal["A4", "Letter"] = "A4"
    orientation: Literal["portrait", "landscape"] = "portrait"
    width_mm: float = 210.0
    height_mm: float = 297.0
    margin_top_mm: float = 15.0
    margin_bottom_mm: float = 15.0
    margin_left_mm: float = 20.0
    margin_right_mm: float = 10.0
    show_grid: bool = True
    grid_step_mm: float = 5.0
    gost_frame: bool = False
    gost_stamp: GostStamp = Field(default_factory=GostStamp)
    precision: int = 4
    number_format: Literal["general", "fixed", "scientific", "engineering"] = "general"
    origin: int = 0  # Mathcad ORIGIN (0 or 1)
    header_text: str = ""
    footer_text: str = ""
    header_date: str = ""
    show_page_numbers: bool = True
    include_title_page: bool = False


class EvalResult(BaseModel):
    """Evaluation output attached to a region after reactive calculation."""

    ok: bool = True
    value: Any = None
    raw_value: Any = None
    display_value: str = ""
    unit: str = ""
    latex: str = ""
    substitution_latex: str = ""
    symbolic_latex: str = ""
    error: str | None = None
    plot_svg: str | None = None
    plot_series: list[dict[str, Any]] | None = None
    plot_grid: dict[str, Any] | None = None
    stdout: str | None = None
    solved_variables: dict[str, dict[str, Any]] | None = None

    @model_validator(mode="after")
    def _sync_raw_value(self) -> EvalResult:
        if self.raw_value is None and self.value is not None:
            self.raw_value = self.value
        return self


class Region(BaseModel):
    """A single positioned 2D block on the worksheet canvas."""

    id: str
    kind: Literal["math", "text", "table", "plot", "solve", "program", "area", "control"] = "math"
    page: int = 1
    x: float = 25.0  # mm from left page edge
    y: float = 20.0  # mm from top page edge
    width: float = 165.0  # mm
    height: float | None = None  # mm (optional auto height)

    # Math region fields
    expression: str = ""  # Canonical expression, e.g. "sigma := M / W" or "sigma ="
    latex: str = ""  # Optional MathLive LaTeX representation
    operator: Literal["define", "eval", "define_eval", "symbolic", "global_define"] = "define"
    result_unit: str = ""  # Target display unit (unitOverride in Mathcad)
    alias: str | None = None  # Mathcad Input/Output automation alias
    alias_role: Literal["input", "output"] | None = None
    comment: str = ""  # Optional engineering parameter comment (e.g. KOMPAS-3D table)
    show_substitution: bool = True  # Handcalcs-style numeric substitution

    # Text region fields
    text: str = ""
    text_style: Literal["title", "heading", "body", "note"] = "body"

    # Table region fields
    table_name: str = ""
    headers: list[str] = Field(default_factory=list)
    rows: list[list[Any]] = Field(default_factory=list)
    column_units: list[str] = Field(default_factory=list)

    # Embedded ExcelComponent (.xlsx) bindings
    excel_xlsx_b64: str = ""
    excel_inputs: list[dict[str, str]] = Field(default_factory=list)
    excel_outputs: list[dict[str, str]] = Field(default_factory=list)

    # Plot region fields
    plot_type: Literal[
        "xy", "contour", "surface3d", "quiver", "polar", "histogram", "boxplot", "truss2d", "tornado", "mesh2d", "truss3d"
    ] = "xy"
    plot_title: str = ""
    plot_exprs: list[str] = Field(default_factory=list)
    plot_secondary_exprs: list[str] = Field(default_factory=list)
    plot_series_styles: list[dict[str, Any]] = Field(default_factory=list)
    plot_markers: list[str] = Field(default_factory=list)
    annotate_extrema: bool = False
    project_contours: bool = False
    plot_var: str = "x"
    plot_var_y: str = "y"
    x_min: str = "0"
    x_max: str = "10"
    y_min: str = "-3"
    y_max: str = "3"
    x_unit: str = ""
    y_unit: str = ""
    y2_unit: str = ""
    z_unit: str = ""
    x_label: str = "x"
    y_label: str = "y"
    y2_label: str = ""
    z_label: str = "z"
    samples: int = 120
    log_x: bool = False
    log_y: bool = False
    azimuth: float = 40.0
    elevation: float = 28.0

    # Collapsible Area region fields (Mathcad Prime Area + AES-256-GCM Protect Area)
    area_title: str = "Сворачиваемая область"
    area_collapsed: bool = False
    area_height_mm: float = 70.0
    area_hide_on_export: bool = False
    area_locked: bool = False
    area_encrypted_payload: str = ""
    area_kdf_salt: str = ""
    area_kdf_iterations: int = 200_000
    area_protected_count: int = 0

    # Interactive Controls fields (Slider, Checkbox, ComboBox, Button, TextBox)
    control_type: Literal["slider", "checkbox", "combobox", "button", "textbox"] = "slider"
    control_var: str = "x_ctrl"
    control_label: str = ""
    control_value: Any = 0
    control_unit: str = ""
    control_min: float = 0.0
    control_max: float = 100.0
    control_step: float = 1.0
    control_options: list[str] = Field(default_factory=list)
    control_script: str = ""

    # Solve block fields (Given / Constraints / Find / Minimize)
    solve_mode: Literal["find", "minimize", "maximize", "minerr", "odesolve", "pdesolve"] = "find"
    solve_target: str = ""
    solve_func_name: str = ""
    solve_func_params: list[str] = Field(default_factory=list)
    guesses: dict[str, str] = Field(default_factory=dict)
    constraints: list[str] = Field(default_factory=list)
    objective: str = ""
    targets: list[str] = Field(default_factory=list)
    target_units: dict[str, str] = Field(default_factory=dict)

    # Embedded image metadata (preserved from .mcdx <ws:picture>)
    image_data_uri: str = ""
    image_caption: str = ""

    # Program block fields
    program_lang: Literal["mathcad", "python"] = "mathcad"
    program_target: str = ""
    program_code: str = ""
    program_result_unit: str = ""

    # Computed output (populated by evaluator)
    result: EvalResult | None = None

    @model_validator(mode="before")
    @classmethod
    def _accept_log_aliases(cls, data: Any) -> Any:
        if isinstance(data, dict):
            if "x_log" in data and "log_x" not in data:
                data = dict(data)
                data["log_x"] = bool(data.pop("x_log"))
            elif "x_log" in data:
                data = dict(data)
                data.pop("x_log", None)
            if "y_log" in data and "log_y" not in data:
                data = dict(data)
                data["log_y"] = bool(data.pop("y_log"))
            elif "y_log" in data:
                data = dict(data)
                data.pop("y_log", None)
        return data

    @property
    def x_log(self) -> bool:
        return self.log_x

    @x_log.setter
    def x_log(self, value: bool) -> None:
        self.log_x = bool(value)

    @property
    def y_log(self) -> bool:
        return self.log_y

    @y_log.setter
    def y_log(self, value: bool) -> None:
        self.log_y = bool(value)


class Worksheet(BaseModel):
    """Top-level OpenMath calculation sheet (.omath.json)."""

    schema_version: str = "1.0"
    title: str = "Untitled Engineering Calculation"
    author: str = ""
    description: str = ""
    page_settings: PageSettings = Field(default_factory=PageSettings)
    regions: list[Region] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)

    def sorted_regions(self) -> list[Region]:
        """Sort regions in Mathcad evaluation order: page, top-to-bottom, left-to-right."""
        return sorted(
            self.regions,
            key=lambda r: (r.page, round(r.y, 2), round(r.x, 2), r.id),
        )

    def to_json(self, indent: int = 2) -> str:
        return self.model_dump_json(indent=indent)

    @classmethod
    def from_json(cls, data: str) -> Worksheet:
        return cls.model_validate_json(data)
