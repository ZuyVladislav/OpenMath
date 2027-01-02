import { localizeDisplayUnit } from "../displayUnits";
import React, { useEffect, useMemo, useRef, useState } from "react";
import katex from "katex";
import { MathfieldElement } from "mathlive";
import { useI18n } from "../i18n";
import {
  extractTrailingToken,
  MATRIX_2X2_LATEX,
  resolveGreekShortcut,
  searchMathSuggestions,
  type MathSuggestion,
} from "../mathShortcuts";
import { formatDisplayNumber, type NumberFormatMode } from "../numberFormat";
import type { Region } from "../types";

// Prevent MathLive from requesting missing sound assets (/assets/sounds/plonk.wav -> 404)
MathfieldElement.soundsDirectory = null;

export interface ParsedNumericDef {
  lhs: string;
  value: number;
  unit: string;
}

/**
 * Detect simple numeric parameter definitions such as `q := 14 kN/m`, `L := 4.5 m`, `n := 25`
 * so the UI can attach an interactive What-If slider while preserving Pint units.
 */
export function parseNumericDefinition(region: Region): ParsedNumericDef | null {
  if (region.kind !== "math") return null;
  const expr = (region.expression || "").trim();
  if (expr && expr.includes(":=")) {
    const idx = expr.indexOf(":=");
    const lhs = expr.slice(0, idx).trim();
    const rhs = expr.slice(idx + 2).trim();
    if (!lhs || lhs.includes("(") || !rhs) return null;
    const m = rhs.match(/^([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)(?:\s*(.*))?$/);
    if (!m) return null;
    const num = Number(m[1]);
    if (!Number.isFinite(num)) return null;
    const tail = (m[2] || "").trim();
    // Exclude expressions like `10 + 5` or `2 * x` (only allow unit suffix: letters, /, *, ^, %, °, µ, etc.)
    if (tail && /[+=(),[\]]/.test(tail)) return null;
    return { lhs, value: num, unit: tail };
  }
  return null;
}

function defaultSliderBounds(val: number): { min: number; max: number; step: number } {
  if (!Number.isFinite(val) || val === 0) {
    return { min: -10, max: 10, step: 0.5 };
  }
  const absV = Math.abs(val);
  const mag = Math.pow(10, Math.floor(Math.log10(absV)));
  const rawStep = absV / 25;
  const stepNorm = rawStep / (mag / 10);
  const stepFactor = stepNorm <= 1 ? 1 : stepNorm <= 2 ? 2 : stepNorm <= 5 ? 5 : 10;
  const step = Number((stepFactor * (mag / 10)).toPrecision(3)) || 0.1;
  if (val > 0) {
    const min = Number((Math.floor((val * 0.2) / step) * step).toPrecision(6));
    const max = Number((Math.ceil((val * 2.0) / step) * step).toPrecision(6));
    return { min: Math.max(0, min), max: max > min ? max : min + step * 10, step };
  }
  const min = Number((Math.floor((val * 2.0) / step) * step).toPrecision(6));
  const max = Number((Math.ceil((val * 0.2) / step) * step).toPrecision(6));
  return { min, max: max > min ? max : min + step * 10, step };
}

interface MathRegionCardProps {
  region: Region;
  selected: boolean;
  autoFocus?: boolean;
  sliderEnabled?: boolean;
  numberFormat?: NumberFormatMode;
  precision?: number;
  worksheetVars?: string[];
  onToggleSlider?: () => void;
  onChange: (updated: Region) => void;
  onFocusMathField: (mf: MathfieldElement | null) => void;
}

const SYMBOLIC_MODIFIERS: ReadonlyArray<{ id: string; label: string; snippet: string; title: string }> = [
  { id: "simplify", label: "simplify", snippet: "simplify", title: "Упростить символьное выражение (→ simplify). Shift+клик — добавить в цепочку" },
  { id: "expand", label: "expand", snippet: "expand", title: "Раскрыть скобки (→ expand). Shift+клик — добавить в цепочку" },
  { id: "factor", label: "factor", snippet: "factor", title: "Разложить на множители (→ factor). Shift+клик — добавить в цепочку" },
  { id: "substitute", label: "substitute", snippet: "substitute, x=2", title: "Подставить значения переменных (→ substitute, x=2)" },
  { id: "float", label: "float", snippet: "float, 4", title: "Десятичная аппроксимация (→ float, 4)" },
  { id: "solve", label: "solve", snippet: "solve, x", title: "Решить символьное уравнение (→ solve, x)" },
];

const SYMBOLIC_CAS_EXTRAS: ReadonlyArray<{ id: string; label: string; snippet: string }> = [
  { id: "parfrac", label: "parfrac, s — простейшие дроби", snippet: "parfrac, s" },
  { id: "collect", label: "collect, x — сгруппировать по степеням", snippet: "collect, x" },
  { id: "assume", label: "assume, x>0 — предположение о переменной", snippet: "assume, x>0" },
  { id: "rewrite", label: "rewrite, exp — переписать через exp", snippet: "rewrite, exp" },
  { id: "coeffs", label: "coeffs, x — коэффициенты полинома", snippet: "coeffs, x" },
  { id: "laplace", label: "laplace, t, s — преобразование Лапласа", snippet: "laplace, t, s" },
  { id: "invlaplace", label: "invlaplace, s, t — обратное Лапласа", snippet: "invlaplace, s, t" },
  { id: "fourier", label: "fourier, t, w — преобразование Фурье", snippet: "fourier, t, w" },
  { id: "invfourier", label: "invfourier, w, t — обратное Фурье", snippet: "invfourier, w, t" },
  { id: "ztrans", label: "ztrans, n, z — Z-преобразование", snippet: "ztrans, n, z" },
  { id: "invztrans", label: "invztrans, z, n — обратное Z-преобразование", snippet: "invztrans, z, n" },
  { id: "rewrite_sin", label: "rewrite, sin — переписать через sin", snippet: "rewrite, sin" },
  { id: "rewrite_cos", label: "rewrite, cos — переписать через cos", snippet: "rewrite, cos" },
  { id: "rewrite_ln", label: "rewrite, ln — переписать через ln", snippet: "rewrite, ln" },
  { id: "assume_chain", label: "simplify, assume, x>0, float, 4 — цепочка", snippet: "simplify, assume, x>0, float, 4" },
  { id: "det", label: "det — символьный определитель матрицы", snippet: "det" },
  { id: "inv", label: "inv — символьная обратная матрица", snippet: "inv" },
  { id: "eigenvals", label: "eigenvals — символьные собственные значения", snippet: "eigenvals" },
];

function extractSymbolicModifierLabel(expression: string): string {
  const idx = (expression || "").indexOf("->");
  if (idx < 0) return "";
  const mod = expression.slice(idx + 2).trim();
  if (!mod || mod.length > 56) return "";
  return mod.replace(/\\/g, "").replace(/[{}]/g, "");
}

function escapeHtmlFallback(s: string): string {
  return s
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function renderKatexHtml(tex: string): string {
  if (!tex) return "";
  try {
    return katex.renderToString(tex, {
      throwOnError: false,
      displayMode: false,
      trust: false,
      maxExpand: 1000,
    });
  } catch {
    return escapeHtmlFallback(tex);
  }
}

function localizeLatexUnits(tex: string, isRu: boolean): string {
  if (!tex || !isRu) return tex;
  return tex.replace(/\\(?:mathrm|text)\{([^{}]+)\}/g, (_m, inner: string) => {
    const loc = localizeDisplayUnit(inner, true);
    return `\\text{${loc}}`;
  });
}

const MathRegionCardInner: React.FC<MathRegionCardProps> = ({
  region,
  selected,
  autoFocus,
  sliderEnabled = false,
  numberFormat = "general",
  precision = 4,
  worksheetVars = [],
  onToggleSlider,
  onChange,
  onFocusMathField,
}) => {
  const { t, lang } = useI18n();
  const isRu = lang === "ru";
  const rowRef = useRef<HTMLDivElement | null>(null);
  const mfRef = useRef<MathfieldElement | null>(null);
  const rawRef = useRef<HTMLInputElement | null>(null);
  const didAutoFocusRef = useRef(false);
  const justAutoColonEqRef = useRef(0);
  const onFocusRef = useRef(onFocusMathField);
  onFocusRef.current = onFocusMathField;
  const regionRef = useRef(region);
  regionRef.current = region;
  const onChangeRef = useRef(onChange);
  onChangeRef.current = onChange;
  const [rawMode, setRawMode] = useState(false);
  const [acItems, setAcItems] = useState<MathSuggestion[]>([]);
  const [acIndex, setAcIndex] = useState(0);
  const [acLatencyMs, setAcLatencyMs] = useState<number>(0);
  const acOpen = acItems.length > 0;
  const acOpenRef = useRef(acOpen);
  acOpenRef.current = acOpen;

  // Размер строки зависит от загрузки шрифтов, единиц вывода и результата пересчета.
  useEffect(() => {
    const row = rowRef.current;
    const card = row?.parentElement;
    if (!row || !card || rawMode || row.closest(".om-region-mcdx-inline")) return;
    const fit = () => {
      const room = card.clientWidth;
      const natural = row.offsetWidth;
      if (!room || !natural) return;
      const scale = Math.min(1, (room - 1) / natural);
      row.style.zoom = String(Math.max(0.75, scale));
      card.classList.toggle("om-math-scroll", scale < 0.75);
    };
    const observer = new ResizeObserver(fit);
    observer.observe(card);
    observer.observe(row);
    return () => {
      observer.disconnect();
      row.style.removeProperty("zoom");
      card.classList.remove("om-math-scroll");
    };
  }, [rawMode]);

  const parsedNum = useMemo(() => parseNumericDefinition(region), [region]);
  const [sliderCfg, setSliderCfg] = useState<{ min: number; max: number; step: number }>(() =>
    defaultSliderBounds(parsedNum?.value ?? 10)
  );
  const [controlKind, setControlKind] = useState<"slider" | "toggle" | "select">("slider");
  const [selectListRaw, setSelectListRaw] = useState<string>("");

  const selectOptions = useMemo(() => {
    const raw = selectListRaw.trim();
    if (raw) {
      const parsed = raw
        .split(",")
        .map((s) => Number(s.trim().replace(",", ".")))
        .filter((n) => Number.isFinite(n));
      if (parsed.length > 0) return parsed;
    }
    const base = parsedNum?.value ?? 1;
    if (base === 0) return [0, 1, 2, 5, 10];
    return [0.5, 0.75, 1, 1.25, 1.5, 2].map((m) => Number((base * m).toPrecision(4)));
  }, [selectListRaw, parsedNum?.value]);

  // Sync default bounds once when slider is freshly turned on
  const prevSliderRef = useRef(false);
  useEffect(() => {
    if (sliderEnabled && !prevSliderRef.current && parsedNum) {
      setSliderCfg(defaultSliderBounds(parsedNum.value));
    }
    prevSliderRef.current = sliderEnabled;
  }, [sliderEnabled, parsedNum]);

  const handleSliderValue = (nextVal: number) => {
    if (!parsedNum || !Number.isFinite(nextVal)) return;
    const cleanNum = Number(nextVal.toPrecision(6));
    const unitPart = parsedNum.unit ? ` ${parsedNum.unit}` : "";
    const nextExpr = `${parsedNum.lhs} := ${cleanNum}${unitPart}`;
    onChange({
      ...region,
      expression: nextExpr,
      latex: "",
    });
  };

  // Auto-focus newly clicked-to-create MathLive field strictly ONCE and place caret at the end
  useEffect(() => {
    if (!autoFocus) {
      didAutoFocusRef.current = false;
      return;
    }
    const mf = mfRef.current;
    if (!mf || didAutoFocusRef.current) return;
    didAutoFocusRef.current = true;

    const targetVal = region.latex || region.expression;
    if (targetVal && mf.value !== targetVal) {
      mf.value = targetVal;
    }
    mf.focus();
    const moveEnd = () => {
      if (document.activeElement !== mf) return;
      try {
        mf.executeCommand("moveToMathfieldEnd");
      } catch {
        // ignore if MathLive command not ready
      }
    };
    moveEnd();
    const raf = window.requestAnimationFrame(moveEnd);
    onFocusRef.current(mf);
    return () => window.cancelAnimationFrame(raf);
  }, [autoFocus, region.id]);

  // Keep MathLive element synced when switching examples or importing .mcdx,
  // and inject clean Mathcad Prime 10 Shadow DOM rules (hide blue toggles unless focused).
  useEffect(() => {
    const mf = mfRef.current;
    if (!mf) return;
    const sr = mf.shadowRoot;
    if (sr && !sr.querySelector("style[data-om-prime]")) {
      const styleEl = document.createElement("style");
      styleEl.setAttribute("data-om-prime", "1");
      styleEl.textContent = `
        :host { border: none !important; background: transparent !important; box-shadow: none !important; }
        .ML__virtual-keyboard-toggle, .ML__menu-toggle {
          display: none !important;
          opacity: 0 !important;
          pointer-events: none !important;
        }
        :host(:focus-within) .ML__virtual-keyboard-toggle,
        :host(:focus-within) .ML__menu-toggle {
          display: inline-flex !important;
          opacity: 0.65 !important;
          pointer-events: auto !important;
        }
        .ML__container { padding: 1px 2px !important; min-height: auto !important; }
      `;
      sr.appendChild(styleEl);
    }
    const targetVal = region.latex || region.expression;
    if (mf.value !== targetVal && document.activeElement !== mf) {
      mf.value = targetVal;
    }
  }, [region.id, region.latex, region.expression]);

  // Capture-phase native keydown handler on <math-field> so MathLive Shadow DOM
  // never swallows Ctrl+M (2x2 matrix), Tab placeholder navigation, or Escape blur.
  useEffect(() => {
    const mf = mfRef.current;
    if (!mf || rawMode) return;
    const onNativeCaptureKeyDown = (ev: KeyboardEvent) => {
      if ((ev.ctrlKey || ev.metaKey) && !ev.shiftKey && ev.key.toLowerCase() === "m") {
        ev.preventDefault();
        ev.stopPropagation();
        try {
          mf.insert(MATRIX_2X2_LATEX, {
            focus: true,
            insertionMode: "replaceSelection",
            selectionMode: "placeholder",
          });
        } catch {
          mf.value = mf.value + MATRIX_2X2_LATEX;
        }
        onChangeRef.current({ ...regionRef.current, latex: mf.value, expression: "" });
        return;
      }
      if (ev.key === "Escape" && !acOpenRef.current) {
        mf.blur();
        return;
      }
      if (ev.key === "Tab" && !acOpenRef.current && !ev.ctrlKey && !ev.metaKey && !ev.altKey) {
        if (mf.value.includes("\\placeholder{}") || mf.value.includes("\\begin{pmatrix}")) {
          ev.preventDefault();
          ev.stopPropagation();
          try {
            mf.executeCommand(ev.shiftKey ? "moveToPreviousPlaceholder" : "moveToNextPlaceholder");
          } catch {
            // ignore if MathLive command unavailable
          }
        }
      }
    };
    mf.addEventListener("keydown", onNativeCaptureKeyDown, true);
    return () => mf.removeEventListener("keydown", onNativeCaptureKeyDown, true);
  }, [rawMode, region.id]);

  const applySymbolicModifier = (snippet: string, appendToChain = false) => {
    const rawSource = (region.expression || mfRef.current?.value || "").trim();
    if (appendToChain && rawSource.includes("->")) {
      const nextExpr = `${rawSource}, ${snippet}`;
      onChange({
        ...region,
        operator: "symbolic",
        expression: nextExpr,
        latex: "",
      });
      return;
    }
    const base = rawSource.includes("->")
      ? rawSource.split("->", 1)[0].trim()
      : rawSource.includes("\\rightarrow")
        ? rawSource.split("\\rightarrow", 1)[0].trim()
        : rawSource;
    const nextExpr = base ? `${base} -> ${snippet}` : `(x + 1)^2 -> ${snippet}`;
    onChange({
      ...region,
      operator: "symbolic",
      expression: nextExpr,
      latex: "",
    });
  };

  const activeSymbolicMod =
    region.operator === "symbolic" ? extractSymbolicModifierLabel(region.expression || "") : "";

  const handleMathInput = (e: React.FormEvent<MathfieldElement>) => {
    const val = (e.target as MathfieldElement).value;
    onChange({
      ...region,
      latex: val,
      expression: "",
    });
  };

  const triggerAutocomplete = (sourceText: string) => {
    const t0 = performance.now();
    const tok = extractTrailingToken(sourceText);
    const matches = searchMathSuggestions(tok, worksheetVars, 8);
    setAcLatencyMs(Math.max(0.01, performance.now() - t0));
    setAcItems(matches);
    setAcIndex(0);
  };

  const applySuggestion = (sug: MathSuggestion) => {
    if (rawMode && rawRef.current) {
      const inp = rawRef.current;
      const cur = inp.value;
      const tok = extractTrailingToken(cur);
      const next = cur.slice(0, cur.length - tok.length) + sug.insertText;
      onChange({ ...region, expression: next, latex: "" });
      setAcItems([]);
      inp.focus();
      return;
    }
    const mf = mfRef.current;
    if (!mf) {
      setAcItems([]);
      return;
    }
    const tok = extractTrailingToken(mf.value);
    for (let i = 0; i < tok.length; i += 1) {
      try {
        mf.executeCommand("deleteBackward");
      } catch {
        break;
      }
    }
    try {
      mf.insert(sug.insertLatex, { focus: true });
    } catch {
      mf.value = mf.value + sug.insertLatex;
    }
    onChange({ ...region, latex: mf.value, expression: "" });
    setAcItems([]);
  };

  // Keyboard-first Mathcad Prime 1-to-1 UX:
  // - Ctrl+G: convert trailing Latin letter to Greek symbol (a -> α, s -> σ, q -> θ, ...)
  // - Ctrl+M: insert 2x2 matrix template with placeholders
  // - Ctrl+Space: open <16ms autocomplete popup (functions, units, sheet variables)
  // - `:`: auto-insert `:=` definition operator
  // - Space after `/`: keep empty denominator placeholder open
  const handleMathKeyDown = (e: React.KeyboardEvent<MathfieldElement>) => {
    const mf = mfRef.current;
    if (acOpen) {
      if (e.key === "ArrowDown") {
        e.preventDefault();
        e.stopPropagation();
        setAcIndex((i) => (i + 1) % acItems.length);
        return;
      }
      if (e.key === "ArrowUp") {
        e.preventDefault();
        e.stopPropagation();
        setAcIndex((i) => (i - 1 + acItems.length) % acItems.length);
        return;
      }
      if (e.key === "Enter" || e.key === "Tab") {
        e.preventDefault();
        e.stopPropagation();
        applySuggestion(acItems[acIndex] || acItems[0]);
        return;
      }
      if (e.key === "Escape") {
        e.preventDefault();
        e.stopPropagation();
        setAcItems([]);
        return;
      }
    }

    if (e.key === "Escape" && !acOpen && rawRef.current) {
      rawRef.current.blur();
      return;
    }
    if ((e.ctrlKey || e.metaKey) && !e.shiftKey && (e.key === "m" || e.key === "M")) {
      const inp = rawRef.current;
      if (inp) {
        e.preventDefault();
        e.stopPropagation();
        const start = inp.selectionStart ?? inp.value.length;
        const end = inp.selectionEnd ?? inp.value.length;
        const tpl = "matrix([[1, 0], [0, 1]])";
        const next = inp.value.slice(0, start) + tpl + inp.value.slice(end);
        onChange({ ...region, expression: next, latex: "" });
      }
      return;
    }
    if ((e.ctrlKey || e.metaKey) && e.key === " ") {
      e.preventDefault();
      e.stopPropagation();
      triggerAutocomplete(mf?.value || region.latex || region.expression);
      return;
    }

    if ((e.ctrlKey || e.metaKey) && !e.shiftKey && (e.key === "g" || e.key === "G")) {
      if (mf && mf.value.length > 0) {
        const lastChar = mf.value.slice(-1);
        const mapped = resolveGreekShortcut(lastChar);
        if (mapped) {
          e.preventDefault();
          e.stopPropagation();
          try {
            mf.executeCommand("deleteBackward");
            mf.insert(mapped.latex, { focus: true });
          } catch {
            mf.value = mf.value.slice(0, -1) + mapped.latex;
          }
          onChange({ ...region, latex: mf.value, expression: "" });
        }
      }
      return;
    }

    if ((e.ctrlKey || e.metaKey) && !e.shiftKey && (e.key === "m" || e.key === "M")) {
      if (mf) {
        e.preventDefault();
        e.stopPropagation();
        try {
          mf.insert(MATRIX_2X2_LATEX, { focus: true });
        } catch {
          mf.value = mf.value + MATRIX_2X2_LATEX;
        }
        onChange({ ...region, latex: mf.value, expression: "" });
      }
      return;
    }

    if (e.key === "=" && !e.ctrlKey && !e.metaKey && !e.altKey) {
      if (performance.now() - justAutoColonEqRef.current < 500) {
        e.preventDefault();
        e.stopPropagation();
        justAutoColonEqRef.current = 0;
        return;
      }
    }

    if (e.key === ":" && !e.ctrlKey && !e.metaKey && !e.altKey && mf) {
      e.preventDefault();
      e.stopPropagation();
      const tail = mf.value.slice(-2);
      if (!tail.endsWith(":=")) {
        try {
          mf.insert(":=", { focus: true });
        } catch {
          mf.value = mf.value + ":=";
        }
        justAutoColonEqRef.current = performance.now();
        onChange({ ...region, latex: mf.value, expression: "" });
      }
      return;
    }

    if (e.key === "Escape" && !acOpen && mf) {
      mf.blur();
      return;
    }

    if (e.key === "Tab" && !acOpen && !e.ctrlKey && !e.metaKey && !e.altKey && mf) {
      if (mf.value.includes("\\placeholder{}") || mf.value.includes("\\begin{pmatrix}")) {
        e.preventDefault();
        e.stopPropagation();
        try {
          mf.executeCommand(e.shiftKey ? "moveToPreviousPlaceholder" : "moveToNextPlaceholder");
        } catch {
          // ignore if MathLive command unavailable
        }
        return;
      }
    }

    if (e.key === " " && !e.ctrlKey && !e.metaKey && !e.altKey) {
      if (mf && mf.value.includes("\\placeholder{}")) {
        e.preventDefault();
        e.stopPropagation();
      }
    }
  };

  const handleRawKeyDown = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (acOpen) {
      if (e.key === "ArrowDown") {
        e.preventDefault();
        setAcIndex((i) => (i + 1) % acItems.length);
        return;
      }
      if (e.key === "ArrowUp") {
        e.preventDefault();
        setAcIndex((i) => (i - 1 + acItems.length) % acItems.length);
        return;
      }
      if (e.key === "Enter" || e.key === "Tab") {
        e.preventDefault();
        applySuggestion(acItems[acIndex] || acItems[0]);
        return;
      }
      if (e.key === "Escape") {
        e.preventDefault();
        setAcItems([]);
        return;
      }
    }
    if (e.key === "Escape" && !acOpen && rawRef.current) {
      rawRef.current.blur();
      return;
    }
    if ((e.ctrlKey || e.metaKey) && !e.shiftKey && (e.key === "m" || e.key === "M")) {
      const inp = rawRef.current;
      if (inp) {
        e.preventDefault();
        e.stopPropagation();
        const start = inp.selectionStart ?? inp.value.length;
        const end = inp.selectionEnd ?? inp.value.length;
        const tpl = "matrix([[1, 0], [0, 1]])";
        const next = inp.value.slice(0, start) + tpl + inp.value.slice(end);
        onChange({ ...region, expression: next, latex: "" });
      }
      return;
    }
    if ((e.ctrlKey || e.metaKey) && e.key === " ") {
      e.preventDefault();
      triggerAutocomplete(region.expression);
      return;
    }
    if ((e.ctrlKey || e.metaKey) && (e.key === "g" || e.key === "G")) {
      const inp = rawRef.current;
      if (inp && inp.value.length > 0) {
        const last = inp.value.slice(-1);
        const mapped = resolveGreekShortcut(last);
        if (mapped) {
          e.preventDefault();
          onChange({ ...region, expression: inp.value.slice(0, -1) + mapped.unicode, latex: "" });
        }
      }
      return;
    }
    if (e.key === "=" && !e.ctrlKey && !e.metaKey && !e.altKey) {
      if (performance.now() - justAutoColonEqRef.current < 500) {
        e.preventDefault();
        justAutoColonEqRef.current = 0;
        return;
      }
    }
    if (e.key === ":" && !e.ctrlKey && !e.metaKey && !e.altKey) {
      e.preventDefault();
      const cur = region.expression || "";
      if (!cur.endsWith(":=")) {
        justAutoColonEqRef.current = performance.now();
        onChange({ ...region, expression: `${cur}:=`, latex: "" });
      }
    }
  };

  const res = region.result;
  const showResult =
    res &&
    res.ok &&
    ((region.operator === "symbolic" && res.symbolic_latex) ||
      (region.operator !== "define" && (res.latex || res.display_value)));

  return (
    <div className="om-math-card">
      <div ref={rowRef} className="om-math-row">
        {!rawMode ? (
          <math-field
            ref={mfRef}
            class="om-mathfield"
            math-virtual-keyboard-policy="manual"
            onFocus={() => onFocusRef.current(mfRef.current)}
            onKeyDown={handleMathKeyDown}
            onInput={handleMathInput}
          >
            {region.latex || region.expression}
          </math-field>
        ) : (
          <input
            ref={rawRef}
            type="text"
            className="om-raw-input"
            value={region.expression}
            placeholder="e.g. sigma := M_max / W_x (Ctrl+Space — автодополнение, Ctrl+G — греческие)"
            onKeyDown={handleRawKeyDown}
            onChange={(e) => onChange({ ...region, expression: e.target.value, latex: "" })}
          />
        )}

        {acOpen && (
          <div className="om-ac-popup" role="listbox" aria-label="Автодополнение функций и единиц">
            {acItems.map((item, idx) => (
              <button
                key={`${item.kind}-${item.label}`}
                type="button"
                role="option"
                aria-selected={idx === acIndex}
                className={`om-ac-item ${idx === acIndex ? "om-ac-item-active" : ""}`}
                onMouseDown={(ev) => {
                  ev.preventDefault();
                  applySuggestion(item);
                }}
              >
                <span className="om-ac-label">{item.label}</span>
                <span className="om-ac-hint">{item.hint}</span>
              </button>
            ))}
            <div className="om-ac-footer">
              <span>Enter/Tab — вставить</span>
              <span>{acLatencyMs.toFixed(1)} мс</span>
            </div>
          </div>
        )}

        {showResult && res && (
          <div className="om-math-result">
            {region.show_substitution && res.substitution_latex && region.operator !== "symbolic" && (
              <span
                className="om-sub-tex"
                dangerouslySetInnerHTML={{
                  __html: renderKatexHtml(`= ${localizeLatexUnits(res.substitution_latex, isRu)}`),
                }}
              />
            )}
            <span
              className="om-res-tex"
              dangerouslySetInnerHTML={{
                __html: renderKatexHtml(
                  region.operator === "symbolic"
                    ? activeSymbolicMod
                      ? `\\xrightarrow{\\mathrm{${activeSymbolicMod.replace(/_/g, "\\_")}}} ${res.symbolic_latex}`
                      : `\\rightarrow ${res.symbolic_latex}`
                    : `= ${formatDisplayNumber(res.display_value, numberFormat, precision, res.value).latex}`
                ),
              }}
            />
            {region.operator !== "symbolic" && (() => {
              const rawUnit = region.result_unit || "";
              const autoUnit = res.unit || "";
              const displayUnit = localizeDisplayUnit(rawUnit || autoUnit, isRu);
              const showRuOverlay = isRu && Boolean(rawUnit) && displayUnit !== rawUnit;
              return (
                <span
                  className={`om-unit-wrap ${!rawUnit && !autoUnit ? "om-unit-dimensionless" : ""}`}
                >
                  {showRuOverlay && (
                    <span className="om-unit-display" aria-hidden="true">
                      {displayUnit}
                    </span>
                  )}
                  <input
                    type="text"
                    className={`om-inline-unit ${showRuOverlay ? "om-inline-unit-masked" : ""}`}
                    title="Единицы вывода (как в Mathcad Prime — кликните и введите MPa, kN*m, mm...)"
                    aria-label="Единицы вывода"
                    placeholder={autoUnit ? localizeDisplayUnit(autoUnit, isRu) : ""}
                    value={rawUnit}
                    onMouseDown={(e) => e.stopPropagation()}
                    onChange={(e) => onChange({ ...region, result_unit: e.target.value })}
                  />
                </span>
              );
            })()}
          </div>
        )}
      </div>

      {res && !res.ok && res.error && (
        <div className="om-error-banner">{res.error}</div>
      )}

      {sliderEnabled && parsedNum && (
        <div
          className="om-slider-bar"
          aria-label={`Ползунок параметра ${parsedNum.lhs}`}
          onMouseDown={(e) => e.stopPropagation()}
        >
          <select
            className="om-mini-input"
            aria-label={`Тип контрола ${parsedNum.lhs}`}
            value={controlKind}
            onChange={(e) => setControlKind(e.target.value as "slider" | "toggle" | "select")}
          >
            <option value="slider">Слайдер</option>
            <option value="toggle">Перекл.</option>
            <option value="select">Список</option>
          </select>

          {controlKind === "slider" && (
            <>
              <input
                type="range"
                className="om-slider-range"
                aria-label={`Значение ${parsedNum.lhs}`}
                min={sliderCfg.min}
                max={sliderCfg.max}
                step={sliderCfg.step}
                value={Math.max(sliderCfg.min, Math.min(sliderCfg.max, parsedNum.value))}
                onChange={(e) => handleSliderValue(Number(e.target.value))}
              />
              <span className="om-slider-val">
                {parsedNum.value}
                {parsedNum.unit ? ` ${parsedNum.unit}` : ""}
              </span>
              <label className="om-slider-cfg">
                {t("slider.min")}:
                <input
                  type="number"
                  className="om-mini-input om-w-50"
                  value={sliderCfg.min}
                  onChange={(e) =>
                    setSliderCfg((c) => ({ ...c, min: Number(e.target.value) }))
                  }
                />
              </label>
              <label className="om-slider-cfg">
                {t("slider.max")}:
                <input
                  type="number"
                  className="om-mini-input om-w-50"
                  value={sliderCfg.max}
                  onChange={(e) =>
                    setSliderCfg((c) => ({ ...c, max: Number(e.target.value) }))
                  }
                />
              </label>
              <label className="om-slider-cfg">
                {t("slider.step")}:
                <input
                  type="number"
                  className="om-mini-input om-w-45"
                  value={sliderCfg.step}
                  onChange={(e) => {
                    const v = Number(e.target.value);
                    if (v > 0) setSliderCfg((c) => ({ ...c, step: v }));
                  }}
                />
              </label>
            </>
          )}

          {controlKind === "toggle" && (
            <label className="om-check-label" style={{ gap: 6 }}>
              <input
                type="checkbox"
                aria-label={`Переключатель ${parsedNum.lhs}`}
                checked={parsedNum.value !== 0}
                onChange={(e) => handleSliderValue(e.target.checked ? 1 : 0)}
              />
              <span>
                {parsedNum.lhs} = <strong>{parsedNum.value !== 0 ? "1 (Вкл)" : "0 (Выкл)"}</strong>
                {parsedNum.unit ? ` ${parsedNum.unit}` : ""}
              </span>
            </label>
          )}

          {controlKind === "select" && (
            <>
              <select
                className="om-mini-input"
                aria-label={`Выбор значения ${parsedNum.lhs}`}
                value={
                  selectOptions.includes(parsedNum.value)
                    ? String(parsedNum.value)
                    : String(selectOptions[0])
                }
                onChange={(e) => handleSliderValue(Number(e.target.value))}
              >
                {selectOptions.map((opt) => (
                  <option key={opt} value={String(opt)}>
                    {opt}
                    {parsedNum.unit ? ` ${parsedNum.unit}` : ""}
                  </option>
                ))}
              </select>
              <input
                type="text"
                className="om-mini-input"
                style={{ width: 130 }}
                aria-label={`Варианты списка ${parsedNum.lhs}`}
                placeholder="210, 240, 275, 345"
                value={selectListRaw}
                onChange={(e) => setSelectListRaw(e.target.value)}
              />
            </>
          )}
        </div>
      )}

      {selected && (
        <div className="om-region-inspector" onMouseDown={(e) => e.stopPropagation()}>
          <label>
            Режим:
            <select
              value={region.operator}
              onChange={(e) =>
                onChange({ ...region, operator: e.target.value as Region["operator"] })
              }
            >
              <option value="define">:= определение</option>
              <option value="define_eval">:= ... = расчёт</option>
              <option value="eval">= вывод</option>
              <option value="symbolic">→ символьно</option>
            </select>
          </label>
          <label>
            Ед. вывода:
            <input
              type="text"
              className="om-mini-input"
              placeholder="MPa, mm, kN*m"
              value={region.result_unit}
              onChange={(e) => onChange({ ...region, result_unit: e.target.value })}
            />
          </label>
          <label>
            Алиас (.mcdx/Batch):
            <input
              type="text"
              className="om-mini-input"
              placeholder="q, sigma"
              value={region.alias || ""}
              onChange={(e) => onChange({ ...region, alias: e.target.value || null })}
            />
          </label>
          <select
            value={region.alias_role || ""}
            onChange={(e) =>
              onChange({
                ...region,
                alias_role: (e.target.value || null) as Region["alias_role"],
              })
            }
          >
            <option value="">Без роли</option>
            <option value="input">Input</option>
            <option value="output">Output</option>
          </select>
          <label className="om-check-label">
            <input
              type="checkbox"
              checked={region.show_substitution}
              onChange={(e) => onChange({ ...region, show_substitution: e.target.checked })}
            />
            Подстановка
          </label>
          {parsedNum && onToggleSlider && (
            <button
              type="button"
              className={`om-mini-btn ${sliderEnabled ? "om-mini-btn-active" : ""}`}
              onClick={onToggleSlider}
            >
              ⇄ {t("slider.btn")}
            </button>
          )}
          <button
            type="button"
            className="om-mini-btn"
            style={{ marginLeft: "auto" }}
            onClick={() => setRawMode((v) => !v)}
          >
            {rawMode ? "2D WYSIWYG" : "Код"}
          </button>
          <div className="om-sym-mod-bar" data-testid="symbolic-modifiers-bar">
            <span className="om-sym-mod-label">→</span>
            {SYMBOLIC_MODIFIERS.map((m) => (
              <button
                key={m.id}
                type="button"
                className={`om-mini-btn ${
                  activeSymbolicMod.toLowerCase().includes(m.id) ? "om-mini-btn-active" : ""
                }`}
                aria-pressed={activeSymbolicMod.toLowerCase().includes(m.id)}
                title={m.title}
                onClick={(ev) => applySymbolicModifier(m.snippet, ev.shiftKey)}
              >
                {m.label}
              </button>
            ))}
            <select
              className="om-mini-btn"
              data-testid="symbolic-cas-extras-select"
              aria-label="Преобразования и CAS"
              title="Лаплас, Фурье, Z-преобразования, rewrite, символьные матрицы (Shift — цепочка)"
              value=""
              onChange={(ev) => {
                const sn = ev.target.value;
                if (sn) applySymbolicModifier(sn, false);
              }}
            >
              <option value="">CAS ▾</option>
              {SYMBOLIC_CAS_EXTRAS.map((ex) => (
                <option key={ex.id} value={ex.snippet}>
                  {ex.label}
                </option>
              ))}
            </select>
          </div>
        </div>
      )}
    </div>
  );
};

function sameVarsList(a?: string[], b?: string[]): boolean {
  if (a === b) return true;
  if (!a || !b || a.length !== b.length) return false;
  for (let i = 0; i < a.length; i += 1) {
    if (a[i] !== b[i]) return false;
  }
  return true;
}

export const MathRegionCard = React.memo(
  MathRegionCardInner,
  (prev, next) =>
    prev.region === next.region &&
    prev.selected === next.selected &&
    prev.autoFocus === next.autoFocus &&
    prev.sliderEnabled === next.sliderEnabled &&
    prev.numberFormat === next.numberFormat &&
    prev.precision === next.precision &&
    sameVarsList(prev.worksheetVars, next.worksheetVars)
);
