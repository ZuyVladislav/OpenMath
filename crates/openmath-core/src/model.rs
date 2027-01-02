//! Worksheet data model (`WorksheetDoc`, `Region`, `EvalResult`, `PageSettings`, `GostStamp`).
//!
//! Wire-compatible with OpenMath `.omath.json` schema v1.0 and Web UI (`web/src/types.ts`).

use std::collections::BTreeMap;

use serde::{Deserialize, Serialize};
use serde_json::Value as JsonValue;

/// GOST 2.104-2006 / SPDS title block metadata.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct GostStamp {
    pub document_code: String,
    pub title: String,
    pub organization: String,
    pub author: String,
    pub checker: String,
    pub sheet_number: u32,
    pub sheets_total: u32,
}

impl Default for GostStamp {
    fn default() -> Self {
        Self {
            document_code: String::new(),
            title: String::new(),
            organization: String::new(),
            author: String::new(),
            checker: String::new(),
            sheet_number: 1,
            sheets_total: 1,
        }
    }
}

/// Page layout settings for A4/Letter canvas and PDF/DOCX export.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct PageSettings {
    pub paper_size: String,
    pub orientation: String,
    pub width_mm: f64,
    pub height_mm: f64,
    pub margin_top_mm: f64,
    pub margin_bottom_mm: f64,
    pub margin_left_mm: f64,
    pub margin_right_mm: f64,
    pub show_grid: bool,
    pub grid_step_mm: f64,
    pub gost_frame: bool,
    pub gost_stamp: GostStamp,
    pub precision: usize,
    pub number_format: String,
    pub origin: i32,
    pub header_text: String,
    pub footer_text: String,
    pub header_date: String,
    pub show_page_numbers: bool,
    pub include_title_page: bool,
}

impl Default for PageSettings {
    fn default() -> Self {
        Self {
            paper_size: "A4".to_owned(),
            orientation: "portrait".to_owned(),
            width_mm: 210.0,
            height_mm: 297.0,
            margin_top_mm: 15.0,
            margin_bottom_mm: 15.0,
            margin_left_mm: 20.0,
            margin_right_mm: 10.0,
            show_grid: true,
            grid_step_mm: 5.0,
            gost_frame: false,
            gost_stamp: GostStamp::default(),
            precision: 4,
            number_format: "general".to_owned(),
            origin: 0,
            header_text: String::new(),
            footer_text: String::new(),
            header_date: String::new(),
            show_page_numbers: true,
            include_title_page: false,
        }
    }
}

/// Solved variable summary attached to Solve Block results.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct SolvedVarInfo {
    pub value: f64,
    pub display: String,
    pub unit: String,
}

/// Evaluation output attached to a region after reactive calculation.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct EvalResult {
    pub ok: bool,
    pub value: Option<JsonValue>,
    pub raw_value: Option<JsonValue>,
    pub display_value: String,
    pub unit: String,
    pub latex: String,
    pub substitution_latex: String,
    pub symbolic_latex: String,
    pub error: Option<String>,
    pub plot_svg: Option<String>,
    pub plot_series: Option<Vec<JsonValue>>,
    pub plot_grid: Option<JsonValue>,
    pub stdout: Option<String>,
    pub solved_variables: Option<BTreeMap<String, SolvedVarInfo>>,
}

impl Default for EvalResult {
    fn default() -> Self {
        Self {
            ok: true,
            value: None,
            raw_value: None,
            display_value: String::new(),
            unit: String::new(),
            latex: String::new(),
            substitution_latex: String::new(),
            symbolic_latex: String::new(),
            error: None,
            plot_svg: None,
            plot_series: None,
            plot_grid: None,
            stdout: None,
            solved_variables: None,
        }
    }
}

/// A single positioned 2D block on the worksheet canvas.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct Region {
    pub id: String,
    pub kind: String,
    pub page: u32,
    pub x: f64,
    pub y: f64,
    pub width: f64,
    pub height: Option<f64>,

    // Math region fields
    pub expression: String,
    pub latex: String,
    pub operator: String,
    pub result_unit: String,
    pub alias: Option<String>,
    pub alias_role: Option<String>,
    pub comment: String,
    pub show_substitution: bool,

    // Text region fields
    pub text: String,
    pub text_style: String,

    // Table & embedded ExcelComponent fields
    pub table_name: String,
    pub headers: Vec<String>,
    pub rows: Vec<Vec<JsonValue>>,
    pub column_units: Vec<String>,
    pub excel_xlsx_b64: String,
    pub excel_inputs: Vec<BTreeMap<String, String>>,
    pub excel_outputs: Vec<BTreeMap<String, String>>,

    // Plot region fields
    pub plot_type: String,
    pub plot_title: String,
    pub plot_exprs: Vec<String>,
    pub plot_secondary_exprs: Vec<String>,
    pub plot_series_styles: Vec<JsonValue>,
    pub plot_markers: Vec<String>,
    pub annotate_extrema: bool,
    pub project_contours: bool,
    pub plot_var: String,
    pub plot_var_y: String,
    pub x_min: String,
    pub x_max: String,
    pub y_min: String,
    pub y_max: String,
    pub x_unit: String,
    pub y_unit: String,
    pub y2_unit: String,
    pub z_unit: String,
    pub x_label: String,
    pub y_label: String,
    pub y2_label: String,
    pub z_label: String,
    pub samples: usize,
    #[serde(alias = "x_log")]
    pub log_x: bool,
    #[serde(alias = "y_log")]
    pub log_y: bool,
    pub azimuth: f64,
    pub elevation: f64,

    // Collapsible Area & AES-256-GCM Protect Area fields
    pub area_title: String,
    pub area_collapsed: bool,
    pub area_height_mm: f64,
    pub area_hide_on_export: bool,
    pub area_locked: bool,
    pub area_encrypted_payload: String,
    pub area_kdf_salt: String,
    pub area_kdf_iterations: u32,
    pub area_protected_count: usize,

    // Interactive Controls
    pub control_type: String,
    pub control_var: String,
    pub control_label: String,
    pub control_value: JsonValue,
    pub control_unit: String,
    pub control_min: f64,
    pub control_max: f64,
    pub control_step: f64,
    pub control_options: Vec<String>,
    pub control_script: String,

    // Solve Block
    pub solve_mode: String,
    pub solve_target: String,
    pub solve_func_name: String,
    pub solve_func_params: Vec<String>,
    pub guesses: BTreeMap<String, String>,
    pub constraints: Vec<String>,
    pub objective: String,
    pub targets: Vec<String>,
    pub target_units: BTreeMap<String, String>,

    // Embedded image metadata
    pub image_data_uri: String,
    pub image_caption: String,

    // Program block
    pub program_lang: String,
    pub program_target: String,
    pub program_code: String,
    pub program_result_unit: String,

    // Computed evaluation output
    pub result: Option<EvalResult>,
}

impl Default for Region {
    fn default() -> Self {
        Self {
            id: String::new(),
            kind: "math".to_owned(),
            page: 1,
            x: 25.0,
            y: 20.0,
            width: 165.0,
            height: None,
            expression: String::new(),
            latex: String::new(),
            operator: "define".to_owned(),
            result_unit: String::new(),
            alias: None,
            alias_role: None,
            comment: String::new(),
            show_substitution: true,
            text: String::new(),
            text_style: "body".to_owned(),
            table_name: String::new(),
            headers: Vec::new(),
            rows: Vec::new(),
            column_units: Vec::new(),
            excel_xlsx_b64: String::new(),
            excel_inputs: Vec::new(),
            excel_outputs: Vec::new(),
            plot_type: "xy".to_owned(),
            plot_title: String::new(),
            plot_exprs: Vec::new(),
            plot_secondary_exprs: Vec::new(),
            plot_series_styles: Vec::new(),
            plot_markers: Vec::new(),
            annotate_extrema: false,
            project_contours: false,
            plot_var: "x".to_owned(),
            plot_var_y: "y".to_owned(),
            x_min: "0".to_owned(),
            x_max: "10".to_owned(),
            y_min: "-3".to_owned(),
            y_max: "3".to_owned(),
            x_unit: String::new(),
            y_unit: String::new(),
            y2_unit: String::new(),
            z_unit: String::new(),
            x_label: "x".to_owned(),
            y_label: "y".to_owned(),
            y2_label: String::new(),
            z_label: "z".to_owned(),
            samples: 120,
            log_x: false,
            log_y: false,
            azimuth: 40.0,
            elevation: 28.0,
            area_title: "Collapsible Area".to_owned(),
            area_collapsed: false,
            area_height_mm: 70.0,
            area_hide_on_export: false,
            area_locked: false,
            area_encrypted_payload: String::new(),
            area_kdf_salt: String::new(),
            area_kdf_iterations: 200_000,
            area_protected_count: 0,
            control_type: "slider".to_owned(),
            control_var: "x_ctrl".to_owned(),
            control_label: String::new(),
            control_value: JsonValue::from(0),
            control_unit: String::new(),
            control_min: 0.0,
            control_max: 100.0,
            control_step: 1.0,
            control_options: Vec::new(),
            control_script: String::new(),
            solve_mode: "find".to_owned(),
            solve_target: String::new(),
            solve_func_name: String::new(),
            solve_func_params: Vec::new(),
            guesses: BTreeMap::new(),
            constraints: Vec::new(),
            objective: String::new(),
            targets: Vec::new(),
            target_units: BTreeMap::new(),
            image_data_uri: String::new(),
            image_caption: String::new(),
            program_lang: "mathcad".to_owned(),
            program_target: String::new(),
            program_code: String::new(),
            program_result_unit: String::new(),
            result: None,
        }
    }
}

/// Top-level OpenMath calculation sheet (`.omath.json`).
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct WorksheetDoc {
    pub schema_version: String,
    pub title: String,
    pub author: String,
    pub description: String,
    pub page_settings: PageSettings,
    pub regions: Vec<Region>,
    pub metadata: BTreeMap<String, JsonValue>,
}

impl Default for WorksheetDoc {
    fn default() -> Self {
        Self {
            schema_version: "1.0".to_owned(),
            title: "Untitled Engineering Calculation".to_owned(),
            author: String::new(),
            description: String::new(),
            page_settings: PageSettings::default(),
            regions: Vec::new(),
            metadata: BTreeMap::new(),
        }
    }
}

impl WorksheetDoc {
    /// Return regions sorted in Mathcad evaluation order: `(page, round(y, 2), round(x, 2), id)`.
    pub fn sorted_region_indices(&self) -> Vec<usize> {
        let mut indices: Vec<usize> = (0..self.regions.len()).collect();
        indices.sort_by(|&a, &b| {
            let ra = &self.regions[a];
            let rb = &self.regions[b];
            let ya = (ra.y * 100.0).round() as i64;
            let yb = (rb.y * 100.0).round() as i64;
            let xa = (ra.x * 100.0).round() as i64;
            let xb = (rb.x * 100.0).round() as i64;
            (ra.page, ya, xa, &ra.id).cmp(&(rb.page, yb, xb, &rb.id))
        });
        indices
    }

    pub fn from_json(s: &str) -> Result<Self, serde_json::Error> {
        serde_json::from_str(s)
    }

    pub fn to_json(&self) -> Result<String, serde_json::Error> {
        serde_json::to_string_pretty(self)
    }
}
