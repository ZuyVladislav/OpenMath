import type {
  BatchSummaryRow,
  BatchVariantItem,
  CadDoctorReport,
  CadExportResponse,
  CadImportResponse,
  CadInspectResponse,
  CadStlPreviewResponse,
  CadTemplateGenerateResponse,
  CadTemplateInfo,
  ExampleMeta,
  LintReport,
  ScaffoldTemplateInfo,
  SignWorksheetResponse,
  VerifyReport,
  Worksheet,
  WorksheetDiffReport,
} from "./types";

function resolveApiBase(): string {
  const envBase = import.meta.env.VITE_API_BASE as string | undefined;
  if (envBase) return envBase;
  if (typeof window !== "undefined") {
    const proto = window.location.protocol;
    const host = window.location.hostname;
    if (proto === "tauri:" || host === "tauri.localhost") {
      return "http://127.0.0.1:8000";
    }
  }
  return "";
}

const API_BASE = resolveApiBase();

async function handleJson<T>(res: Response): Promise<T> {
  if (!res.ok) {
    const text = await res.text();
    throw new Error(text || `HTTP ${res.status}`);
  }
  return (await res.json()) as T;
}

export async function evaluateWorksheet(ws: Worksheet, signal?: AbortSignal): Promise<Worksheet> {
  const res = await fetch(`${API_BASE}/api/evaluate`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(ws),
    signal,
  });
  return handleJson<Worksheet>(res);
}

export async function listExamples(): Promise<ExampleMeta[]> {
  const res = await fetch(`${API_BASE}/api/examples`);
  return handleJson<ExampleMeta[]>(res);
}

export async function loadExample(id: string): Promise<Worksheet> {
  const res = await fetch(`${API_BASE}/api/examples/${encodeURIComponent(id)}`);
  return handleJson<Worksheet>(res);
}

export async function fetchInitialFile(): Promise<{
  has_file: boolean;
  filename?: string;
  worksheet?: Worksheet | null;
}> {
  const res = await fetch(`${API_BASE}/api/initial-file`);
  return handleJson(res);
}

export async function importMcdxFile(file: File): Promise<Worksheet> {
  const fd = new FormData();
  fd.append("file", file);
  const res = await fetch(`${API_BASE}/api/import/mcdx`, {
    method: "POST",
    body: fd,
  });
  return handleJson<Worksheet>(res);
}

export async function importIpynbFile(file: File): Promise<Worksheet> {
  const fd = new FormData();
  fd.append("file", file);
  const res = await fetch(`${API_BASE}/api/import/ipynb`, {
    method: "POST",
    body: fd,
  });
  return handleJson<Worksheet>(res);
}

export async function fetchScaffoldTemplates(): Promise<ScaffoldTemplateInfo[]> {
  const res = await fetch(`${API_BASE}/api/scaffold/templates`);
  return handleJson<ScaffoldTemplateInfo[]>(res);
}

export async function createScaffoldSheet(payload: {
  template: string;
  title?: string;
  author?: string;
  organization?: string;
  document_code?: string;
}): Promise<Worksheet> {
  const res = await fetch(`${API_BASE}/api/scaffold/create`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  return handleJson<Worksheet>(res);
}

export async function importTableFile(file: File): Promise<{
  table_name: string;
  headers: string[];
  rows: string[][];
  column_units: string[];
}> {
  const fd = new FormData();
  fd.append("file", file);
  const res = await fetch(`${API_BASE}/api/import/table`, {
    method: "POST",
    body: fd,
  });
  return handleJson(res);
}

export async function fetchPdfBlob(ws: Worksheet, signal?: AbortSignal): Promise<Blob> {
  const res = await fetch(`${API_BASE}/api/export/pdf`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(ws),
    signal,
  });
  if (!res.ok) {
    throw new Error(await res.text());
  }
  return await res.blob();
}

export async function diffWorksheetsApi(
  oldWorksheet: Worksheet,
  newWorksheet: Worksheet,
  includeUnchanged = false
): Promise<WorksheetDiffReport> {
  const res = await fetch(`${API_BASE}/api/diff`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      old_worksheet: oldWorksheet,
      new_worksheet: newWorksheet,
      include_unchanged: includeUnchanged,
      format: "json",
    }),
  });
  return handleJson<WorksheetDiffReport>(res);
}

export async function downloadDiffReport(
  oldWorksheet: Worksheet,
  newWorksheet: Worksheet,
  format: "html" | "md",
  includeUnchanged = false
): Promise<void> {
  const res = await fetch(`${API_BASE}/api/diff`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      old_worksheet: oldWorksheet,
      new_worksheet: newWorksheet,
      include_unchanged: includeUnchanged,
      format,
    }),
  });
  if (!res.ok) {
    throw new Error(await res.text());
  }
  const blob = await res.blob();
  const baseName = (newWorksheet.title || "OpenMath")
    .replace(/[\\/:*?"<>|_]+/g, " ")
    .replace(/\s+/g, " ")
    .trim()
    .slice(0, 22);
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `${baseName || "OpenMath"} Diff.${format}`;
  a.click();
  URL.revokeObjectURL(url);
}

export async function signWorksheetApi(
  worksheet: Worksheet,
  author: string,
  role: string,
  comment = ""
): Promise<SignWorksheetResponse> {
  const res = await fetch(`${API_BASE}/api/sign`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ worksheet, author, role, comment }),
  });
  return handleJson<SignWorksheetResponse>(res);
}

export async function verifyWorksheetApi(
  worksheet: Worksheet,
  strict = false
): Promise<VerifyReport> {
  const res = await fetch(`${API_BASE}/api/verify`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ worksheet, strict }),
  });
  return handleJson<VerifyReport>(res);
}

export type ExportFormat = "mcdx" | "pdf" | "docx" | "xlsx" | "latex" | "markdown" | "html";

const EXPORT_EXT: Record<ExportFormat, string> = {
  mcdx: "mcdx",
  pdf: "pdf",
  docx: "docx",
  xlsx: "xlsx",
  latex: "tex",
  markdown: "md",
  html: "html",
};

export async function downloadExport(ws: Worksheet, format: ExportFormat): Promise<void> {
  const res = await fetch(`${API_BASE}/api/export/${format}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(ws),
  });
  if (!res.ok) {
    throw new Error(await res.text());
  }
  const blob = await res.blob();
  const baseName = (ws.title || "OpenMath Sheet")
    .replace(/[\\/:*?"<>|_]+/g, " ")
    .replace(/\s+/g, " ")
    .trim()
    .slice(0, 28);
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `${baseName || "OpenMath"}.${EXPORT_EXT[format]}`;
  a.click();
  URL.revokeObjectURL(url);
}

export async function previewBatch(
  worksheet: Worksheet,
  variants: BatchVariantItem[],
  outputs?: string[]
): Promise<BatchSummaryRow[]> {
  const res = await fetch(`${API_BASE}/api/batch/preview`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ worksheet, variants, outputs: outputs?.length ? outputs : null, formats: [] }),
  });
  return handleJson<BatchSummaryRow[]>(res);
}

export async function downloadBatchZip(
  worksheet: Worksheet,
  variants: BatchVariantItem[],
  formats: string[],
  outputs?: string[]
): Promise<void> {
  const res = await fetch(`${API_BASE}/api/batch/zip`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ worksheet, variants, outputs: outputs?.length ? outputs : null, formats }),
  });
  if (!res.ok) {
    throw new Error(await res.text());
  }
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = "OpenMath Batch.zip";
  a.click();
  URL.revokeObjectURL(url);
}

export async function inspectCadFile(file: File): Promise<CadInspectResponse> {
  const fd = new FormData();
  fd.append("file", file);
  const res = await fetch(`${API_BASE}/api/cad/inspect`, {
    method: "POST",
    body: fd,
  });
  return handleJson<CadInspectResponse>(res);
}

export async function exportWorksheetToCad(payload: {
  worksheet: Worksheet;
  fcstd_base64?: string | null;
  filename?: string;
  role?: "output" | "input" | "all";
  emit_macro?: boolean;
}): Promise<CadExportResponse> {
  const res = await fetch(`${API_BASE}/api/cad/export`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  return handleJson<CadExportResponse>(res);
}

export async function importCadToWorksheet(payload: {
  worksheet: Worksheet;
  fcstd_base64?: string | null;
  manifest?: Record<string, unknown> | null;
  filename?: string;
  only_inputs?: boolean;
  recalculate?: boolean;
}): Promise<CadImportResponse> {
  const res = await fetch(`${API_BASE}/api/cad/import`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  return handleJson<CadImportResponse>(res);
}

export async function lintWorksheetApi(ws: Worksheet, strict = false): Promise<LintReport> {
  const res = await fetch(`${API_BASE}/api/lint?strict=${strict ? "true" : "false"}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(ws),
  });
  return handleJson<LintReport>(res);
}

export async function fetchCadDoctor(): Promise<CadDoctorReport> {
  const res = await fetch(`${API_BASE}/api/cad/doctor`);
  return handleJson<CadDoctorReport>(res);
}

export async function fetchCadTemplates(): Promise<CadTemplateInfo[]> {
  const res = await fetch(`${API_BASE}/api/cad/templates`);
  const data = await handleJson<{ templates: CadTemplateInfo[] }>(res);
  return data.templates || [];
}

export async function generateCadTemplate(
  kind: string,
  overrides: Record<string, unknown>,
  emitMacro = true
): Promise<CadTemplateGenerateResponse> {
  const res = await fetch(`${API_BASE}/api/cad/templates/${encodeURIComponent(kind)}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      container: "both",
      overrides: Object.keys(overrides).length > 0 ? overrides : null,
      emit_macro: emitMacro,
      response_format: "json",
    }),
  });
  return handleJson<CadTemplateGenerateResponse>(res);
}

export async function downloadCadDxf(payload: {
  kind: "ibeam" | "channel" | "angle" | "flange" | "pipe" | "box";
  profile?: string | null;
  params?: Record<string, number> | null;
}): Promise<string> {
  const res = await fetch(`${API_BASE}/api/cad/dxf`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      kind: payload.kind,
      profile: payload.profile || null,
      params: payload.params && Object.keys(payload.params).length > 0 ? payload.params : null,
      include_axes: true,
      include_label: true,
      response_format: "dxf",
    }),
  });
  if (!res.ok) {
    throw new Error(await res.text());
  }
  const blob = await res.blob();
  const fname = `OpenMath ${payload.kind}.dxf`;
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = fname;
  a.click();
  URL.revokeObjectURL(url);
  return fname;
}

export async function downloadCadOpenScad(
  worksheet: Worksheet,
  template: "generic" | "shaft" | "flange" | "ibeam" | "plate" = "generic"
): Promise<string> {
  const res = await fetch(`${API_BASE}/api/cad/openscad`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      worksheet,
      template,
      role: "all",
      response_format: "scad",
    }),
  });
  if (!res.ok) {
    throw new Error(await res.text());
  }
  const blob = await res.blob();
  const fname = `OpenMath ${template}.scad`;
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = fname;
  a.click();
  URL.revokeObjectURL(url);
  return fname;
}

export async function fetchCadStlPreview(
  kind: "shaft" | "ibeam" | "flange" | "plate",
  worksheet: Worksheet
): Promise<CadStlPreviewResponse> {
  const res = await fetch(`${API_BASE}/api/cad/stl`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      kind,
      worksheet,
      binary: true,
      segments: 28,
      response_format: "json",
    }),
  });
  return handleJson<CadStlPreviewResponse>(res);
}

export async function downloadCadTable(
  worksheet: Worksheet,
  format: "solidworks" | "inventor" | "tflex",
  fileFormat: "txt" | "xlsx" | "xml" | "auto" = "auto"
): Promise<string> {
  const res = await fetch(`${API_BASE}/api/cad/table`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      worksheet,
      format,
      file_format: fileFormat,
      role: "all",
      response_format: "file",
    }),
  });
  if (!res.ok) {
    throw new Error(await res.text());
  }
  const blob = await res.blob();
  const ext =
    fileFormat !== "auto"
      ? fileFormat
      : format === "inventor"
        ? "xml"
        : "txt";
  const fname = `OpenMath ${format}.${ext}`;
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = fname;
  a.click();
  URL.revokeObjectURL(url);
  return fname;
}
