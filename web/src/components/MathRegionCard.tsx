import React, { useEffect, useMemo, useRef, useState } from "react";
import katex from "katex";
import { MathfieldElement } from "mathlive";
import { useI18n } from "../i18n";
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
  onToggleSlider?: () => void;
  onChange: (updated: Region) => void;
  onFocusMathField: (mf: MathfieldElement | null) => void;
}

function renderKatexHtml(tex: string): string {
  if (!tex) return "";
  try {
    return katex.renderToString(tex, { throwOnError: false, displayMode: false });
  } catch {
    return tex;
  }
}

const MathRegionCardInner: React.FC<MathRegionCardProps> = ({
  region,
  selected,
  autoFocus,
  sliderEnabled = false,
  numberFormat = "general",
  precision = 4,
  onToggleSlider,
  onChange,
  onFocusMathField,
}) => {
  const { t } = useI18n();
  const mfRef = useRef<MathfieldElement | null>(null);
  const didAutoFocusRef = useRef(false);
  const onFocusRef = useRef(onFocusMathField);
  onFocusRef.current = onFocusMathField;
  const [rawMode, setRawMode] = useState(false);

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

  // Keep MathLive element synced when switching examples or importing .mcdx
  useEffect(() => {
    const mf = mfRef.current;
    if (!mf) return;
    const targetVal = region.latex || region.expression;
    if (mf.value !== targetVal && document.activeElement !== mf) {
      mf.value = targetVal;
    }
  }, [region.id, region.latex, region.expression]);

  const handleMathInput = (e: React.FormEvent<MathfieldElement>) => {
    const val = (e.target as MathfieldElement).value;
    onChange({
      ...region,
      latex: val,
      expression: "",
    });
  };

  // In MathLive, pressing Space immediately after '/' (when denominator is still an empty \placeholder{})
  // jumps out of the empty denominator. Ignore Space while an empty placeholder is open so both
  // "a/4" and "a / 4" produce clean \frac{a}{4}, while Space still exits filled fractions (like Mathcad).
  const handleMathKeyDown = (e: React.KeyboardEvent<MathfieldElement>) => {
    if (e.key === " " && !e.ctrlKey && !e.metaKey && !e.altKey) {
      const mf = mfRef.current;
      if (mf && mf.value.includes("\\placeholder{}")) {
        e.preventDefault();
        e.stopPropagation();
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
      <div className="om-math-row">
        {!rawMode ? (
          <math-field
            ref={mfRef}
            className="om-mathfield"
            math-virtual-keyboard-policy="manual"
            onFocus={() => onFocusRef.current(mfRef.current)}
            onKeyDown={handleMathKeyDown}
            onInput={handleMathInput}
          >
            {region.latex || region.expression}
          </math-field>
        ) : (
          <input
            type="text"
            className="om-raw-input"
            value={region.expression}
            placeholder="e.g. sigma := M_max / W_x"
            onChange={(e) => onChange({ ...region, expression: e.target.value, latex: "" })}
          />
        )}

        {showResult && res && (
          <div className="om-math-result">
            {region.show_substitution && res.substitution_latex && region.operator !== "symbolic" && (
              <span
                className="om-sub-tex"
                dangerouslySetInnerHTML={{ __html: renderKatexHtml(`= ${res.substitution_latex}`) }}
              />
            )}
            <span
              className="om-res-tex"
              dangerouslySetInnerHTML={{
                __html: renderKatexHtml(
                  region.operator === "symbolic"
                    ? `\\rightarrow ${res.symbolic_latex}`
                    : `= ${formatDisplayNumber(res.display_value, numberFormat, precision, res.value).latex}`
                ),
              }}
            />
            {region.operator !== "symbolic" && (
              <input
                type="text"
                className="om-inline-unit"
                title="Единицы вывода (как в Mathcad Prime — кликните и введите MPa, kN*m, mm...)"
                aria-label="Единицы вывода"
                placeholder={res.unit || "ед."}
                value={region.result_unit}
                onMouseDown={(e) => e.stopPropagation()}
                onChange={(e) => onChange({ ...region, result_unit: e.target.value })}
              />
            )}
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
            onClick={() => setRawMode((v) => !v)}
          >
            {rawMode ? "2D WYSIWYG" : "Код"}
          </button>
        </div>
      )}
    </div>
  );
};

export const MathRegionCard = React.memo(
  MathRegionCardInner,
  (prev, next) =>
    prev.region === next.region &&
    prev.selected === next.selected &&
    prev.autoFocus === next.autoFocus &&
    prev.sliderEnabled === next.sliderEnabled &&
    prev.numberFormat === next.numberFormat &&
    prev.precision === next.precision
);
