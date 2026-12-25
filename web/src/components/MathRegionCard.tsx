import React, { useEffect, useRef, useState } from "react";
import katex from "katex";
import { MathfieldElement } from "mathlive";
import type { Region } from "../types";

// Prevent MathLive from requesting missing sound assets (/assets/sounds/plonk.wav -> 404)
MathfieldElement.soundsDirectory = null;

interface MathRegionCardProps {
  region: Region;
  selected: boolean;
  autoFocus?: boolean;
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
  onChange,
  onFocusMathField,
}) => {
  const mfRef = useRef<MathfieldElement | null>(null);
  const didAutoFocusRef = useRef(false);
  const onFocusRef = useRef(onFocusMathField);
  onFocusRef.current = onFocusMathField;
  const [rawMode, setRawMode] = useState(false);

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
                    : `= ${res.display_value}`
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
    prev.autoFocus === next.autoFocus
);
