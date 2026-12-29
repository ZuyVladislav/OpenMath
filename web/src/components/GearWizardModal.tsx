import { CloseIcon } from "./CloseIcon";
import React, { useEffect, useMemo, useState } from "react";
import { useI18n } from "../i18n";

interface GearWizardModalProps {
  onInsertExpression: (expr: string) => void;
  onClose: () => void;
}

const MODULES_GOST = [1, 1.25, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10];

function pos(s: string, fallback: number): number {
  const v = Number(s.replace(",", "."));
  return Number.isFinite(v) && v > 0 ? v : fallback;
}

function nonNeg(s: string, fallback: number): number {
  const v = Number(s.replace(",", "."));
  return Number.isFinite(v) && v >= 0 && v <= 35 ? v : fallback;
}

function fmt(v: number, digits = 2): string {
  if (!Number.isFinite(v)) return "—";
  return v.toFixed(digits);
}

export const GearWizardModal: React.FC<GearWizardModalProps> = ({
  onInsertExpression,
  onClose,
}) => {
  const { lang, t } = useI18n();
  const [modVal, setModVal] = useState<number>(3);
  const [z1Str, setZ1Str] = useState("20");
  const [z2Str, setZ2Str] = useState("60");
  const [bwStr, setBwStr] = useState("36");
  const [t1Str, setT1Str] = useState("150");
  const [betaStr, setBetaStr] = useState("0");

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

  const calc = useMemo(() => {
    const m = modVal;
    const z1 = Math.max(8, Math.round(pos(z1Str, 20)));
    const z2 = Math.max(12, Math.round(pos(z2Str, 60)));
    const bw = pos(bwStr, 36);
    const T1 = pos(t1Str, 150); // N*m
    const betaDeg = nonNeg(betaStr, 0);
    const betaRad = (betaDeg * Math.PI) / 180;
    const cosB = Math.max(0.5, Math.cos(betaRad));

    const u = z2 / z1;
    const d1 = (m * z1) / cosB;
    const d2 = (m * z2) / cosB;
    const da1 = d1 + 2 * m;
    const da2 = d2 + 2 * m;
    const df1 = Math.max(m * 2, d1 - 2.5 * m);
    const df2 = Math.max(m * 2, d2 - 2.5 * m);
    const aw = (d1 + d2) / 2;

    const Ft = (2000 * T1) / d1; // N
    // GOST 21354-87 Hertz contact stress sigma_H (steel-steel ZM = 274 MPa^0.5)
    const zH = betaDeg > 0 ? 1.72 : 1.76;
    const zM = 274;
    const zEps = betaDeg > 0 ? 0.84 : 0.88;
    const kH = 1.2;
    const sigmaH = zH * zM * zEps * Math.sqrt((Ft * kH * (u + 1)) / (bw * d1 * u));

    // GOST 21354-87 bending stress sigma_F at pinion root
    const yF1 = 3.55 + 10.5 / z1;
    const yBeta = 1 - betaDeg / 140;
    const kF = 1.25;
    const sigmaF = (yF1 * yBeta * Ft * kF) / (bw * m);

    return { m, z1, z2, bw, T1, betaDeg, u, d1, d2, da1, da2, df1, df2, aw, Ft, sigmaH, sigmaF };
  }, [modVal, z1Str, z2Str, bwStr, t1Str, betaStr]);

  // Monochrome engineering SVG drawing of meshing gear pair (580 x 250)
  const svgW = 580;
  const svgH = 250;
  const maxSpanX = calc.da1 / 2 + calc.aw + calc.da2 / 2;
  const maxSpanY = Math.max(calc.da1, calc.da2);
  const sc = Math.min(430 / Math.max(1, maxSpanX), 178 / Math.max(1, maxSpanY));

  const r1 = (calc.d1 / 2) * sc;
  const r2 = (calc.d2 / 2) * sc;
  const ra1 = (calc.da1 / 2) * sc;
  const ra2 = (calc.da2 / 2) * sc;
  const rf1 = (calc.df1 / 2) * sc;
  const rf2 = (calc.df2 / 2) * sc;
  const totalDrawW = ra1 + r1 + r2 + ra2;
  const startX = (svgW - totalDrawW) / 2;
  const o1x = startX + ra1;
  const o2x = o1x + r1 + r2;
  const cy = 122;
  const px = o1x + r1; // pitch point P
  const bore1 = Math.max(6, Math.min(rf1 * 0.42, 22));
  const bore2 = Math.max(8, Math.min(rf2 * 0.34, 30));

  // Line of action at pressure angle 20 deg through pitch point P
  const alphaRad = (20 * Math.PI) / 180;
  const loaHalf = Math.min(r1, r2) * 0.65;

  const handleInsert = () => {
    const expr = `a_w_gear := (${calc.m} mm) * (${calc.z1} + ${calc.z2}) / (2 * cos(${calc.betaDeg} deg))`;
    onInsertExpression(expr);
    onClose();
  };

  return (
    <div className="om-modal-backdrop" onMouseDown={onClose}>
      <div
        className="om-modal om-gear-modal"
        role="dialog"
        aria-modal="true"
        aria-label={t("gear.title")}
        onMouseDown={(e) => e.stopPropagation()}
      >
        <div className="om-modal-header">
          <h3>{t("gear.title")}</h3>
          <button type="button" className="om-mini-btn" aria-label="Закрыть" onClick={onClose}>
            <CloseIcon />
          </button>
        </div>

        <div className="om-mohr-controls">
          <label className="om-inline-field">
            <span>m (мм):</span>
            <select
              className="om-select"
              aria-label="Модуль m (мм)"
              value={modVal}
              onChange={(e) => setModVal(Number(e.target.value))}
            >
              {MODULES_GOST.map((mv) => (
                <option key={mv} value={mv}>
                  {mv}
                </option>
              ))}
            </select>
          </label>
          <label className="om-inline-field">
            <span>
              z<sub>1</sub>:
            </span>
            <input
              type="number"
              min={8}
              max={200}
              className="om-mini-input om-mohr-num"
              aria-label="Число зубьев шестерни z1"
              value={z1Str}
              onChange={(e) => setZ1Str(e.target.value)}
            />
          </label>
          <label className="om-inline-field">
            <span>
              z<sub>2</sub>:
            </span>
            <input
              type="number"
              min={12}
              max={300}
              className="om-mini-input om-mohr-num"
              aria-label="Число зубьев колеса z2"
              value={z2Str}
              onChange={(e) => setZ2Str(e.target.value)}
            />
          </label>
          <label className="om-inline-field">
            <span>
              b<sub>w</sub> (мм):
            </span>
            <input
              type="number"
              step="any"
              className="om-mini-input om-mohr-num"
              aria-label="Ширина венца bw (мм)"
              value={bwStr}
              onChange={(e) => setBwStr(e.target.value)}
            />
          </label>
          <label className="om-inline-field">
            <span>
              T<sub>1</sub> (Н·м):
            </span>
            <input
              type="number"
              step="any"
              className="om-mini-input om-mohr-num"
              aria-label="Крутящий момент T1 (Н·м)"
              value={t1Str}
              onChange={(e) => setT1Str(e.target.value)}
            />
          </label>
          <label className="om-inline-field">
            <span>β (°):</span>
            <input
              type="number"
              min={0}
              max={35}
              step="any"
              className="om-mini-input om-mohr-num"
              aria-label="Угол наклона зубьев beta (°)"
              value={betaStr}
              onChange={(e) => setBetaStr(e.target.value)}
            />
          </label>
        </div>

        <div className="om-gear-svg-wrap">
          <svg
            viewBox={`0 0 ${svgW} ${svgH}`}
            width="100%"
            height="240"
            data-testid="gear-svg"
            role="img"
            aria-label="Схема зацепления цилиндрической зубчатой пары ГОСТ 21354"
          >
            <rect x="0" y="0" width={svgW} height={svgH} fill="#ffffff" />

            {/* Common horizontal centerline */}
            <line
              x1={Math.max(16, o1x - ra1 - 16)}
              y1={cy}
              x2={Math.min(svgW - 16, o2x + ra2 + 16)}
              y2={cy}
              stroke="#6b7280"
              strokeWidth="0.9"
              strokeDasharray="10 3 2 3"
            />

            {/* Vertical centerlines & extension lines to a_w dimension */}
            <line x1={o1x} y1={cy - ra1 - 12} x2={o1x} y2={cy + ra1 + 12} stroke="#6b7280" strokeWidth="0.8" strokeDasharray="10 3 2 3" />
            <line x1={o2x} y1={cy - ra2 - 12} x2={o2x} y2={cy + ra2 + 12} stroke="#6b7280" strokeWidth="0.8" strokeDasharray="10 3 2 3" />
            <line x1={o1x} y1={cy + ra1 + 12} x2={o1x} y2={svgH - 17} stroke="#4b5563" strokeWidth="0.8" />
            <line x1={o2x} y1={cy + ra2 + 12} x2={o2x} y2={svgH - 17} stroke="#4b5563" strokeWidth="0.8" />

            {/* Pinion (gear 1): addendum, pitch, dedendum, bore */}
            <circle cx={o1x} cy={cy} r={ra1} fill="none" stroke="#111827" strokeWidth="1.6" />
            <circle cx={o1x} cy={cy} r={r1} fill="none" stroke="#111827" strokeWidth="1.2" strokeDasharray="7 3 2 3" />
            <circle cx={o1x} cy={cy} r={rf1} fill="none" stroke="#9ca3af" strokeWidth="0.8" strokeDasharray="3 3" />
            <circle cx={o1x} cy={cy} r={bore1} fill="#ffffff" stroke="#111827" strokeWidth="1.3" />

            {/* Wheel (gear 2): addendum, pitch, dedendum, bore */}
            <circle cx={o2x} cy={cy} r={ra2} fill="none" stroke="#111827" strokeWidth="1.6" />
            <circle cx={o2x} cy={cy} r={r2} fill="none" stroke="#111827" strokeWidth="1.2" strokeDasharray="7 3 2 3" />
            <circle cx={o2x} cy={cy} r={rf2} fill="none" stroke="#9ca3af" strokeWidth="0.8" strokeDasharray="3 3" />
            <circle cx={o2x} cy={cy} r={bore2} fill="#ffffff" stroke="#111827" strokeWidth="1.3" />

            {/* Line of action (20 deg) & pitch point P */}
            <line
              x1={px - loaHalf * Math.sin(alphaRad)}
              y1={cy - loaHalf * Math.cos(alphaRad)}
              x2={px + loaHalf * Math.sin(alphaRad)}
              y2={cy + loaHalf * Math.cos(alphaRad)}
              stroke="#374151"
              strokeWidth="1.1"
              strokeDasharray="4 2"
            />
            <circle cx={px} cy={cy} r="3.2" fill="#111827" />
            <text x={px + 5} y={cy - 6} fontSize="10" fontWeight="700" fontFamily="Consolas, monospace" fill="#111827">
              P
            </text>

            {/* Center labels */}
            <text x={o1x - 16} y={cy - ra1 - 15} textAnchor="middle" fontSize="10.5" fontWeight="700" fontFamily="Consolas, monospace" fill="#111827">
              d₁={fmt(calc.d1, 1)} (z₁={calc.z1})
            </text>
            <text x={o2x} y={cy - ra2 - 15} textAnchor="middle" fontSize="10.5" fontWeight="700" fontFamily="Consolas, monospace" fill="#111827">
              d₂={fmt(calc.d2, 1)} (z₂={calc.z2})
            </text>

            {/* Center distance a_w dimension line (bottom) */}
            <line x1={o1x} y1={svgH - 22} x2={o2x} y2={svgH - 22} stroke="#111827" strokeWidth="1.1" />
            <polygon points={`${o1x},${svgH - 22} ${o1x + 7},${svgH - 25} ${o1x + 7},${svgH - 19}`} fill="#111827" />
            <polygon points={`${o2x},${svgH - 22} ${o2x - 7},${svgH - 25} ${o2x - 7},${svgH - 19}`} fill="#111827" />
            <text
              x={(o1x + o2x) / 2}
              y={svgH - 26}
              textAnchor="middle"
              fontSize="11"
              fontWeight="700"
              fontFamily="Consolas, monospace"
              fill="#111827"
            >
              a<tspan dy="2.5" fontSize="8">w</tspan><tspan dy="-2.5"> = {fmt(calc.aw)} мм</tspan>
            </text>
          </svg>
        </div>

        <table className="om-eng-table" data-testid="gear-results">
          <thead>
            <tr>
              <th>u</th>
              <th>a<sub>w</sub> (мм)</th>
              <th>d<sub>1</sub> (мм)</th>
              <th>d<sub>2</sub> (мм)</th>
              <th>σ<sub>H</sub> контакт. (МПа)</th>
              <th>σ<sub>F</sub> изгиб. (МПа)</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <td><strong>{fmt(calc.u)}</strong></td>
              <td><strong>{fmt(calc.aw)}</strong></td>
              <td>{fmt(calc.d1)}</td>
              <td>{fmt(calc.d2)}</td>
              <td><strong>{fmt(calc.sigmaH, 1)}</strong></td>
              <td><strong>{fmt(calc.sigmaF, 1)}</strong></td>
            </tr>
          </tbody>
        </table>

        <div className="om-modal-footer">
          <span className="om-hint">
            ГОСТ 21354-87 · d<sub>a1</sub> = {fmt(calc.da1, 1)} мм · d<sub>a2</sub> = {fmt(calc.da2, 1)} мм · F<sub>t</sub> = {fmt(calc.Ft, 0)} Н
          </span>
          <div style={{ display: "flex", gap: 6 }}>
            <button type="button" className="om-btn" onClick={onClose}>
              {lang === "en" ? "Close" : "Закрыть"}
            </button>
            <button type="button" className="om-btn om-btn-primary" onClick={handleInsert}>
              {t("gear.insertBtn")}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
};
