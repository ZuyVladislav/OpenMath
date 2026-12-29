import { CloseIcon } from "./CloseIcon";
import React, { useEffect, useMemo, useState } from "react";
import { useI18n } from "../i18n";

interface BearingWizardModalProps {
  onInsertExpression: (expr: string) => void;
  onClose: () => void;
}

interface BearingSpec {
  code: string;
  iso: string;
  d: number; // bore mm
  D: number; // outer diameter mm
  B: number; // width mm
  C: number; // dynamic load rating kN
  C0: number; // static load rating kN
}

const GOST_8338_BEARINGS: BearingSpec[] = [
  { code: "204", iso: "6204", d: 20, D: 47, B: 14, C: 12.8, C0: 6.65 },
  { code: "205", iso: "6205", d: 25, D: 52, B: 15, C: 14.0, C0: 7.8 },
  { code: "206", iso: "6206", d: 30, D: 62, B: 16, C: 19.5, C0: 11.2 },
  { code: "207", iso: "6207", d: 35, D: 72, B: 17, C: 25.5, C0: 15.3 },
  { code: "208", iso: "6208", d: 40, D: 80, B: 18, C: 30.7, C0: 19.0 },
  { code: "209", iso: "6209", d: 45, D: 85, B: 19, C: 33.2, C0: 21.6 },
  { code: "210", iso: "6210", d: 50, D: 90, B: 20, C: 35.1, C0: 23.2 },
  { code: "305", iso: "6305", d: 25, D: 62, B: 17, C: 22.5, C0: 11.6 },
  { code: "306", iso: "6306", d: 30, D: 72, B: 19, C: 28.1, C0: 16.0 },
  { code: "307", iso: "6307", d: 35, D: 80, B: 21, C: 33.2, C0: 19.0 },
  { code: "308", iso: "6308", d: 40, D: 90, B: 23, C: 41.0, C0: 24.0 },
  { code: "309", iso: "6309", d: 45, D: 100, B: 25, C: 52.7, C0: 31.5 },
  { code: "310", iso: "6310", d: 50, D: 110, B: 27, C: 61.8, C0: 38.0 },
];

const RELIABILITY_OPTIONS = [
  { pct: "90", label: "90% (a₁ = 1.00)", a1: 1.0 },
  { pct: "95", label: "95% (a₁ = 0.64)", a1: 0.64 },
  { pct: "98", label: "98% (a₁ = 0.37)", a1: 0.37 },
  { pct: "99", label: "99% (a₁ = 0.25)", a1: 0.25 },
];

// ISO 281 table for deep-groove ball bearings (normal clearance): [Fa/C0, e, Y]
const ISO281_XY_TABLE: Array<[number, number, number]> = [
  [0.014, 0.19, 2.3],
  [0.028, 0.22, 1.99],
  [0.056, 0.26, 1.71],
  [0.084, 0.28, 1.55],
  [0.11, 0.3, 1.45],
  [0.17, 0.34, 1.31],
  [0.28, 0.38, 1.15],
  [0.42, 0.42, 1.04],
  [0.56, 0.44, 1.0],
];

function interpIso281(faOverC0: number): { e: number; Y: number } {
  if (faOverC0 <= ISO281_XY_TABLE[0][0]) {
    return { e: ISO281_XY_TABLE[0][1], Y: ISO281_XY_TABLE[0][2] };
  }
  const last = ISO281_XY_TABLE[ISO281_XY_TABLE.length - 1];
  if (faOverC0 >= last[0]) {
    return { e: last[1], Y: last[2] };
  }
  for (let i = 0; i < ISO281_XY_TABLE.length - 1; i++) {
    const [x0, e0, y0] = ISO281_XY_TABLE[i];
    const [x1, e1, y1] = ISO281_XY_TABLE[i + 1];
    if (faOverC0 >= x0 && faOverC0 <= x1) {
      const t = (faOverC0 - x0) / Math.max(1e-9, x1 - x0);
      return { e: e0 + t * (e1 - e0), Y: y0 + t * (y1 - y0) };
    }
  }
  return { e: 0.26, Y: 1.71 };
}

function pos(s: string, fallback: number): number {
  const v = Number(s.replace(",", "."));
  return Number.isFinite(v) && v > 0 ? v : fallback;
}

function nonNeg(s: string, fallback: number): number {
  const v = Number(s.replace(",", "."));
  return Number.isFinite(v) && v >= 0 ? v : fallback;
}

function fmt(v: number, digits = 2): string {
  if (!Number.isFinite(v)) return "—";
  return v.toFixed(digits);
}

export const BearingWizardModal: React.FC<BearingWizardModalProps> = ({
  onInsertExpression,
  onClose,
}) => {
  const { lang, t } = useI18n();
  const [code, setCode] = useState("206");
  const [frStr, setFrStr] = useState("2.5");
  const [faStr, setFaStr] = useState("0.5");
  const [nStr, setNStr] = useState("1000");
  const [relPct, setRelPct] = useState("90");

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

  const spec = useMemo(
    () => GOST_8338_BEARINGS.find((b) => b.code === code) ?? GOST_8338_BEARINGS[2],
    [code]
  );

  const rel = useMemo(
    () => RELIABILITY_OPTIONS.find((r) => r.pct === relPct) ?? RELIABILITY_OPTIONS[0],
    [relPct]
  );

  const calc = useMemo(() => {
    const Fr = pos(frStr, 2.5);
    const Fa = nonNeg(faStr, 0.5);
    const n = pos(nStr, 1000);
    const faOverC0 = Fa / spec.C0;
    const { e, Y } = interpIso281(faOverC0);
    const Peq = Fa / Fr <= e ? Fr : Math.max(Fr, 0.56 * Fr + Y * Fa);
    const L10 = Math.pow(spec.C / Peq, 3); // million revolutions
    const L10h = (1e6 / (60 * n)) * L10; // hours
    const Lnah = rel.a1 * L10h; // adjusted life hours
    const P0 = Math.max(Fr, 0.6 * Fr + 0.5 * Fa);
    const S0 = spec.C0 / P0;
    const pass = Lnah >= 5000 && S0 >= 1.5;

    return { Fr, Fa, n, e, Y, Peq, L10, L10h, Lnah, S0, pass };
  }, [spec, rel, frStr, faStr, nStr]);

  // Monochrome ESKD GOST 2.420 axial cross-section SVG of ball bearing (580 x 244)
  const svgW = 580;
  const svgH = 244;
  const cx = 290;
  const cy = 128;
  const sc = Math.min(168 / Math.max(spec.D, 1), 96 / Math.max(spec.B, 1));
  const halfB = Math.max(24, (spec.B / 2) * sc);
  const rOut = Math.max(46, (spec.D / 2) * sc);
  const rIn = Math.max(18, (spec.d / 2) * sc);
  const radialBand = rOut - rIn;
  const rBall = Math.max(7, Math.min(radialBand * 0.27, halfB * 0.62));
  const rPitch = (rOut + rIn) / 2;
  const ringThick = Math.max(5, radialBand * 0.28);

  const xL = cx - halfB;
  const xR = cx + halfB;
  const dimXLeft = xL - 48;
  const dimXRight = xR + 48;
  const dimYTop = cy - rOut - 22;

  const handleInsert = () => {
    const expr = `L10_brg := (${spec.C} kN / (${calc.Peq.toFixed(2)} kN))^3`;
    onInsertExpression(expr);
    onClose();
  };

  return (
    <div className="om-modal-backdrop" onMouseDown={onClose}>
      <div
        className="om-modal om-bearing-modal"
        role="dialog"
        aria-modal="true"
        aria-label={t("bearing.title")}
        onMouseDown={(e) => e.stopPropagation()}
      >
        <div className="om-modal-header">
          <h3>{t("bearing.title")}</h3>
          <button type="button" className="om-mini-btn" aria-label="Закрыть" onClick={onClose}>
            <CloseIcon />
          </button>
        </div>

        <div className="om-mohr-controls">
          <label className="om-inline-field">
            <span>ГОСТ 8338:</span>
            <select
              className="om-select"
              aria-label="Типоразмер ГОСТ 8338"
              value={code}
              onChange={(e) => setCode(e.target.value)}
            >
              {GOST_8338_BEARINGS.map((b) => (
                <option key={b.code} value={b.code}>
                  {b.code} (ISO {b.iso} · {b.d}×{b.D}×{b.B})
                </option>
              ))}
            </select>
          </label>
          <label className="om-inline-field">
            <span>
              F<sub>r</sub> (кН):
            </span>
            <input
              type="number"
              step="any"
              className="om-mini-input om-mohr-num"
              aria-label="Радиальная нагрузка Fr (кН)"
              value={frStr}
              onChange={(e) => setFrStr(e.target.value)}
            />
          </label>
          <label className="om-inline-field">
            <span>
              F<sub>a</sub> (кН):
            </span>
            <input
              type="number"
              step="any"
              className="om-mini-input om-mohr-num"
              aria-label="Осевая нагрузка Fa (кН)"
              value={faStr}
              onChange={(e) => setFaStr(e.target.value)}
            />
          </label>
          <label className="om-inline-field">
            <span>n (об/мин):</span>
            <input
              type="number"
              step="any"
              className="om-mini-input om-mohr-num"
              aria-label="Частота вращения n (об/мин)"
              value={nStr}
              onChange={(e) => setNStr(e.target.value)}
            />
          </label>
          <label className="om-inline-field">
            <span>{lang === "en" ? "Reliability:" : "Надёжность:"}</span>
            <select
              className="om-select"
              aria-label="Надёжность подшипника"
              value={relPct}
              onChange={(e) => setRelPct(e.target.value)}
            >
              {RELIABILITY_OPTIONS.map((r) => (
                <option key={r.pct} value={r.pct}>
                  {r.label}
                </option>
              ))}
            </select>
          </label>
        </div>

        <div className="om-bearing-svg-wrap">
          <svg
            viewBox={`0 0 ${svgW} ${svgH}`}
            width="100%"
            height="236"
            data-testid="bearing-svg"
            role="img"
            aria-label="Осевой разрез радиального шарикоподшипника ГОСТ 8338 / ISO 281"
          >
            <defs>
              <pattern id="brg-hatch-out" width="6" height="6" patternTransform="rotate(45 0 0)" patternUnits="userSpaceOnUse">
                <line x1="0" y1="0" x2="0" y2="6" stroke="#4b5563" strokeWidth="0.9" />
              </pattern>
              <pattern id="brg-hatch-in" width="6" height="6" patternTransform="rotate(-45 0 0)" patternUnits="userSpaceOnUse">
                <line x1="0" y1="0" x2="0" y2="6" stroke="#4b5563" strokeWidth="0.9" />
              </pattern>
            </defs>

            <rect x="0" y="0" width={svgW} height={svgH} fill="#ffffff" />

            {/* Horizontal shaft rotation axis */}
            <line
              x1={xL - 36}
              y1={cy}
              x2={xR + 36}
              y2={cy}
              stroke="#6b7280"
              strokeWidth="0.9"
              strokeDasharray="12 3 2 3"
            />

            {/* Bore / shaft outline (thin) */}
            <line x1={xL - 12} y1={cy - rIn} x2={xR + 12} y2={cy - rIn} stroke="#9ca3af" strokeWidth="0.8" strokeDasharray="4 3" />
            <line x1={xL - 12} y1={cy + rIn} x2={xR + 12} y2={cy + rIn} stroke="#9ca3af" strokeWidth="0.8" strokeDasharray="4 3" />

            {/* Upper & lower outer rings (hatched +45 deg) */}
            <rect
              x={xL}
              y={cy - rOut}
              width={halfB * 2}
              height={ringThick}
              fill="url(#brg-hatch-out)"
              stroke="#111827"
              strokeWidth="1.5"
            />
            <rect
              x={xL}
              y={cy + rOut - ringThick}
              width={halfB * 2}
              height={ringThick}
              fill="url(#brg-hatch-out)"
              stroke="#111827"
              strokeWidth="1.5"
            />

            {/* Upper & lower inner rings (hatched -45 deg) */}
            <rect
              x={xL}
              y={cy - rIn - ringThick}
              width={halfB * 2}
              height={ringThick}
              fill="url(#brg-hatch-in)"
              stroke="#111827"
              strokeWidth="1.5"
            />
            <rect
              x={xL}
              y={cy + rIn}
              width={halfB * 2}
              height={ringThick}
              fill="url(#brg-hatch-in)"
              stroke="#111827"
              strokeWidth="1.5"
            />

            {/* Raceway vertical side edges */}
            <line x1={xL} y1={cy - rOut} x2={xL} y2={cy - rIn} stroke="#111827" strokeWidth="1.2" />
            <line x1={xR} y1={cy - rOut} x2={xR} y2={cy - rIn} stroke="#111827" strokeWidth="1.2" />
            <line x1={xL} y1={cy + rIn} x2={xL} y2={cy + rOut} stroke="#111827" strokeWidth="1.2" />
            <line x1={xR} y1={cy + rIn} x2={xR} y2={cy + rOut} stroke="#111827" strokeWidth="1.2" />

            {/* Rolling balls (upper & lower, unhatched per GOST 2.305) */}
            <circle cx={cx} cy={cy - rPitch} r={rBall} fill="#ffffff" stroke="#111827" strokeWidth="1.6" />
            <circle cx={cx} cy={cy + rPitch} r={rBall} fill="#ffffff" stroke="#111827" strokeWidth="1.6" />
            {/* Ball centerlines */}
            <line x1={cx} y1={cy - rPitch - rBall - 3} x2={cx} y2={cy - rPitch + rBall + 3} stroke="#6b7280" strokeWidth="0.7" strokeDasharray="4 2" />
            <line x1={cx} y1={cy + rPitch - rBall - 3} x2={cx} y2={cy + rPitch + rBall + 3} stroke="#6b7280" strokeWidth="0.7" strokeDasharray="4 2" />

            {/* Width B dimension (top) */}
            <line x1={xL} y1={cy - rOut} x2={xL} y2={dimYTop - 5} stroke="#4b5563" strokeWidth="0.8" />
            <line x1={xR} y1={cy - rOut} x2={xR} y2={dimYTop - 5} stroke="#4b5563" strokeWidth="0.8" />
            <line x1={xL} y1={dimYTop} x2={xR} y2={dimYTop} stroke="#111827" strokeWidth="1.1" />
            <polygon points={`${xL},${dimYTop} ${xL + 7},${dimYTop - 3} ${xL + 7},${dimYTop + 3}`} fill="#111827" />
            <polygon points={`${xR},${dimYTop} ${xR - 7},${dimYTop - 3} ${xR - 7},${dimYTop + 3}`} fill="#111827" />
            <text
              x={cx}
              y={dimYTop - 6}
              textAnchor="middle"
              fontSize="11"
              fontWeight="700"
              fontFamily="Consolas, monospace"
              fill="#111827"
            >
              B = {spec.B} мм
            </text>

            {/* Bore diameter d dimension (left) */}
            <line x1={xL} y1={cy - rIn} x2={dimXLeft - 6} y2={cy - rIn} stroke="#4b5563" strokeWidth="0.8" />
            <line x1={xL} y1={cy + rIn} x2={dimXLeft - 6} y2={cy + rIn} stroke="#4b5563" strokeWidth="0.8" />
            <line x1={dimXLeft} y1={cy - rIn} x2={dimXLeft} y2={cy + rIn} stroke="#111827" strokeWidth="1.1" />
            <polygon points={`${dimXLeft},${cy - rIn} ${dimXLeft - 3},${cy - rIn + 7} ${dimXLeft + 3},${cy - rIn + 7}`} fill="#111827" />
            <polygon points={`${dimXLeft},${cy + rIn} ${dimXLeft - 3},${cy + rIn - 7} ${dimXLeft + 3},${cy + rIn - 7}`} fill="#111827" />
            <text
              x={dimXLeft - 10}
              y={cy + 4}
              textAnchor="end"
              fontSize="11"
              fontWeight="700"
              fontFamily="Consolas, monospace"
              fill="#111827"
            >
              Ød = {spec.d} мм
            </text>

            {/* Outer diameter D dimension (right) */}
            <line x1={xR} y1={cy - rOut} x2={dimXRight + 6} y2={cy - rOut} stroke="#4b5563" strokeWidth="0.8" />
            <line x1={xR} y1={cy + rOut} x2={dimXRight + 6} y2={cy + rOut} stroke="#4b5563" strokeWidth="0.8" />
            <line x1={dimXRight} y1={cy - rOut} x2={dimXRight} y2={cy + rOut} stroke="#111827" strokeWidth="1.1" />
            <polygon points={`${dimXRight},${cy - rOut} ${dimXRight - 3},${cy - rOut + 7} ${dimXRight + 3},${cy - rOut + 7}`} fill="#111827" />
            <polygon points={`${dimXRight},${cy + rOut} ${dimXRight - 3},${cy + rOut - 7} ${dimXRight + 3},${cy + rOut - 7}`} fill="#111827" />
            <text
              x={dimXRight + 10}
              y={cy + 4}
              fontSize="11"
              fontWeight="700"
              fontFamily="Consolas, monospace"
              fill="#111827"
            >
              ØD = {spec.D} мм
            </text>
          </svg>
        </div>

        <table className="om-eng-table" data-testid="bearing-results">
          <thead>
            <tr>
              <th>P<sub>eq</sub> (кН)</th>
              <th>L<sub>10</sub> (млн об)</th>
              <th>L<sub>10h</sub> (ч)</th>
              <th>L<sub>na,h</sub> (ч)</th>
              <th>S<sub>0</sub></th>
              <th>{lang === "en" ? "Status" : "Статус"}</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <td><strong>{fmt(calc.Peq)}</strong></td>
              <td>{fmt(calc.L10, 1)}</td>
              <td><strong>{Math.round(calc.L10h)}</strong></td>
              <td><strong>{Math.round(calc.Lnah)}</strong></td>
              <td>{fmt(calc.S0)}</td>
              <td>
                <span className={calc.pass ? "om-joint-pass" : "om-joint-fail"}>
                  {calc.pass ? "PASS" : "FAIL"}
                </span>
              </td>
            </tr>
          </tbody>
        </table>

        <div className="om-modal-footer">
          <span className="om-hint">
            ГОСТ 8338 №{spec.code} (ISO {spec.iso}) · C = {spec.C} кН · C<sub>0</sub> = {spec.C0} кН · e = {fmt(calc.e)}
          </span>
          <div style={{ display: "flex", gap: 6 }}>
            <button type="button" className="om-btn" onClick={onClose}>
              {lang === "en" ? "Close" : "Закрыть"}
            </button>
            <button type="button" className="om-btn om-btn-primary" onClick={handleInsert}>
              {t("bearing.insertBtn")}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
};
