import { CloseIcon } from "./CloseIcon";
import React, { useEffect, useMemo, useState } from "react";
import { useI18n } from "../i18n";

interface FitsCalculatorModalProps {
  onInsertExpression: (expression: string) => void;
  onClose: () => void;
}

const HOLE_ZONES = ["H6", "H7", "H8", "H9", "H11"] as const;
const SHAFT_ZONES = [
  "e8",
  "f7",
  "g6",
  "h6",
  "h7",
  "js6",
  "k6",
  "m6",
  "n6",
  "p6",
  "r6",
  "s6",
] as const;
const NOMINAL_PRESETS = [20, 30, 50, 80, 100] as const;

// ISO 286-1 / GOST 25346 diameter steps (mm): upper bounds
const STEPS = [3, 6, 10, 18, 30, 50, 80, 120, 180, 250, 315, 400, 500];

// Standard IT tolerances (micrometers) for grades IT6..IT11 across 13 steps
const IT_TABLE: Record<number, number[]> = {
  6: [6, 8, 9, 11, 13, 16, 19, 22, 25, 29, 32, 36, 40],
  7: [10, 12, 15, 18, 21, 25, 30, 35, 40, 46, 52, 57, 63],
  8: [14, 18, 22, 27, 33, 39, 46, 54, 63, 72, 81, 89, 97],
  9: [25, 30, 36, 43, 52, 62, 74, 87, 100, 115, 130, 140, 155],
  11: [60, 75, 90, 110, 130, 160, 190, 220, 250, 290, 320, 360, 400],
};

// Fundamental deviations for shafts (micrometers):
// For e, f, g, h -> es (upper deviation, <= 0)
// For k, m, n, p, r, s -> ei (lower deviation, > 0)
const SHAFT_ES: Record<string, number[]> = {
  e: [-14, -20, -25, -32, -40, -50, -60, -72, -85, -100, -110, -125, -135],
  f: [-6, -10, -13, -16, -20, -25, -30, -36, -43, -50, -56, -62, -68],
  g: [-2, -4, -5, -6, -7, -9, -10, -12, -14, -15, -17, -18, -20],
  h: [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
};

const SHAFT_EI: Record<string, number[]> = {
  k: [0, 1, 1, 1, 2, 2, 2, 3, 3, 4, 4, 4, 5],
  m: [2, 4, 6, 7, 8, 9, 11, 13, 15, 17, 20, 21, 23],
  n: [4, 8, 10, 12, 15, 17, 20, 23, 27, 31, 34, 37, 40],
  p: [6, 12, 15, 18, 22, 26, 32, 37, 43, 50, 56, 62, 68],
  r: [10, 15, 19, 23, 28, 34, 41, 51, 63, 77, 94, 108, 126],
  s: [14, 19, 23, 28, 35, 43, 53, 71, 92, 122, 150, 170, 208],
};

interface FitComputed {
  nominal: number;
  hole: string;
  shaft: string;
  ES: number;
  EI: number;
  es: number;
  ei: number;
  S_max: number;
  S_min: number;
  N_max: number;
  N_min: number;
  fitType: "clearance" | "transition" | "interference";
}

function computeIso286Fit(nominalMm: number, holeZone: string, shaftZone: string): FitComputed {
  const clamped = Math.max(1, Math.min(500, Number.isFinite(nominalMm) ? nominalMm : 50));
  let stepIdx = STEPS.findIndex((u) => clamped <= u);
  if (stepIdx < 0) stepIdx = STEPS.length - 1;

  const hGrade = Number(holeZone.replace(/^[A-Za-z]+/, "")) || 7;
  const hIT = (IT_TABLE[hGrade] || IT_TABLE[7])[stepIdx];
  const EI = 0;
  const ES = hIT;

  const sMatch = shaftZone.match(/^([a-z]+)(\d+)$/i);
  const sLetter = (sMatch?.[1] || "g").toLowerCase();
  const sGrade = Number(sMatch?.[2] || 6);
  const sIT = (IT_TABLE[sGrade] || IT_TABLE[6])[stepIdx];

  let es = 0;
  let ei = 0;
  if (sLetter === "js") {
    es = Number((sIT / 2).toFixed(1));
    ei = Number((-sIT / 2).toFixed(1));
  } else if (sLetter in SHAFT_ES) {
    es = SHAFT_ES[sLetter][stepIdx];
    ei = es - sIT;
  } else if (sLetter in SHAFT_EI) {
    ei = SHAFT_EI[sLetter][stepIdx];
    es = ei + sIT;
  }

  const S_max = Number((ES - ei).toFixed(1));
  const S_min = Number((EI - es).toFixed(1));
  const N_max = Number((es - EI).toFixed(1));
  const N_min = Number((ei - ES).toFixed(1));

  let fitType: FitComputed["fitType"] = "transition";
  if (S_min >= 0) fitType = "clearance";
  else if (N_min >= 0) fitType = "interference";

  return {
    nominal: clamped,
    hole: holeZone,
    shaft: shaftZone,
    ES,
    EI,
    es,
    ei,
    S_max,
    S_min,
    N_max,
    N_min,
    fitType,
  };
}

function fmtSigned(v: number): string {
  if (v > 0) return `+${v}`;
  return String(v);
}

export const FitsCalculatorModal: React.FC<FitsCalculatorModalProps> = ({
  onInsertExpression,
  onClose,
}) => {
  const { t } = useI18n();
  const [nominalStr, setNominalStr] = useState("50");
  const [holeZone, setHoleZone] = useState<string>("H7");
  const [shaftZone, setShaftZone] = useState<string>("g6");

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        onClose();
      }
    };
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, [onClose]);

  const nominal = Number(nominalStr.replace(",", "."));
  const fit = useMemo(
    () => computeIso286Fit(Number.isFinite(nominal) && nominal > 0 ? nominal : 50, holeZone, shaftZone),
    [nominal, holeZone, shaftZone]
  );

  // SVG tolerance zone diagram geometry (460 x 210)
  const svgW = 460;
  const svgH = 210;
  const padTop = 26;
  const padBottom = 26;
  const minUm = Math.min(0, fit.EI, fit.ei) - 18;
  const maxUm = Math.max(0, fit.ES, fit.es) + 18;
  const span = Math.max(40, maxUm - minUm);
  const yOf = (um: number) => padTop + ((maxUm - um) / span) * (svgH - padTop - padBottom);
  const zeroY = yOf(0);
  const holeTop = yOf(fit.ES);
  const holeBot = yOf(fit.EI);
  const shaftTop = yOf(fit.es);
  const shaftBot = yOf(fit.ei);

  const fitTypeLabel =
    fit.fitType === "clearance"
      ? t("fits.typeClearance")
      : fit.fitType === "interference"
        ? t("fits.typeInterference")
        : t("fits.typeTransition");

  const insertExpr = `fit_${Math.round(fit.nominal)} := iso286_fit(${fit.nominal}, "${fit.hole}", "${fit.shaft}", "${
    fit.fitType === "interference" ? "N_max" : "S_max"
  }")`;

  return (
    <div className="om-modal-backdrop" onMouseDown={onClose}>
      <div
        className="om-modal om-fits-modal"
        role="dialog"
        aria-modal="true"
        aria-label="Посадки и допуски ГОСТ 25346 / ISO 286"
        onMouseDown={(e) => e.stopPropagation()}
      >
        <div className="om-modal-header">
          <div>
            <h3>{t("fits.title")}</h3>
            <div className="om-table-note">
              Ø{fit.nominal} {fit.hole}/{fit.shaft} — {fitTypeLabel}
            </div>
          </div>
          <button type="button" className="om-mini-btn" onClick={onClose} title="Закрыть">
            <CloseIcon />
          </button>
        </div>

        <div className="om-fits-controls">
          <label className="om-inline-field">
            {t("fits.nominal")}:
            <input
              aria-label="Номинальный диаметр мм"
              className="om-mini-input om-w-65"
              value={nominalStr}
              onChange={(e) => setNominalStr(e.target.value)}
            />
          </label>
          <div className="om-fits-presets">
            {NOMINAL_PRESETS.map((d) => (
              <button
                key={d}
                type="button"
                className={`om-mini-btn ${fit.nominal === d ? "om-mini-btn-active" : ""}`}
                onClick={() => setNominalStr(String(d))}
              >
                Ø{d}
              </button>
            ))}
          </div>
          <label className="om-inline-field">
            {t("fits.hole")}:
            <select
              aria-label="Поле допуска отверстия"
              className="om-select"
              value={holeZone}
              onChange={(e) => setHoleZone(e.target.value)}
            >
              {HOLE_ZONES.map((z) => (
                <option key={z} value={z}>
                  {z}
                </option>
              ))}
            </select>
          </label>
          <label className="om-inline-field">
            {t("fits.shaft")}:
            <select
              aria-label="Поле допуска вала"
              className="om-select"
              value={shaftZone}
              onChange={(e) => setShaftZone(e.target.value)}
            >
              {SHAFT_ZONES.map((z) => (
                <option key={z} value={z}>
                  {z}
                </option>
              ))}
            </select>
          </label>
        </div>

        {/* Monochrome GOST 25346 Tolerance Zones SVG Diagram */}
        <div className="om-fits-svg-wrap" data-testid="fits-svg-diagram">
          <svg
            viewBox={`0 0 ${svgW} ${svgH}`}
            width="100%"
            height="210"
            role="img"
            aria-label={`Схема полей допусков Ø${fit.nominal} ${fit.hole}/${fit.shaft}`}
          >
            <defs>
              <pattern
                id="om-hatch-hole"
                width="6"
                height="6"
                patternTransform="rotate(45 0 0)"
                patternUnits="userSpaceOnUse"
              >
                <line x1="0" y1="0" x2="0" y2="6" stroke="#111827" strokeWidth="1" />
              </pattern>
              <pattern
                id="om-hatch-shaft"
                width="6"
                height="6"
                patternTransform="rotate(-45 0 0)"
                patternUnits="userSpaceOnUse"
              >
                <line x1="0" y1="0" x2="0" y2="6" stroke="#374151" strokeWidth="1.2" />
              </pattern>
            </defs>

            {/* Vertical axis */}
            <line x1="56" y1={padTop - 8} x2="56" y2={svgH - padBottom + 8} stroke="#111827" strokeWidth="1" />
            <text x="10" y="16" fontSize="10" fill="#4b5563" fontFamily="Consolas, monospace">
              мкм
            </text>

            {/* Zero nominal line */}
            <line
              x1="50"
              y1={zeroY}
              x2={svgW - 20}
              y2={zeroY}
              stroke="#111827"
              strokeWidth="1.4"
              strokeDasharray="6 3"
            />
            <text x="34" y={zeroY + 3} fontSize="10" fontWeight="700" fill="#111827" fontFamily="Consolas, monospace">
              0
            </text>
            <text x={svgW - 110} y={zeroY - 5} fontSize="9.5" fill="#4b5563">
              Номинал Ø{fit.nominal}
            </text>

            {/* Hole tolerance zone */}
            <rect
              x="105"
              y={holeTop}
              width="76"
              height={Math.max(4, holeBot - holeTop)}
              fill="url(#om-hatch-hole)"
              stroke="#111827"
              strokeWidth="1.5"
            />
            <text
              x="143"
              y={(holeTop + holeBot) / 2 + 4}
              textAnchor="middle"
              fontSize="11"
              fontWeight="700"
              fill="#111827"
              style={{ paintOrder: "stroke", stroke: "#ffffff", strokeWidth: 3 }}
            >
              {fit.hole}
            </text>
            <text x="187" y={holeTop + 4} fontSize="10" fill="#111827" fontFamily="Consolas, monospace">
              ES={fmtSigned(fit.ES)}
            </text>
            <text x="187" y={holeBot + 3} fontSize="10" fill="#4b5563" fontFamily="Consolas, monospace">
              EI={fmtSigned(fit.EI)}
            </text>

            {/* Shaft tolerance zone */}
            <rect
              x="255"
              y={shaftTop}
              width="76"
              height={Math.max(4, shaftBot - shaftTop)}
              fill="url(#om-hatch-shaft)"
              stroke="#111827"
              strokeWidth="1.5"
            />
            <text
              x="293"
              y={(shaftTop + shaftBot) / 2 + 4}
              textAnchor="middle"
              fontSize="11"
              fontWeight="700"
              fill="#111827"
              style={{ paintOrder: "stroke", stroke: "#ffffff", strokeWidth: 3 }}
            >
              {fit.shaft}
            </text>
            <text x="337" y={shaftTop + 4} fontSize="10" fill="#111827" fontFamily="Consolas, monospace">
              es={fmtSigned(fit.es)}
            </text>
            <text x="337" y={shaftBot + 3} fontSize="10" fill="#4b5563" fontFamily="Consolas, monospace">
              ei={fmtSigned(fit.ei)}
            </text>
          </svg>
        </div>

        {/* Tabular summary */}
        <table className="om-eng-table" data-testid="fits-summary-table">
          <thead>
            <tr>
              <th>Параметр</th>
              <th>Отверстие ({fit.hole})</th>
              <th>Вал ({fit.shaft})</th>
              <th>Посадка ({fitTypeLabel})</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <td>Верхнее отклонение</td>
              <td>ES = {fmtSigned(fit.ES)} мкм</td>
              <td>es = {fmtSigned(fit.es)} мкм</td>
              <td>
                {fit.fitType === "interference"
                  ? `N_max = ${fit.N_max} мкм`
                  : `S_max = ${fmtSigned(fit.S_max)} мкм`}
              </td>
            </tr>
            <tr>
              <td>Нижнее отклонение</td>
              <td>EI = {fmtSigned(fit.EI)} мкм</td>
              <td>ei = {fmtSigned(fit.ei)} мкм</td>
              <td>
                {fit.fitType === "clearance"
                  ? `S_min = ${fmtSigned(fit.S_min)} мкм`
                  : fit.fitType === "interference"
                    ? `N_min = ${fit.N_min} мкм`
                    : `N_max = ${fit.N_max} мкм`}
              </td>
            </tr>
            <tr>
              <td>Предельные размеры</td>
              <td>
                {(fit.nominal + fit.EI / 1000).toFixed(3)} .. {(fit.nominal + fit.ES / 1000).toFixed(3)} мм
              </td>
              <td>
                {(fit.nominal + fit.ei / 1000).toFixed(3)} .. {(fit.nominal + fit.es / 1000).toFixed(3)} мм
              </td>
              <td>
                IT({fit.hole})={fit.ES - fit.EI} / IT({fit.shaft})={Number((fit.es - fit.ei).toFixed(1))} мкм
              </td>
            </tr>
          </tbody>
        </table>

        <div className="om-matrix-preview">
          <span className="om-batch-bar-label">Формула:</span>
          <code>{insertExpr}</code>
        </div>

        <div className="om-modal-footer">
          <button
            type="button"
            className="om-btn om-btn-primary"
            onClick={() => {
              onInsertExpression(insertExpr);
              onClose();
            }}
          >
            {t("handbook.insertBtn")}
          </button>
          <button type="button" className="om-btn" onClick={onClose}>
            {t("portfolio.close")}
          </button>
        </div>
      </div>
    </div>
  );
};
