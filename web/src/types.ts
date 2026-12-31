export interface GostStamp {
  document_code: string;
  title: string;
  organization: string;
  author: string;
  checker: string;
  sheet_number: number;
  sheets_total: number;
}

export interface PageSettings {
  paper_size: "A4" | "Letter";
  orientation: "portrait" | "landscape";
  width_mm: number;
  height_mm: number;
  margin_top_mm: number;
  margin_bottom_mm: number;
  margin_left_mm: number;
  margin_right_mm: number;
  show_grid: boolean;
  grid_step_mm: number;
  gost_frame: boolean;
  gost_stamp: GostStamp;
  precision: number;
  number_format?: "general" | "fixed" | "scientific" | "engineering";
  origin?: number;
  header_text?: string;
  footer_text?: string;
  header_date?: string;
  show_page_numbers?: boolean;
  include_title_page?: boolean;
}

export interface EvalResult {
  ok: boolean;
  value?: unknown;
  display_value: string;
  unit: string;
  latex: string;
  substitution_latex: string;
  symbolic_latex: string;
  error?: string | null;
  plot_svg?: string | null;
  plot_series?: Array<{
    label: string;
    x: number[];
    y: number[];
    axis?: "y1" | "y2";
    x_unit?: string;
    y_unit?: string;
  }> | null;
  plot_grid?: {
    type: "contour" | "surface3d" | "quiver" | "polar" | "histogram" | "boxplot" | "truss2d" | "tornado";
    x?: number[];
    y?: number[];
    z?: Array<Array<number | null>>;
    u?: Array<Array<number | null>>;
    v?: Array<Array<number | null>>;
    mag?: Array<Array<number | null>>;
    curves?: Array<{ label: string; theta_rad: number[]; r: number[] }>;
    edges?: number[];
    counts?: number[];
    mean?: number;
    std?: number;
    n?: number;
    bins?: number;
    nodes?: number[][];
    elements?: number[][];
    disp?: number[][];
    forces_kn?: number[];
    supports?: number[][];
    scale?: number;
    max_disp_mm?: number;
    max_force_kn?: number;
    base?: number;
    items?: Array<{ name: string; low: number; high: number; swing: number; impact_pct: number }>;
    unit?: string;
    r_max?: number;
    r_unit?: string;
    r_label?: string;
    angle_unit?: "rad" | "deg";
    x_unit?: string;
    y_unit?: string;
    z_unit?: string;
    v_unit?: string;
    v_label?: string;
    x_label?: string;
    y_label?: string;
    u_expr?: string;
    v_expr?: string;
    z_min?: number;
    z_max?: number;
    mag_min?: number;
    mag_max?: number;
  } | null;
  stdout?: string | null;
  solved_variables?: Record<string, { value: number; display: string; unit: string }> | null;
}

export type RegionKind = "math" | "text" | "table" | "plot" | "solve" | "program" | "area" | "control";

export interface Region {
  id: string;
  kind: RegionKind;
  page: number;
  x: number;
  y: number;
  width: number;
  height?: number | null;

  expression: string;
  latex: string;
  operator: "define" | "eval" | "define_eval" | "symbolic";
  result_unit: string;
  alias?: string | null;
  alias_role?: "input" | "output" | null;
  show_substitution: boolean;

  text: string;
  text_style: "title" | "heading" | "body" | "note";

  table_name: string;
  headers: string[];
  rows: Array<Array<string | number>>;
  column_units: string[];
  excel_xlsx_b64?: string;
  excel_inputs?: Array<{ sheet?: string; cell?: string; expr?: string; unit?: string }>;
  excel_outputs?: Array<{ name?: string; sheet?: string; cell_range?: string; unit?: string }>;

  plot_type?: "xy" | "contour" | "surface3d" | "quiver" | "polar" | "histogram" | "boxplot" | "truss2d" | "truss3d" | "tornado" | "mesh2d";
  plot_title: string;
  plot_exprs: string[];
  plot_secondary_exprs?: string[];
  plot_series_styles?: Array<{ label?: string; color?: string; dash?: string; width?: number; marker?: string }>;
  plot_markers?: string[];
  annotate_extrema?: boolean;
  project_contours?: boolean;
  plot_var: string;
  plot_var_y?: string;
  x_min: string;
  x_max: string;
  y_min?: string;
  y_max?: string;
  x_unit: string;
  y_unit: string;
  y2_unit?: string;
  z_unit?: string;
  x_label: string;
  y_label: string;
  y2_label?: string;
  z_label?: string;
  samples: number;
  log_x?: boolean;
  log_y?: boolean;
  azimuth?: number;
  elevation?: number;

  area_title?: string;
  area_collapsed?: boolean;
  area_height_mm?: number;
  area_hide_on_export?: boolean;
  area_locked?: boolean;
  area_encrypted_payload?: string;
  area_kdf_salt?: string;
  area_kdf_iterations?: number;
  area_protected_count?: number;

  control_type?: "slider" | "checkbox" | "combobox" | "button" | "textbox";
  control_var?: string;
  control_label?: string;
  control_value?: string | number | boolean;
  control_unit?: string;
  control_min?: number;
  control_max?: number;
  control_step?: number;
  control_options?: string[];
  control_script?: string;

  solve_mode: "find" | "minimize" | "maximize" | "minerr" | "odesolve" | "pdesolve";
  solve_target?: string;
  solve_func_name?: string;
  solve_func_params?: string[];
  guesses: Record<string, string>;
  constraints: string[];
  objective: string;
  targets: string[];
  target_units: Record<string, string>;

  program_lang: "mathcad" | "python";
  program_target: string;
  program_code: string;
  program_result_unit: string;

  result?: EvalResult | null;
}

export interface Worksheet {
  schema_version: string;
  title: string;
  author: string;
  description: string;
  page_settings: PageSettings;
  regions: Region[];
  metadata: Record<string, unknown>;
}

export interface ExampleMeta {
  id: string;
  title: string;
  description: string;
}

export interface BatchVariantItem {
  name: string;
  inputs: Record<string, unknown>;
}

export interface BatchSummaryRow {
  variant: string;
  inputs: Record<string, unknown>;
  outputs: Record<string, { value: unknown; display: string; unit: string; ok: boolean; error?: string | null }>;
}

export interface CadParameter {
  name: string;
  value: number;
  unit: string;
  comment?: string;
  expression?: string | null;
  source?: string | null;
}

export interface CadInspectResponse {
  backend: string;
  diagnostics: Record<string, unknown>;
  parameters: CadParameter[];
}

export interface CadSyncReport {
  backend: string;
  direction: string;
  target: string;
  updated: Record<string, unknown>;
  skipped: string[];
  rebuilt?: boolean;
  saved?: boolean;
  macro_path?: string | null;
}

export interface CadExportResponse {
  report: CadSyncReport;
  fcstd_base64?: string;
  macro_text?: string;
  manifest?: Record<string, unknown>;
}

export interface CadImportResponse {
  worksheet: Worksheet;
  report: CadSyncReport;
}

export interface LintIssue {
  code: string;
  severity: "error" | "warning" | "info";
  region_id: string;
  page: number;
  message: string;
  suggestion: string;
}

export interface LintReport {
  source: string;
  title: string;
  ok: boolean;
  error_count: number;
  warning_count: number;
  info_count: number;
  region_count: number;
  issues: LintIssue[];
}

export interface CadDoctorReport {
  status: string;
  platform?: Record<string, unknown>;
  pint?: { ok?: boolean; version?: string };
  lxml?: { available?: boolean; version?: string };
  pywin32?: { available?: boolean; applicable?: boolean };
  kompas3d?: { available?: boolean; note?: string };
  freecad?: {
    archive_engine_available?: boolean;
    native_freecad_available?: boolean;
    freecadcmd_available?: boolean;
  };
  recommendations?: string[];
}

export interface CadTemplateInfo {
  kind: string;
  title: string;
  standard: string;
  description: string;
  parameters: CadParameter[];
}

export interface CadTemplateGenerateResponse {
  kind: string;
  title: string;
  standard: string;
  container: string;
  parameters_written: number;
  fcstd_base64: string;
  macro_text?: string;
}

export type DiffStatus =
  | "unchanged"
  | "value_changed"
  | "formula_changed"
  | "unit_changed"
  | "added"
  | "removed"
  | "error_introduced"
  | "error_fixed";

export interface RegionDiffItem {
  key: string;
  label: string;
  region_id_old: string;
  region_id_new: string;
  kind: string;
  alias: string;
  status: DiffStatus;
  old_expression: string;
  new_expression: string;
  old_value?: unknown;
  new_value?: unknown;
  old_display: string;
  new_display: string;
  old_unit: string;
  new_unit: string;
  delta_abs?: number | null;
  delta_pct?: number | null;
  old_error?: string | null;
  new_error?: string | null;
}

export interface WorksheetDiffReport {
  old_title: string;
  new_title: string;
  old_source: string;
  new_source: string;
  total_items: number;
  changed_count: number;
  summary: Record<string, number>;
  items: RegionDiffItem[];
}

export interface SignoffStamp {
  schema_version: string;
  algorithm: string;
  author: string;
  role: string;
  comment: string;
  signed_at_utc: string;
  source_file: string;
  formulas_sha256: string;
  inputs_sha256: string;
  results_sha256: string;
  combined_sha256: string;
}

export interface VerifyReport {
  ok: boolean;
  source: string;
  stamp_source: string;
  stamp?: SignoffStamp | null;
  formulas_match: boolean;
  inputs_match: boolean;
  results_match: boolean;
  recalculation_match: boolean;
  combined_match: boolean;
  issues: string[];
  computed_hashes: Record<string, string>;
}

export interface SignWorksheetResponse {
  worksheet: Worksheet;
  signoff: SignoffStamp;
}

export interface CadStlPreviewResponse {
  kind: string;
  triangle_count?: number;
  triangles?: number;
  volume_mm3: number;
  volume_cm3?: number;
  is_watertight?: boolean;
  watertight?: boolean;
  binary?: boolean;
  stl_base64: string;
}

export interface ScaffoldTemplateInfo {
  name: string;
  title: string;
  description: string;
  extra_files: string[];
}

export interface DesignCheckItem {
  id: string;
  label: string;
  expression: string;
  kind: "inequality" | "verdict" | "utilization" | "safety_factor";
  status: "PASS" | "FAIL";
  value?: unknown;
  display_value: string;
  unit: string;
  utilization_pct?: number | null;
  margin?: number | null;
  message: string;
}

export interface DesignChecksReport {
  title: string;
  total_checks: number;
  passed: number;
  failed: number;
  ok: boolean;
  max_utilization_pct?: number | null;
  checks: DesignCheckItem[];
}

export interface UnitConvertResult {
  ok: boolean;
  input_expr: string;
  input_value: number;
  input_unit: string;
  target_unit: string;
  value: number;
  display_value: string;
  unit: string;
  latex: string;
  dimensionality: string;
}

export interface UnitCatalogCategory {
  category: string;
  units: string[];
}

export interface OptimizeVarSpec {
  name: string;
  low: number;
  high: number;
  initial?: number | null;
  unit?: string;
}

export interface OptimizeConstraintSpec {
  expr: string;
}

export interface OptimizeRequestPayload {
  worksheet: Worksheet;
  objective: string;
  sense: "minimize" | "maximize";
  variables: OptimizeVarSpec[];
  constraints: OptimizeConstraintSpec[];
  method?: "auto" | "slsqp" | "nelder-mead" | "differential_evolution";
  max_iter?: number;
  seed?: number;
}

export interface OptimizeIterationPoint {
  step: number;
  vars: Record<string, number>;
  objective: number;
  feasible: boolean;
}

export interface OptimizeConstraintResult {
  expr: string;
  lhs_value?: number | null;
  rhs_value?: number | null;
  margin?: number | null;
  satisfied: boolean;
}

export interface OptimizeResult {
  ok: boolean;
  feasible: boolean;
  sense: "minimize" | "maximize";
  objective_name: string;
  objective_unit: string;
  initial_objective?: number | null;
  optimal_objective?: number | null;
  improvement_pct?: number | null;
  optimal_vars: Record<string, number>;
  var_units: Record<string, string>;
  constraints: OptimizeConstraintResult[];
  iterations: number;
  evaluations: number;
  history: OptimizeIterationPoint[];
  message: string;
  optimized_worksheet?: Worksheet | null;
}

export interface DoctorReport {
  ok: boolean;
  openmath_version?: string;
  version?: string;
  python_version?: string;
  os?: string;
  packages?: Record<string, string | boolean | null>;
  cad_bridges?: Record<string, boolean | string>;
  cad_backends?: Record<string, boolean | string>;
  web_dist_ready?: boolean;
  examples_count?: number;
  project_config_found?: boolean;
  plugins_count?: number;
  plugins?: string[];
  engine_selftest_ok?: boolean;
  engine_selftest_ms?: number;
  checks?: Array<{ name: string; ok: boolean; detail: string }>;
  fallback?: boolean;
}

export interface AuditFinding {
  category: "math" | "checks" | "layout" | "documentation" | "gost";
  severity: "error" | "warning" | "info";
  code: string;
  message: string;
  region_id?: string | null;
}

export interface AuditReport {
  ok: boolean;
  title: string;
  score: number;
  grade: "A" | "B" | "C" | "D";
  regions_total: number;
  math_errors: number;
  lint_warnings: number;
  checks_total: number;
  checks_passed: number;
  checks_failed: number;
  has_text_notes: boolean;
  has_visuals: boolean;
  gost_ready: boolean;
  findings: AuditFinding[];
  recommendations: string[];
  fallback?: boolean;
}

export interface VerificationCaseResult {
  id: string;
  domain: string;
  title: string;
  reference_source: string;
  unit: string;
  expected: number;
  computed: number;
  rel_error_pct: number;
  tolerance_pct: number;
  passed: boolean;
}

export interface VerificationBookReport {
  ok: boolean;
  openmath_version: string;
  python_version: string;
  total_cases: number;
  passed_cases: number;
  failed_cases: number;
  max_rel_error_pct: number;
  elapsed_ms: number;
  cases: VerificationCaseResult[];
  fallback?: boolean;
}
