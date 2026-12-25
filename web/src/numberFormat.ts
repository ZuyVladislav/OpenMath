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

/**
 * Format scalar evaluation results in General, Fixed, Scientific (10^n), or Engineering (10^{3k}) notation.
 * Returns both a LaTeX string for KaTeX rendering and a clean plain-text string for drawers/tables.
 */
export function formatDisplayNumber(
  displayValue: string,
  format: NumberFormatMode = "general",
  precision = 4,
  rawValue?: unknown
): { latex: string; text: string } {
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
