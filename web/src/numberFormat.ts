export type NumberFormatMode = "general" | "fixed" | "scientific" | "engineering";

function parseScalarNumber(displayValue: string, rawValue?: unknown): number | null {
  const clean = (displayValue || "").trim();
  if (clean) {
    // Reject vectors, matrices, ranges, complex numbers, or symbolic strings
    if (/[^0-9eE.+\-]/.test(clean)) return null;
    const parsed = Number(clean);
    return Number.isFinite(parsed) ? parsed : null;
  }
  if (typeof rawValue === "number" && Number.isFinite(rawValue)) {
    return rawValue;
  }
  return null;
}

function formatNumericCellLatex(num: number, format: NumberFormatMode, precision: number): string {
  if (!Number.isFinite(num)) return String(num);
  const prec = Math.max(1, Math.min(10, Math.round(precision || 4)));
  if (!format || format === "general") {
    const abs = Math.abs(num);
    if (abs !== 0 && (abs >= 1e6 || abs < 1e-4)) {
      const exp10 = Math.floor(Math.log10(abs));
      const mant = Number((num / Math.pow(10, exp10)).toPrecision(prec)).toString();
      return `${mant} \\cdot 10^{${exp10}}`;
    }
    return Number(num.toPrecision(prec)).toString();
  }
  return formatDisplayNumber(String(num), format, prec, num).latex;
}

function tryFormatMatrixLatex(
  rawValue: unknown,
  format: NumberFormatMode,
  precision: number
): string | null {
  if (!Array.isArray(rawValue) || rawValue.length < 2 || rawValue.length > 8) {
    return null;
  }
  // 2D numeric matrix (2..8 rows x 2..8 cols) -> 2D bmatrix
  if (
    rawValue.every(
      (row) =>
        Array.isArray(row) &&
        row.length >= 2 &&
        row.length <= 8 &&
        row.every((el) => typeof el === "number" && Number.isFinite(el))
    )
  ) {
    const rows = (rawValue as number[][]).map((row) =>
      row.map((v) => formatNumericCellLatex(v, format, precision)).join(" & ")
    );
    return `\\begin{bmatrix} ${rows.join(" \\\\ ")} \\end{bmatrix}`;
  }
  return null;
}

/**
 * Format scalar evaluation results in General, Fixed, Scientific (10^n), or Engineering (10^{3k}) notation.
 * Also renders small 1D/2D numeric arrays as native 2D LaTeX `\begin{bmatrix}` matrices.
 * Returns both a LaTeX string for KaTeX rendering and a clean plain-text string for drawers/tables.
 */
export function formatDisplayNumber(
  displayValue: string,
  format: NumberFormatMode = "general",
  precision = 4,
  rawValue?: unknown
): { latex: string; text: string } {
  const matLatex = tryFormatMatrixLatex(rawValue, format, precision);
  if (matLatex) {
    return { latex: matLatex, text: displayValue };
  }
  if (!format || format === "general") {
    return { latex: displayValue, text: displayValue };
  }
  const num = parseScalarNumber(displayValue, rawValue);
  if (num === null) {
    return { latex: displayValue, text: displayValue };
  }
  const prec = Math.max(1, Math.min(10, Math.round(precision || 4)));

  if (format === "fixed") {
    const s = num.toFixed(prec);
    return { latex: s, text: s };
  }

  if (num === 0) {
    const z = (0).toFixed(Math.max(0, prec - 1));
    return { latex: z, text: z };
  }

  const sign = num < 0 ? "-" : "";
  const absVal = Math.abs(num);
  const exp10 = Math.floor(Math.log10(absVal));

  if (format === "scientific") {
    const mant = absVal / Math.pow(10, exp10);
    const mantStr = mant.toFixed(Math.max(1, prec - 1));
    return {
      latex: `${sign}${mantStr} \\cdot 10^{${exp10}}`,
      text: `${sign}${mantStr}×10^${exp10}`,
    };
  }

  // Engineering notation: exponent is always a multiple of 3 (10^{3k})
  const engExp = Math.floor(exp10 / 3) * 3;
  const mant = absVal / Math.pow(10, engExp);
  const mantStr = Number(mant.toPrecision(prec)).toString();
  if (engExp === 0) {
    return { latex: `${sign}${mantStr}`, text: `${sign}${mantStr}` };
  }
  return {
    latex: `${sign}${mantStr} \\cdot 10^{${engExp}}`,
    text: `${sign}${mantStr}×10^${engExp}`,
  };
}
