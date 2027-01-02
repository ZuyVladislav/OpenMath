import type {
  AuditFinding,
  AuditReport,
  BatchSummaryRow,
  BatchVariantItem,
  CadDoctorReport,
  CadExportResponse,
  CadImportResponse,
  CadInspectResponse,
  CadStlPreviewResponse,
  CadTemplateGenerateResponse,
  CadTemplateInfo,
  DesignCheckItem,
  DesignChecksReport,
  DoctorReport,
  ExampleMeta,
  LintReport,
  OptimizeRequestPayload,
  OptimizeResult,
  ScaffoldTemplateInfo,
  SignWorksheetResponse,
  UnitCatalogCategory,
  UnitConvertResult,
  VerificationBookReport,
  VerificationCaseResult,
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
const AUTH_STORAGE_KEY = "openmath_api_token";
let memoryAuthToken: string | null = null;

export function setApiAuthToken(token: string | null): void {
  const clean = (token || "").trim();
  memoryAuthToken = clean || null;
  if (typeof window !== "undefined") {
    try {
      if (clean) {
        window.sessionStorage.setItem(AUTH_STORAGE_KEY, clean);
      } else {
        window.sessionStorage.removeItem(AUTH_STORAGE_KEY);
      }
    } catch {
      // ignore storage restrictions
    }
  }
}

export function getApiAuthToken(): string {
  if (memoryAuthToken) return memoryAuthToken;
  if (typeof window !== "undefined") {
    const winToken = (window as unknown as { __OPENMATH_API_TOKEN__?: string }).__OPENMATH_API_TOKEN__;
    if (typeof winToken === "string" && winToken.trim()) {
      return winToken.trim();
    }
    try {
      const urlTok = new URLSearchParams(window.location.search).get("token")?.trim();
      if (urlTok) {
        memoryAuthToken = urlTok;
        try {
          window.sessionStorage.setItem(AUTH_STORAGE_KEY, urlTok);
        } catch {
          // ignore storage restrictions
        }
        return urlTok;
      }
      const sessTok = window.sessionStorage.getItem(AUTH_STORAGE_KEY)?.trim();
      if (sessTok) return sessTok;
      const locTok = window.localStorage.getItem(AUTH_STORAGE_KEY)?.trim();
      if (locTok) return locTok;
    } catch {
      // ignore storage/URL errors
    }
  }
  const envTok = (import.meta.env.VITE_OPENMATH_API_TOKEN as string | undefined)?.trim();
  return envTok || "";
}

export function withAuthHeaders(headers?: HeadersInit): Headers {
  const out = new Headers(headers);
  const token = getApiAuthToken();
  if (token) {
    if (!out.has("Authorization")) {
      out.set("Authorization", `Bearer ${token}`);
    }
    if (!out.has("X-OpenMath-Token")) {
      out.set("X-OpenMath-Token", token);
    }
  }
  return out;
}

async function apiFetch(input: RequestInfo | URL, init?: RequestInit): Promise<Response> {
  const headers = withAuthHeaders(init?.headers);
  return fetch(input, { ...init, headers });
}

async function handleJson<T>(res: Response): Promise<T> {
  if (!res.ok) {
    const text = await res.text();
    throw new Error(text || `HTTP ${res.status}`);
  }
  return (await res.json()) as T;
}

export async function evaluateWorksheet(ws: Worksheet, signal?: AbortSignal): Promise<Worksheet> {
  const res = await apiFetch(`${API_BASE}/api/evaluate`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(ws),
    signal,
  });
  return handleJson<Worksheet>(res);
}

export async function lockWorksheetArea(
  worksheet: Worksheet,
  areaId: string,
  password: string,
  hideOnExport = true,
): Promise<Worksheet> {
  const res = await apiFetch(`${API_BASE}/api/area/lock`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      worksheet,
      area_id: areaId,
      password,
      hide_on_export: hideOnExport,
    }),
  });
  return handleJson<Worksheet>(res);
}

export async function unlockWorksheetArea(
  worksheet: Worksheet,
  areaId: string,
  password: string,
): Promise<Worksheet> {
  const res = await apiFetch(`${API_BASE}/api/area/unlock`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      worksheet,
      area_id: areaId,
      password,
    }),
  });
  return handleJson<Worksheet>(res);
}

export function getLiveSessionWsUrl(sessionId: string): string {
  const encoded = encodeURIComponent(sessionId);
  const token = getApiAuthToken();
  const qs = token ? `?token=${encodeURIComponent(token)}` : "";
  if (API_BASE) {
    return `${API_BASE.replace(/^http/i, "ws")}/api/sessions/${encoded}/ws${qs}`;
  }
  const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
  return `${proto}//${window.location.host}/api/sessions/${encoded}/ws${qs}`;
}

export function getLiveSessionSseUrl(sessionId: string): string {
  const token = getApiAuthToken();
  const qs = token ? `?token=${encodeURIComponent(token)}` : "";
  return `${API_BASE}/api/sessions/${encodeURIComponent(sessionId)}/events${qs}`;
}

export interface LiveSessionPushResult {
  ok: boolean;
  conflict: boolean;
  version?: number;
  stale?: boolean;
  worksheet?: Worksheet;
}

export async function pushLiveSessionWorksheet(
  sessionId: string,
  worksheet: Worksheet,
  expectedVersion?: number,
  evaluate = false,
): Promise<LiveSessionPushResult> {
  const res = await apiFetch(`${API_BASE}/api/sessions/${encodeURIComponent(sessionId)}/worksheet`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      worksheet,
      evaluate,
      ...(typeof expectedVersion === "number" ? { expected_version: expectedVersion } : {}),
    }),
  });
  if (res.status === 409) {
    return { ok: false, conflict: true };
  }
  if (!res.ok) {
    return { ok: false, conflict: false };
  }
  const snap = (await res.json()) as { version?: number; stale?: boolean; worksheet?: Worksheet };
  return { ok: true, conflict: false, version: snap.version, stale: snap.stale, worksheet: snap.worksheet };
}

export async function triggerWorksheetControl(
  worksheet: Worksheet,
  regionId: string,
  action: "change" | "click" | "reset" = "change",
  value?: string | number | boolean,
  signal?: AbortSignal,
): Promise<Worksheet> {
  const res = await apiFetch(`${API_BASE}/api/controls/trigger`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      worksheet,
      region_id: regionId,
      action,
      value,
    }),
    signal,
  });
  return handleJson<Worksheet>(res);
}

export async function exportExcelComponentXlsx(
  rows: Array<Array<string | number>>,
  headers: string[] = [],
  sheetName = "Sheet1",
): Promise<Blob> {
  const res = await apiFetch(`${API_BASE}/api/excel-component/export-xlsx`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ rows, headers, sheet_name: sheetName, include_headers_row: false }),
  });
  if (!res.ok) {
    throw new Error((await res.text()) || `HTTP ${res.status}`);
  }
  return await res.blob();
}

export async function importExcelComponentXlsx(file: File): Promise<{
  sheet_name: string;
  rows: string[][];
  headers: string[];
  formula_count: number;
  filename: string;
  excel_xlsx_b64: string;
}> {
  const fd = new FormData();
  fd.append("file", file);
  const res = await apiFetch(`${API_BASE}/api/excel-component/import-xlsx`, {
    method: "POST",
    body: fd,
  });
  return handleJson(res);
}

export async function listExamples(): Promise<ExampleMeta[]> {
  const res = await apiFetch(`${API_BASE}/api/examples`);
  return handleJson<ExampleMeta[]>(res);
}

export async function loadExample(id: string): Promise<Worksheet> {
  const res = await apiFetch(`${API_BASE}/api/examples/${encodeURIComponent(id)}`);
  return handleJson<Worksheet>(res);
}

export async function fetchInitialFile(): Promise<{
  has_file: boolean;
  filename?: string;
  worksheet?: Worksheet | null;
}> {
  const res = await apiFetch(`${API_BASE}/api/initial-file`);
  return handleJson(res);
}

export async function fetchServerVersion(): Promise<string | null> {
  try {
    const res = await apiFetch(`${API_BASE}/api/health`);
    if (!res.ok) return null;
    const data = (await res.json()) as { version?: string };
    return data.version || null;
  } catch {
    return null;
  }
}

export async function importMcdxFile(file: File): Promise<Worksheet> {
  const fd = new FormData();
  fd.append("file", file);
  const res = await apiFetch(`${API_BASE}/api/import/mcdx`, {
    method: "POST",
    body: fd,
  });
  return handleJson<Worksheet>(res);
}

export async function importXmcdFile(file: File): Promise<Worksheet> {
  const fd = new FormData();
  fd.append("file", file);
  const res = await apiFetch(`${API_BASE}/api/import/xmcd`, {
    method: "POST",
    body: fd,
  });
  return handleJson<Worksheet>(res);
}

export async function importIpynbFile(file: File): Promise<Worksheet> {
  const fd = new FormData();
  fd.append("file", file);
  const res = await apiFetch(`${API_BASE}/api/import/ipynb`, {
    method: "POST",
    body: fd,
  });
  return handleJson<Worksheet>(res);
}

export async function fetchScaffoldTemplates(): Promise<ScaffoldTemplateInfo[]> {
  try {
    const res = await apiFetch(`${API_BASE}/api/scaffold/templates`);
    if (res.ok) {
      return (await res.json()) as ScaffoldTemplateInfo[];
    }
  } catch {
    // fallback below
  }
  const res2 = await apiFetch(`${API_BASE}/api/templates`);
  return handleJson<ScaffoldTemplateInfo[]>(res2);
}

export async function createScaffoldSheet(payload: {
  template: string;
  title?: string;
  author?: string;
  organization?: string;
  document_code?: string;
}): Promise<Worksheet> {
  const res = await apiFetch(`${API_BASE}/api/scaffold/create`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (res.ok || payload.template === "blank") {
    return handleJson<Worksheet>(res);
  }
  const res2 = await apiFetch(`${API_BASE}/api/templates/${encodeURIComponent(payload.template)}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  return handleJson<Worksheet>(res2);
}

export async function importTableFile(file: File): Promise<{
  table_name: string;
  headers: string[];
  rows: string[][];
  column_units: string[];
}> {
  const fd = new FormData();
  fd.append("file", file);
  const res = await apiFetch(`${API_BASE}/api/import/table`, {
    method: "POST",
    body: fd,
  });
  return handleJson(res);
}

export async function fetchPdfBlob(ws: Worksheet, signal?: AbortSignal): Promise<Blob> {
  const res = await apiFetch(`${API_BASE}/api/export/pdf`, {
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
  const res = await apiFetch(`${API_BASE}/api/diff`, {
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
  const res = await apiFetch(`${API_BASE}/api/diff`, {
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

export async function downloadDiffPdf(
  oldWorksheet: Worksheet,
  newWorksheet: Worksheet,
  includeUnchanged = false
): Promise<void> {
  const res = await apiFetch(`${API_BASE}/api/diff/pdf`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      old_worksheet: oldWorksheet,
      new_worksheet: newWorksheet,
      include_unchanged: includeUnchanged,
    }),
  });
  if (res.status === 404 || res.status === 405 || res.status === 501) {
    throw new Error(
      "Протокол сравнения PDF (/api/diff/pdf) будет доступен после обновления сервера (W43). Пока используйте ↓ HTML Diff или ↓ Markdown Diff."
    );
  }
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
  a.download = `${baseName || "OpenMath"} Diff.pdf`;
  a.click();
  URL.revokeObjectURL(url);
}

export async function signWorksheetApi(
  worksheet: Worksheet,
  author: string,
  role: string,
  comment = ""
): Promise<SignWorksheetResponse> {
  const res = await apiFetch(`${API_BASE}/api/sign`, {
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
  const res = await apiFetch(`${API_BASE}/api/verify`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ worksheet, strict }),
  });
  return handleJson<VerifyReport>(res);
}

export type ExportFormat =
  | "mcdx"
  | "pdf"
  | "docx"
  | "xlsx"
  | "latex"
  | "markdown"
  | "html"
  | "python"
  | "matlab"
  | "bom";

const EXPORT_EXT: Record<ExportFormat, string> = {
  mcdx: "mcdx",
  pdf: "pdf",
  docx: "docx",
  xlsx: "xlsx",
  latex: "tex",
  markdown: "md",
  html: "html",
  python: "py",
  matlab: "m",
  bom: "xlsx",
};

export async function downloadExport(ws: Worksheet, format: ExportFormat): Promise<void> {
  const res = await apiFetch(`${API_BASE}/api/export/${format}`, {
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

export async function downloadIpynb(ws: Worksheet): Promise<void> {
  const res = await apiFetch(`${API_BASE}/api/export/ipynb`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(ws),
  });
  if (res.status === 404 || res.status === 405 || res.status === 501) {
    throw new Error(
      "Экспорт в Jupyter Notebook (.ipynb) через /api/export/ipynb будет доступен после обновления сервера (W47)."
    );
  }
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
  a.download = `${baseName || "OpenMath"}.ipynb`;
  a.click();
  URL.revokeObjectURL(url);
}

export async function downloadLatexTemplate(
  ws: Worksheet,
  template: "article" | "gost" | "ieee"
): Promise<void> {
  const res = await apiFetch(`${API_BASE}/api/export/latex?template=${encodeURIComponent(template)}`, {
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
    .slice(0, 22);
  const suffix = template === "gost" ? " GOST" : template === "ieee" ? " IEEE" : "";
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `${baseName || "OpenMath"}${suffix}.tex`;
  a.click();
  URL.revokeObjectURL(url);
}

export async function downloadBomDocx(ws: Worksheet): Promise<void> {
  const res = await apiFetch(`${API_BASE}/api/export/bom?format=docx`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(ws),
  });
  if (res.status === 404 || res.status === 405 || res.status === 501) {
    throw new Error(
      "Экспорт спецификации BOM в Word (.docx) будет доступен после обновления сервера (W51)."
    );
  }
  if (!res.ok) {
    throw new Error(await res.text());
  }
  const blob = await res.blob();
  const baseName = (ws.title || "OpenMath Sheet")
    .replace(/[\\/:*?"<>|_]+/g, " ")
    .replace(/\s+/g, " ")
    .trim()
    .slice(0, 22);
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `${baseName || "OpenMath"} BOM.docx`;
  a.click();
  URL.revokeObjectURL(url);
}

export async function downloadSignedPdf(ws: Worksheet): Promise<void> {
  const res = await apiFetch(`${API_BASE}/api/export/pdf?signed=true`, {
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
    .slice(0, 20);
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `${baseName || "OpenMath"} SHA256.pdf`;
  a.click();
  URL.revokeObjectURL(url);
}

export async function previewBatch(
  worksheet: Worksheet,
  variants: BatchVariantItem[],
  outputs?: string[]
): Promise<BatchSummaryRow[]> {
  const res = await apiFetch(`${API_BASE}/api/batch/preview`, {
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
  const res = await apiFetch(`${API_BASE}/api/batch/zip`, {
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
  const res = await apiFetch(`${API_BASE}/api/cad/inspect`, {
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
  const res = await apiFetch(`${API_BASE}/api/cad/export`, {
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
  const res = await apiFetch(`${API_BASE}/api/cad/import`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  return handleJson<CadImportResponse>(res);
}

export async function lintWorksheetApi(ws: Worksheet, strict = false): Promise<LintReport> {
  const res = await apiFetch(`${API_BASE}/api/lint?strict=${strict ? "true" : "false"}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(ws),
  });
  return handleJson<LintReport>(res);
}

export async function fetchCadDoctor(): Promise<CadDoctorReport> {
  const res = await apiFetch(`${API_BASE}/api/cad/doctor`);
  return handleJson<CadDoctorReport>(res);
}

export async function fetchCadTemplates(): Promise<CadTemplateInfo[]> {
  const res = await apiFetch(`${API_BASE}/api/cad/templates`);
  const data = await handleJson<{ templates: CadTemplateInfo[] }>(res);
  return data.templates || [];
}

export async function generateCadTemplate(
  kind: string,
  overrides: Record<string, unknown>,
  emitMacro = true
): Promise<CadTemplateGenerateResponse> {
  const res = await apiFetch(`${API_BASE}/api/cad/templates/${encodeURIComponent(kind)}`, {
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

export type CadDxfKind =
  | "ibeam"
  | "channel"
  | "angle"
  | "flange"
  | "pipe"
  | "box"
  | "flange_drawing"
  | "beam_elevation";

export async function downloadCadDxf(payload: {
  kind: CadDxfKind;
  profile?: string | null;
  params?: Record<string, number> | null;
  include_gost_frame?: boolean;
}): Promise<string> {
  const res = await apiFetch(`${API_BASE}/api/cad/dxf`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      kind: payload.kind,
      profile: payload.profile || null,
      params: payload.params && Object.keys(payload.params).length > 0 ? payload.params : null,
      include_axes: true,
      include_label: true,
      include_gost_frame: Boolean(payload.include_gost_frame),
      response_format: "dxf",
    }),
  });
  if (
    !res.ok &&
    (payload.kind === "flange_drawing" || payload.kind === "beam_elevation") &&
    (res.status === 400 || res.status === 404 || res.status === 422)
  ) {
    throw new Error(
      `Чертёж DXF со слоями (${payload.kind}) будет доступен после обновления сервера (W48).`
    );
  }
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
  const res = await apiFetch(`${API_BASE}/api/cad/openscad`, {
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

export type CadStlKind =
  | "shaft"
  | "ibeam"
  | "flange"
  | "plate"
  | "spur_gear"
  | "pressure_vessel";

function buildClientFallbackStl(
  kind: "spur_gear" | "pressure_vessel",
  worksheet: Worksheet
): CadStlPreviewResponse {
  const numMap = new Map<string, number>();
  for (const r of worksheet.regions) {
    if (r.kind !== "math") continue;
    const lhs = (r.alias || r.expression.split(":=")[0] || "").trim().toLowerCase();
    const v = typeof r.result?.value === "number" && Number.isFinite(r.result.value) ? r.result.value : NaN;
    if (lhs && Number.isFinite(v) && v > 0) numMap.set(lhs, v);
  }

  const lines: string[] = [`solid openmath_${kind}`];
  let triCount = 0;
  const pushTri = (a: [number, number, number], b: [number, number, number], c: [number, number, number]) => {
    const ux = b[0] - a[0], uy = b[1] - a[1], uz = b[2] - a[2];
    const vx = c[0] - a[0], vy = c[1] - a[1], vz = c[2] - a[2];
    let nx = uy * vz - uz * vy;
    let ny = uz * vx - ux * vz;
    let nz = ux * vy - uy * vx;
    const len = Math.hypot(nx, ny, nz) || 1;
    nx /= len; ny /= len; nz /= len;
    lines.push(
      `facet normal ${nx.toFixed(5)} ${ny.toFixed(5)} ${nz.toFixed(5)}`,
      "  outer loop",
      `    vertex ${a[0].toFixed(3)} ${a[1].toFixed(3)} ${a[2].toFixed(3)}`,
      `    vertex ${b[0].toFixed(3)} ${b[1].toFixed(3)} ${b[2].toFixed(3)}`,
      `    vertex ${c[0].toFixed(3)} ${c[1].toFixed(3)} ${c[2].toFixed(3)}`,
      "  endloop",
      "endfacet"
    );
    triCount += 1;
  };

  let volMm3 = 0;
  if (kind === "spur_gear") {
    const m = Math.max(1, Math.min(20, numMap.get("m") ?? numMap.get("module") ?? 3));
    const z = Math.max(8, Math.min(48, Math.round(numMap.get("z") ?? numMap.get("z1") ?? 18)));
    const b = Math.max(6, Math.min(120, numMap.get("b_w") ?? numMap.get("b") ?? 24));
    const rPitch = (m * z) / 2;
    const rOuter = rPitch + m;
    const rRoot = Math.max(m * 1.5, rPitch - 1.25 * m);
    const rBore = Math.max(3, Math.min(rRoot * 0.65, (numMap.get("d_bore") ?? numMap.get("d") ?? rRoot * 0.8) / 2));
    const stepsPerTooth = 4;
    const nPts = z * stepsPerTooth;
    const outerPts: Array<[number, number]> = [];
    const innerPts: Array<[number, number]> = [];
    for (let i = 0; i < nPts; i++) {
      const ang = (2 * Math.PI * i) / nPts;
      const ph = i % stepsPerTooth;
      const rad = ph === 1 || ph === 2 ? rOuter : rRoot;
      outerPts.push([rad * Math.cos(ang), rad * Math.sin(ang)]);
      innerPts.push([rBore * Math.cos(ang), rBore * Math.sin(ang)]);
    }
    const z0 = -b / 2;
    const z1 = b / 2;
    for (let i = 0; i < nPts; i++) {
      const j = (i + 1) % nPts;
      const [ox0, oy0] = outerPts[i];
      const [ox1, oy1] = outerPts[j];
      const [ix0, iy0] = innerPts[i];
      const [ix1, iy1] = innerPts[j];
      // Outer rim
      pushTri([ox0, oy0, z0], [ox1, oy1, z0], [ox1, oy1, z1]);
      pushTri([ox0, oy0, z0], [ox1, oy1, z1], [ox0, oy0, z1]);
      // Inner bore
      pushTri([ix0, iy0, z0], [ix1, iy1, z1], [ix1, iy1, z0]);
      pushTri([ix0, iy0, z0], [ix0, iy0, z1], [ix1, iy1, z1]);
      // Top annulus
      pushTri([ix0, iy0, z1], [ox0, oy0, z1], [ox1, oy1, z1]);
      pushTri([ix0, iy0, z1], [ox1, oy1, z1], [ix1, iy1, z1]);
      // Bottom annulus
      pushTri([ix0, iy0, z0], [ox1, oy1, z0], [ox0, oy0, z0]);
      pushTri([ix0, iy0, z0], [ix1, iy1, z0], [ox1, oy1, z0]);
    }
    volMm3 = Math.PI * (rPitch * rPitch - rBore * rBore) * b;
  } else {
    // pressure_vessel: cylinder + 2:1 elliptical heads
    const dIn = Math.max(80, Math.min(3000, numMap.get("d_in") ?? numMap.get("d") ?? 400));
    const lCyl = Math.max(100, Math.min(6000, numMap.get("l_cyl") ?? numMap.get("l") ?? 800));
    const sWall = Math.max(4, Math.min(80, numMap.get("s_wall") ?? numMap.get("s") ?? 12));
    const rOut = dIn / 2 + sWall;
    const hHead = rOut * 0.5;
    const segs = 24;
    const rings: Array<{ z: number; r: number }> = [];
    const capSteps = 5;
    for (let k = 0; k <= capSteps; k++) {
      const t = (Math.PI / 2) * (k / capSteps);
      rings.push({ z: -lCyl / 2 - hHead * Math.cos(t), r: rOut * Math.sin(t) });
    }
    for (let k = 0; k <= capSteps; k++) {
      const t = (Math.PI / 2) * (k / capSteps);
      rings.push({ z: lCyl / 2 + hHead * Math.sin(t), r: rOut * Math.cos(t) });
    }
    for (let ri = 0; ri < rings.length - 1; ri++) {
      const r0 = rings[ri];
      const r1 = rings[ri + 1];
      for (let s = 0; s < segs; s++) {
        const a0 = (2 * Math.PI * s) / segs;
        const a1 = (2 * Math.PI * ((s + 1) % segs)) / segs;
        const p00: [number, number, number] = [r0.r * Math.cos(a0), r0.r * Math.sin(a0), r0.z];
        const p01: [number, number, number] = [r0.r * Math.cos(a1), r0.r * Math.sin(a1), r0.z];
        const p10: [number, number, number] = [r1.r * Math.cos(a0), r1.r * Math.sin(a0), r1.z];
        const p11: [number, number, number] = [r1.r * Math.cos(a1), r1.r * Math.sin(a1), r1.z];
        if (r0.r > 1e-4 && r1.r > 1e-4) {
          pushTri(p00, p01, p11);
          pushTri(p00, p11, p10);
        } else if (r0.r <= 1e-4 && r1.r > 1e-4) {
          pushTri(p00, p11, p10);
        } else if (r0.r > 1e-4 && r1.r <= 1e-4) {
          pushTri(p00, p01, p10);
        }
      }
    }
    volMm3 = Math.PI * rOut * rOut * lCyl + (4 / 3) * Math.PI * rOut * rOut * hHead;
  }

  lines.push(`endsolid openmath_${kind}`);
  const stlBase64 = btoa(lines.join("\n"));
  return {
    kind,
    binary: false,
    triangle_count: triCount,
    triangles: triCount,
    volume_mm3: volMm3,
    volume_cm3: volMm3 / 1000,
    is_watertight: true,
    watertight: true,
    stl_base64: stlBase64,
  };
}

export async function fetchCadStlPreview(
  kind: CadStlKind,
  worksheet: Worksheet
): Promise<CadStlPreviewResponse> {
  const res = await apiFetch(`${API_BASE}/api/cad/stl`, {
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
  if (!res.ok && (kind === "spur_gear" || kind === "pressure_vessel")) {
    return buildClientFallbackStl(kind, worksheet);
  }
  return handleJson<CadStlPreviewResponse>(res);
}

export async function downloadCadTable(
  worksheet: Worksheet,
  format: "solidworks" | "inventor" | "tflex",
  fileFormat: "txt" | "xlsx" | "xml" | "auto" = "auto"
): Promise<string> {
  const res = await apiFetch(`${API_BASE}/api/cad/table`, {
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

export async function downloadKompasTable(
  worksheet: Worksheet,
  fileFormat: "csv" | "xlsx"
): Promise<string> {
  const res = await apiFetch(`${API_BASE}/api/cad/kompas/table/export`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      worksheet,
      file_format: fileFormat,
      role: "all",
      unit_lang: "ru",
      convert_to_cad_units: true,
      response_format: "file",
    }),
  });
  if (!res.ok) {
    throw new Error(await res.text());
  }
  const blob = await res.blob();
  const fname = `OpenMath KOMPAS.${fileFormat}`;
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = fname;
  a.click();
  URL.revokeObjectURL(url);
  return fname;
}

export async function importKompasTable(
  worksheet: Worksheet,
  file: File,
  options?: { onlyInputs?: boolean; addMissing?: boolean }
): Promise<{
  report: {
    parsed_count: number;
    updated: string[];
    added: string[];
    skipped: string[];
    warnings: string[];
  };
  worksheet: Worksheet;
}> {
  const fd = new FormData();
  fd.append("file", file);
  fd.append("worksheet_json", JSON.stringify(worksheet));
  fd.append("only_inputs", options?.onlyInputs ? "true" : "false");
  fd.append("add_missing", options?.addMissing ? "true" : "false");
  fd.append("recalculate", "true");
  const res = await apiFetch(`${API_BASE}/api/cad/kompas/table/import`, {
    method: "POST",
    body: fd,
  });
  if (!res.ok) {
    throw new Error(await res.text());
  }
  return res.json();
}

function buildFallbackDesignChecks(worksheet: Worksheet): DesignChecksReport {
  const checks: DesignCheckItem[] = [];
  const ineqRe = /(<=|>=|≤|≥|<|>)/;
  const passTokens = ["ok", "pass", "годен", "проходит", "выполнено", "обеспечена", "да", "true"];
  const failTokens = ["fail", "не годен", "не проходит", "перегруз", "превыш", "нет", "false"];
  const utilRe = /^(util|k_isp|eta_load|load_ratio)/i;
  const sfRe = /^(k_safety|k_def|k_sf|k_st|k_z|k_h|k_f|n_safety|sf_|fos|safety_factor|sf$)/i;

  for (const r of worksheet.regions) {
    if (r.kind !== "math" || !r.result || !r.result.ok) continue;
    const expr = (r.expression || "").trim();
    const assignIdx = expr.indexOf(":=");
    const label = (r.alias || (assignIdx > 0 ? expr.slice(0, assignIdx) : r.id)).trim();
    const disp = String(r.result.display_value ?? "").trim();
    const lowDisp = disp.toLowerCase();
    const numVal = Number(r.result.display_value);

    if (
      ineqRe.test(expr) &&
      (lowDisp === "true" || lowDisp === "false" || numVal === 0 || numVal === 1)
    ) {
      const ok = lowDisp === "true" || numVal === 1;
      checks.push({
        id: r.id,
        label,
        expression: expr,
        kind: "inequality",
        status: ok ? "PASS" : "FAIL",
        value: r.result.value,
        display_value: disp,
        unit: r.result.unit || "",
        message: ok ? "Условие выполнено" : "Условие нарушено",
      });
    } else if (
      /if_cond\s*\(/i.test(expr) ||
      passTokens.some((tok) => lowDisp === tok) ||
      failTokens.some((tok) => lowDisp === tok)
    ) {
      const isFail = failTokens.some((tok) => lowDisp.includes(tok));
      const isPass = !isFail && passTokens.some((tok) => lowDisp.includes(tok));
      if (isPass || isFail) {
        checks.push({
          id: r.id,
          label,
          expression: expr,
          kind: "verdict",
          status: isPass ? "PASS" : "FAIL",
          value: r.result.value,
          display_value: disp,
          unit: r.result.unit || "",
          message: disp,
        });
      }
    } else if (utilRe.test(label) && Number.isFinite(numVal)) {
      const utilPct = Math.round(numVal * 1000) / 10;
      const ok = numVal <= 1.0 + 1e-9;
      checks.push({
        id: r.id,
        label,
        expression: expr,
        kind: "utilization",
        status: ok ? "PASS" : "FAIL",
        value: numVal,
        display_value: disp,
        unit: r.result.unit || "",
        utilization_pct: utilPct,
        margin: Math.round((1 - numVal) * 1000) / 1000,
        message: ok ? "В пределах допуска" : "Перегрузка (> 100%)",
      });
    } else if (sfRe.test(label) && Number.isFinite(numVal) && numVal > 0) {
      const utilPct = Math.round((100 / numVal) * 10) / 10;
      const ok = numVal >= 1.0 - 1e-9;
      checks.push({
        id: r.id,
        label,
        expression: expr,
        kind: "safety_factor",
        status: ok ? "PASS" : "FAIL",
        value: numVal,
        display_value: disp,
        unit: r.result.unit || "",
        utilization_pct: utilPct,
        margin: Math.round((numVal - 1) * 1000) / 1000,
        message: ok ? "Запас обеспечен" : "Недостаточный запас (< 1.0)",
      });
    }
  }
  const passed = checks.filter((c) => c.status === "PASS").length;
  const failed = checks.length - passed;
  const utils = checks
    .map((c) => c.utilization_pct)
    .filter((u): u is number => typeof u === "number" && Number.isFinite(u));
  return {
    title: worksheet.title,
    total_checks: checks.length,
    passed,
    failed,
    ok: failed === 0,
    max_utilization_pct: utils.length > 0 ? Math.max(...utils) : null,
    checks,
  };
}

export async function fetchDesignChecks(
  worksheet: Worksheet
): Promise<{ report: DesignChecksReport; fallback: boolean }> {
  try {
    const res = await apiFetch(`${API_BASE}/api/checks`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(worksheet),
    });
    if (res.status === 404 || res.status === 405 || res.status === 501) {
      return { report: buildFallbackDesignChecks(worksheet), fallback: true };
    }
    const report = await handleJson<DesignChecksReport>(res);
    return { report, fallback: false };
  } catch {
    return { report: buildFallbackDesignChecks(worksheet), fallback: true };
  }
}

const FALLBACK_UNITS_CATALOG: UnitCatalogCategory[] = [
  { category: "Давление и напряжение / Pressure & Stress", units: ["Pa", "kPa", "MPa", "GPa", "bar", "kgf/cm^2", "psi", "ksi"] },
  { category: "Момент и энергия / Torque & Energy", units: ["N*m", "kN*m", "J", "kJ", "MJ", "kWh"] },
  { category: "Расход и скорость / Flow & Velocity", units: ["m/s", "km/h", "m^3/h", "m^3/s", "L/s", "L/min"] },
  { category: "Мощность / Power", units: ["W", "kW", "MW", "hp"] },
  { category: "Температура / Temperature", units: ["K", "degC", "degF"] },
];

export async function fetchUnitsCatalog(): Promise<UnitCatalogCategory[]> {
  try {
    const res = await apiFetch(`${API_BASE}/api/units/catalog`);
    if (!res.ok) return FALLBACK_UNITS_CATALOG;
    const data = (await res.json()) as { catalog?: UnitCatalogCategory[] };
    return Array.isArray(data.catalog) && data.catalog.length > 0
      ? data.catalog
      : FALLBACK_UNITS_CATALOG;
  } catch {
    return FALLBACK_UNITS_CATALOG;
  }
}

export async function convertUnitsApi(expr: string, to: string): Promise<UnitConvertResult> {
  const res = await apiFetch(`${API_BASE}/api/units/convert`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ expr, to }),
  });
  return handleJson<UnitConvertResult>(res);
}

export async function importSmathFile(file: File): Promise<Worksheet> {
  const fd = new FormData();
  fd.append("file", file);
  const res = await apiFetch(`${API_BASE}/api/import/smath`, {
    method: "POST",
    body: fd,
  });
  if (res.status === 404 || res.status === 405 || res.status === 501) {
    throw new Error("Импорт SMath (.sm) будет доступен после обновления сервера (/api/import/smath)");
  }
  return handleJson<Worksheet>(res);
}

export async function downloadPortfolioBundle(payload: {
  worksheets: Worksheet[];
  include_pdf: boolean;
  strict: boolean;
  project_title: string;
}): Promise<string> {
  const res = await apiFetch(`${API_BASE}/api/portfolio/bundle`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    throw new Error(await res.text());
  }
  const blob = await res.blob();
  const baseName = (payload.project_title || "OpenMath Project")
    .replace(/[\\/:*?"<>|_]+/g, " ")
    .replace(/\s+/g, " ")
    .trim()
    .slice(0, 26);
  const fname = `${baseName || "OpenMath Project"}.zip`;
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = fname;
  a.click();
  URL.revokeObjectURL(url);
  return fname;
}

export async function importMatlabFile(file: File): Promise<Worksheet> {
  const fd = new FormData();
  fd.append("file", file);
  const res = await apiFetch(`${API_BASE}/api/import/matlab`, {
    method: "POST",
    body: fd,
  });
  return handleJson<Worksheet>(res);
}

export async function importXlsxFile(file: File): Promise<Worksheet> {
  const fd = new FormData();
  fd.append("file", file);
  const res = await apiFetch(`${API_BASE}/api/import/xlsx`, {
    method: "POST",
    body: fd,
  });
  if (res.status === 404 || res.status === 405 || res.status === 501) {
    throw new Error(
      "Импорт Excel (.xlsx) через /api/import/xlsx доступен после обновления сервера (W36)"
    );
  }
  return handleJson<Worksheet>(res);
}

export async function importCsvFile(file: File): Promise<Worksheet> {
  const fd = new FormData();
  fd.append("file", file);
  const res = await apiFetch(`${API_BASE}/api/import/csv`, {
    method: "POST",
    body: fd,
  });
  if (res.status === 404 || res.status === 405 || res.status === 501) {
    throw new Error(
      "Импорт экспериментальных данных CSV/TSV (/api/import/csv) будет доступен после обновления сервера (W49)."
    );
  }
  return handleJson<Worksheet>(res);
}

export async function downloadGalleryHtml(): Promise<void> {
  const res = await apiFetch(`${API_BASE}/api/gallery/html`);
  if (res.status === 404 || res.status === 405 || res.status === 501) {
    throw new Error(
      "Галерея расчётов (/api/gallery/html) доступна после обновления сервера (CLI: openmath gallery examples -o gallery.html)"
    );
  }
  if (!res.ok) {
    throw new Error(await res.text());
  }
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = "OpenMath Gallery.html";
  a.click();
  URL.revokeObjectURL(url);
}

export async function runOptimizeApi(payload: OptimizeRequestPayload): Promise<OptimizeResult> {
  const res = await apiFetch(`${API_BASE}/api/optimize`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  return handleJson<OptimizeResult>(res);
}

export async function fetchDoctorReport(): Promise<DoctorReport> {
  try {
    const res = await apiFetch(`${API_BASE}/api/doctor`);
    if (res.ok) {
      const data = (await res.json()) as DoctorReport;
      return { ...data, fallback: false };
    }
  } catch {
    // fallback to /api/health
  }
  const hRes = await apiFetch(`${API_BASE}/api/health`);
  const health = (await hRes.json()) as { status?: string; version?: string };
  return {
    ok: health.status === "ok",
    openmath_version: health.version || "0.9.7",
    packages: {
      numpy: "installed",
      scipy: "installed",
      sympy: "installed",
      pint: "installed",
      reportlab: "installed",
      lxml: "installed",
    },
    cad_bridges: {
      stl_dxf_openscad_step_macro: true,
    },
    web_dist_ready: true,
    engine_selftest_ok: health.status === "ok",
    fallback: true,
  };
}

export async function runAuditApi(worksheet: Worksheet): Promise<AuditReport> {
  try {
    const res = await apiFetch(`${API_BASE}/api/audit`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(worksheet),
    });
    if (res.ok) {
      const data = (await res.json()) as AuditReport;
      return { ...data, fallback: false };
    }
  } catch {
    // fallback to /api/lint + /api/checks
  }
  const [lintRep, chkWrap] = await Promise.all([
    lintWorksheetApi(worksheet, false),
    fetchDesignChecks(worksheet),
  ]);
  const chkRep = chkWrap.report;
  const findings: AuditFinding[] = [];
  const recommendations: string[] = [];
  let score = 100;
  let mathErrors = 0;
  let lintWarnings = 0;

  for (const iss of lintRep.issues) {
    if (iss.severity === "error") {
      mathErrors += 1;
      score -= 25;
      findings.push({
        category: iss.code.toLowerCase().includes("eval") ? "math" : "layout",
        severity: "error",
        code: iss.code,
        message: iss.message,
        region_id: iss.region_id,
      });
    } else {
      lintWarnings += 1;
      score -= 5;
      findings.push({
        category: "layout",
        severity: "warning",
        code: iss.code,
        message: iss.message,
        region_id: iss.region_id,
      });
    }
  }
  for (const c of chkRep.checks) {
    if (c.status === "FAIL") {
      score -= 20;
      findings.push({
        category: "checks",
        severity: "error",
        code: "CHECK_FAIL",
        message: `${c.label}: ${c.message || "Проверка не пройдена"}`,
        region_id: c.id,
      });
    }
  }
  const hasTextNotes = worksheet.regions.some((r) => r.kind === "text");
  const hasVisuals = worksheet.regions.some((r) => r.kind === "plot" || r.kind === "table");
  const stamp = worksheet.page_settings.gost_stamp;
  const gostReady = Boolean(stamp.organization && stamp.author && stamp.document_code);
  if (!hasTextNotes) {
    score -= 8;
    recommendations.push("Добавьте текстовые заголовки и пояснения к разделам расчёта.");
  }
  if (!hasVisuals) {
    score -= 5;
    recommendations.push("Добавьте график или сводную таблицу для наглядности отчёта.");
  }
  if (!gostReady) {
    score -= 5;
    recommendations.push("Заполните реквизиты ГОСТ-штампа (Организация, Автор, Шифр).");
  }
  score = Math.max(0, Math.min(100, score));
  const grade: AuditReport["grade"] =
    score >= 90 ? "A" : score >= 75 ? "B" : score >= 55 ? "C" : "D";
  return {
    ok: mathErrors === 0 && chkRep.failed === 0,
    title: worksheet.title || "Расчёт",
    score,
    grade,
    regions_total: worksheet.regions.length,
    math_errors: mathErrors,
    lint_warnings: lintWarnings,
    checks_total: chkRep.total_checks,
    checks_passed: chkRep.passed,
    checks_failed: chkRep.failed,
    has_text_notes: hasTextNotes,
    has_visuals: hasVisuals,
    gost_ready: gostReady,
    findings,
    recommendations,
    fallback: true,
  };
}

export async function downloadCadStepMacro(
  worksheet: Worksheet,
  kind: string
): Promise<string> {
  const res = await apiFetch(`${API_BASE}/api/cad/export/step-macro`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ worksheet, kind }),
  });
  if (res.status === 404 || res.status === 405 || res.status === 501) {
    throw new Error(
      `Эндпоинт /api/cad/export/step-macro доступен после обновления сервера (CLI: openmath cad step-macro ${kind} --sheet calc.omath.json -o build_step.FCMacro)`
    );
  }
  if (!res.ok) {
    throw new Error(await res.text());
  }
  const blob = await res.blob();
  const fname = `OpenMath ${kind} STEP.FCMacro`;
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = fname;
  a.click();
  URL.revokeObjectURL(url);
  return fname;
}

function makeBenchRegion(id: string, y: number, expression: string, resultUnit = "") {
  return {
    id,
    kind: "math" as const,
    page: 1,
    x: 20,
    y,
    width: 140,
    expression,
    latex: "",
    operator: "define_eval" as const,
    result_unit: resultUnit,
    show_substitution: false,
    text: "",
    text_style: "body" as const,
    table_name: "",
    headers: [] as string[],
    rows: [] as string[][],
    column_units: [] as string[],
    plot_type: "xy" as const,
    plot_title: "",
    plot_exprs: [] as string[],
    plot_var: "x",
    plot_var_y: "y",
    x_min: "0",
    x_max: "1",
    y_min: "0",
    y_max: "1",
    x_unit: "",
    y_unit: "",
    z_unit: "",
    x_label: "",
    y_label: "",
    z_label: "",
    samples: 10,
    azimuth: 40,
    elevation: 28,
    area_title: "",
    area_collapsed: false,
    area_height_mm: 20,
    solve_mode: "find" as const,
    solve_target: "",
    solve_func_name: "",
    solve_func_params: [] as string[],
    guesses: {} as Record<string, string>,
    constraints: [] as string[],
    objective: "",
    targets: [] as string[],
    target_units: {} as Record<string, string>,
    program_lang: "mathcad" as const,
    program_target: "",
    program_code: "",
    program_result_unit: "",
  };
}

export async function fetchVerificationBenchmarks(): Promise<VerificationBookReport> {
  try {
    const res = await apiFetch(`${API_BASE}/api/verify-benchmarks`);
    if (res.ok) {
      return (await res.json()) as VerificationBookReport;
    }
  } catch {
    // fallback below when backend is pre-W34
  }

  const t0 = performance.now();
  const benchSheet: Worksheet = {
    schema_version: "1.0",
    title: "Verification Fallback",
    author: "",
    description: "",
    page_settings: {
      paper_size: "A4",
      orientation: "portrait",
      width_mm: 210,
      height_mm: 297,
      margin_top_mm: 15,
      margin_bottom_mm: 15,
      margin_left_mm: 20,
      margin_right_mm: 10,
      show_grid: false,
      grid_step_mm: 5,
      gost_frame: false,
      gost_stamp: {
        document_code: "",
        title: "",
        organization: "",
        author: "",
        checker: "",
        sheet_number: 1,
        sheets_total: 1,
      },
      precision: 6,
      origin: 0,
    },
    regions: [
      makeBenchRegion("vb_1", 20, "w_beam := 5 * (10 kN/m) * (6 m)^4 / (384 * (210 GPa) * (10000 cm^4))", "mm"),
      makeBenchRegion("vb_2", 40, "P_cr := pi^2 * (210 GPa) * (2550 cm^4) / (4 m)^2", "kN"),
      makeBenchRegion("vb_3", 60, "f_truss := (100 kN) / (2 * sin(pi / 4))", "kN"),
      makeBenchRegion("vb_4", 80, "dv_rock := 320 * 9.80665 * ln(12000 / 3500)", ""),
    ],
    metadata: {},
  };

  const evaluated = await evaluateWorksheet(benchSheet);
  const byId = new Map(evaluated.regions.map((r) => [r.id, r]));
  const specs = [
    {
      id: "VB-01",
      domain: "Сопромат",
      title: "Прогиб свободно опертой балки (Эйлер-Бернулли)",
      ref: "5*q*L^4 / (384*E*I)",
      unit: "mm",
      expected: ((5 * 10e3 * 6 ** 4) / (384 * 210e9 * 1e-4)) * 1000,
      regionId: "vb_1",
    },
    {
      id: "VB-02",
      domain: "Устойчивость",
      title: "Критическая сила Эйлера стержня",
      ref: "pi^2*E*I / L^2",
      unit: "kN",
      expected: (Math.PI ** 2 * 210e9 * 2550e-8) / (16 * 1000),
      regionId: "vb_2",
    },
    {
      id: "VB-03",
      domain: "Строительная механика",
      title: "Усилие в раскосе симметричной 2D фермы",
      ref: "P / (2*sin(45 deg))",
      unit: "kN",
      expected: 100 / (2 * Math.sin(Math.PI / 4)),
      regionId: "vb_3",
    },
    {
      id: "VB-04",
      domain: "Космонавтика",
      title: "Характеристическая скорость Циолковского",
      ref: "Isp*g0*ln(m0/mf)",
      unit: "m/s",
      expected: 320 * 9.80665 * Math.log(12000 / 3500),
      regionId: "vb_4",
    },
  ];

  const cases: VerificationCaseResult[] = specs.map((s) => {
    const reg = byId.get(s.regionId);
    const num = Number(reg?.result?.value ?? reg?.result?.display_value ?? NaN);
    const rel = Number.isFinite(num)
      ? (Math.abs(num - s.expected) / Math.max(Math.abs(s.expected), 1e-12)) * 100
      : 100;
    return {
      id: s.id,
      domain: s.domain,
      title: s.title,
      reference_source: s.ref,
      unit: s.unit,
      expected: s.expected,
      computed: Number.isFinite(num) ? num : 0,
      rel_error_pct: Number(rel.toFixed(6)),
      tolerance_pct: 0.05,
      passed: Number.isFinite(num) && rel <= 0.05,
    };
  });

  const passedCases = cases.filter((c) => c.passed).length;
  const maxErr = cases.reduce((acc, c) => Math.max(acc, c.rel_error_pct), 0);
  return {
    ok: passedCases === cases.length,
    openmath_version: "0.9.7",
    python_version: "live",
    total_cases: cases.length,
    passed_cases: passedCases,
    failed_cases: cases.length - passedCases,
    max_rel_error_pct: maxErr,
    elapsed_ms: performance.now() - t0,
    cases,
    fallback: true,
  };
}

export interface GostHandbookCategory {
  id: "rolled" | "fits" | "threads" | "materials";
  label: string;
  standard: string;
  count: number;
}

export interface GostHandbookItem {
  id: string;
  category: "rolled" | "fits" | "threads" | "materials";
  subkind: string;
  title: string;
  standard: string;
  summary: string;
  snippet: string;
  multi_snippets: string[];
  keywords?: string;
}

export interface GostHandbookResponse {
  nominal_mm: number;
  categories: GostHandbookCategory[];
  total: number;
  items: GostHandbookItem[];
}

export async function fetchGostHandbook(params: {
  category?: string;
  q?: string;
  nominal_mm?: number;
  limit?: number;
}): Promise<GostHandbookResponse> {
  const qs = new URLSearchParams();
  if (params.category) qs.set("category", params.category);
  if (params.q) qs.set("q", params.q);
  if (params.nominal_mm != null && Number.isFinite(params.nominal_mm)) {
    qs.set("nominal_mm", String(params.nominal_mm));
  }
  if (params.limit != null) qs.set("limit", String(params.limit));
  const res = await apiFetch(`${API_BASE}/api/gost/handbook?${qs.toString()}`);
  if (!res.ok) {
    throw new Error(`GOST handbook HTTP ${res.status}`);
  }
  return (await res.json()) as GostHandbookResponse;
}
