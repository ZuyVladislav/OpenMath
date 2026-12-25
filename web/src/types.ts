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
  origin?: number;
  header_text?: string;
  footer_text?: string;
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
  plot_series?: Array<{ label: string; x: number[]; y: number[] }> | null;
  stdout?: string | null;
  solved_variables?: Record<string, { value: number; display: string; unit: string }> | null;
}

export type RegionKind = "math" | "text" | "table" | "plot" | "solve" | "program";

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

  plot_title: string;
  plot_exprs: string[];
  plot_var: string;
  x_min: string;
  x_max: string;
  x_unit: string;
  y_unit: string;
  x_label: string;
  y_label: string;
  samples: number;
  log_x?: boolean;
  log_y?: boolean;

  solve_mode: "find" | "minimize" | "maximize";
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
