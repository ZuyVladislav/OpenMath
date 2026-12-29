import { CloseIcon } from "./CloseIcon";
import React, { useEffect, useMemo, useState } from "react";
import { useI18n } from "../i18n";

interface MohrCircleModalProps {
  onInsertExpression: (expr: string) => void;
  onClose: () => void;
}

interface MohrPreset {
  id: string;
  labelRu: string;
  labelEn: string;
  sx: number;
  sy: number;
  txy: number;
}

const PRESETS: MohrPreset[] = [
  {
    id: "shaft",
    labelRu: "Изгиб + кручение вала",
    labelEn: "Shaft Bending + Torsion",
    sx: 120,
    sy: 0,
    txy: 45,
  },
  {
    id: "shear",
    labelRu: "Чистый сдвиг",
    labelEn: "Pure Shear",
    sx: 0,
    sy: 0,
    txy: 60,
  },
  {
    id: "vessel",
    labelRu: "Сосуд давления",
    labelEn: "Pressure Vessel",
    sx: 140,
    sy: 70,
    txy: 0,
  },
];

function fmt(val: number, digits = 2): string {
  if (!Number.isFinite(val)) return "—";
  const rounded = Math.abs(val) < 1e-9 ? 0 : val;
  return rounded.toFixed(digits);
}

export const MohrCircleModal: React.FC<MohrCircleModalProps> = ({
  onInsertExpression,
  onClose,
}) => {
  const { lang, t } = useI18n();
  const [sxStr, setSxStr] = useState("120");
  const [syStr, setSyStr] = useState("0");
  const [txyStr, setTxyStr] = useState("45");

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

  const res = useMemo(() => {
    const sx = Number(sxStr.replace(",", "."));
    const sy = Number(syStr.replace(",", "."));
    const txy = Number(txyStr.replace(",", "."));
    const ok = Number.isFinite(sx) && Number.isFinite(sy) && Number.isFinite(txy);
    const a = ok ? sx : 0;
    const b = ok ? sy : 0;
    const tau = ok ? txy : 0;
    const center = (a + b) / 2;
    const dx = (a - b) / 2;
    const radius = Math.hypot(dx, tau);
    const s1 = center + radius;
    const s2 = center - radius;
    const tauMax = radius;
    const twoThetaRad = Math.atan2(2 * tau, a - b);
    const twoThetaDeg = (twoThetaRad * 180) / Math.PI;
    const thetaDeg = twoThetaDeg / 2;
    const sigmaVm = Math.sqrt(Math.max(0, s1 * s1 - s1 * s2 + s2 * s2));
    const sigmaTresca = Math.max(Math.abs(s1 - s2), Math.abs(s1), Math.abs(s2));
    return {
      ok,
      sx: a,
      sy: b,
      txy: tau,
      center,
      radius,
      s1,
      s2,
      tauMax,
      twoThetaRad,
      twoThetaDeg,
      thetaDeg,
      sigmaVm,
      sigmaTresca,
    };
  }, [sxStr, syStr, txyStr]);

  // Monochrome engineering SVG geometry (540 x 300)
  const svgW = 540;
  const svgH = 300;
  const padL = 48;
  const padR = 32;
  const padT = 26;
  const padB = 34;
  const plotW = svgW - padL - padR;
  const plotH = svgH - padT - padB;

  const spanMinX = Math.min(0, res.s2 - Math.max(res.radius * 0.28, 12));
  const spanMaxX = Math.max(0, res.s1 + Math.max(res.radius * 0.28, 12));
  const dataW = Math.max(10, spanMaxX - spanMinX);
  const maxTauSpan = Math.max(res.radius * 1.28, 15);
  const dataH = 2 * maxTauSpan;

  // Equal aspect ratio so Mohr circle is always a true geometric circle
  const scale = Math.min(plotW / dataW, plotH / dataH);
  const midDataX = (spanMinX + spanMaxX) / 2;
  const toX = (sigma: number) => padL + plotW / 2 + (sigma - midDataX) * scale;
  const toY = (tauVal: number) => padT + plotH / 2 - tauVal * scale;

  const xAxisY = toY(0);
  const yAxisX = toX(0);
  const cX = toX(res.center);
  const rPx = Math.max(2, res.radius * scale);
  const pAX = toX(res.sx);
  const pAY = toY(res.txy);
  const pBX = toX(res.sy);
  const pBY = toY(-res.txy);
  const s1X = toX(res.s1);
  const s2X = toX(res.s2);
  const tauTopY = toY(res.tauMax);

  // Small arc for 2*theta_p at center C
  const arcR = Math.min(28, rPx * 0.42);
  const showArc = res.radius > 1e-6 && Math.abs(res.twoThetaDeg) > 1.5 && arcR >= 8;
  const arcEndX = cX + arcR * Math.cos(-res.twoThetaRad);
  const arcEndY = xAxisY + arcR * Math.sin(-res.twoThetaRad);
  const sweepFlag = res.twoThetaRad >= 0 ? 0 : 1;
  const largeArc = Math.abs(res.twoThetaRad) > Math.PI ? 1 : 0;

  const handleInsert = () => {
    const sxNum = Number.isFinite(res.sx) ? res.sx : 0;
    const syNum = Number.isFinite(res.sy) ? res.sy : 0;
    const txyNum = Number.isFinite(res.txy) ? res.txy : 0;
    const expr = `sigma_1_mohr := ((${sxNum} + ${syNum})/2 + sqrt(((${sxNum} - ${syNum})/2)^2 + (${txyNum})^2)) MPa`;
    onInsertExpression(expr);
    onClose();
  };

  return (
    <div className="om-modal-backdrop" onMouseDown={onClose}>
      <div
        className="om-modal om-mohr-modal"
        role="dialog"
        aria-modal="true"
        aria-label={t("mohr.title")}
        onMouseDown={(e) => e.stopPropagation()}
      >
        <div className="om-modal-header">
          <h3>{t("mohr.title")}</h3>
          <button type="button" className="om-mini-btn" aria-label="Закрыть" onClick={onClose}>
            <CloseIcon />
          </button>
        </div>

        <div className="om-mohr-controls">
          <label className="om-inline-field">
            σ<sub>x</sub> (МПа):
            <input
              type="number"
              step="any"
              className="om-mini-input om-mohr-num"
              aria-label="σ_x (МПа)"
              value={sxStr}
              onChange={(e) => setSxStr(e.target.value)}
            />
          </label>
          <label className="om-inline-field">
            σ<sub>y</sub> (МПа):
            <input
              type="number"
              step="any"
              className="om-mini-input om-mohr-num"
              aria-label="σ_y (МПа)"
              value={syStr}
              onChange={(e) => setSyStr(e.target.value)}
            />
          </label>
          <label className="om-inline-field">
            τ<sub>xy</sub> (МПа):
            <input
              type="number"
              step="any"
              className="om-mini-input om-mohr-num"
              aria-label="τ_xy (МПа)"
              value={txyStr}
              onChange={(e) => setTxyStr(e.target.value)}
            />
          </label>
          <div className="om-mohr-presets">
            {PRESETS.map((p) => (
              <button
                key={p.id}
                type="button"
                className="om-mini-btn"
                onClick={() => {
                  setSxStr(String(p.sx));
                  setSyStr(String(p.sy));
                  setTxyStr(String(p.txy));
                }}
              >
                {lang === "en" ? p.labelEn : p.labelRu}
              </button>
            ))}
          </div>
        </div>

        <div className="om-mohr-svg-wrap">
          <svg
            viewBox={`0 0 ${svgW} ${svgH}`}
            width="100%"
            height="290"
            data-testid="mohr-svg"
            role="img"
            aria-label="Диаграмма Круга Мора 2D"
          >
            <rect x="0" y="0" width={svgW} height={svgH} fill="#ffffff" />
            <rect
              x={padL}
              y={padT}
              width={plotW}
              height={plotH}
              fill="none"
              stroke="#d1d5db"
              strokeWidth="0.8"
            />

            {/* Coordinate axes */}
            <line
              x1={padL}
              y1={xAxisY}
              x2={svgW - padR}
              y2={xAxisY}
              stroke="#111827"
              strokeWidth="1.2"
            />
            <polygon
              points={`${svgW - padR},${xAxisY} ${svgW - padR - 7},${xAxisY - 3} ${svgW - padR - 7},${xAxisY + 3}`}
              fill="#111827"
            />
            <text
              x={svgW - padR - 4}
              y={xAxisY - 8}
              textAnchor="end"
              fontSize="11"
              fontFamily="Consolas, monospace"
              fill="#111827"
            >
              σ (MPa)
            </text>

            {yAxisX >= padL && yAxisX <= svgW - padR && (
              <>
                <line
                  x1={yAxisX}
                  y1={padT}
                  x2={yAxisX}
                  y2={svgH - padB}
                  stroke="#111827"
                  strokeWidth="1.2"
                />
                <polygon
                  points={`${yAxisX},${padT} ${yAxisX - 3},${padT + 7} ${yAxisX + 3},${padT + 7}`}
                  fill="#111827"
                />
                <text
                  x={yAxisX + 6}
                  y={padT + 12}
                  fontSize="11"
                  fontFamily="Consolas, monospace"
                  fill="#111827"
                >
                  τ (MPa)
                </text>
              </>
            )}

            {/* Mohr circle */}
            <circle
              cx={cX}
              cy={xAxisY}
              r={rPx}
              fill="none"
              stroke="#111827"
              strokeWidth="2"
            />

            {/* Stress state diameter A(sx, txy) -- B(sy, -txy) */}
            <line
              x1={pAX}
              y1={pAY}
              x2={pBX}
              y2={pBY}
              stroke="#374151"
              strokeWidth="1.2"
              strokeDasharray="5 3"
            />

            {/* Vertical dashed line to tau_max */}
            <line
              x1={cX}
              y1={xAxisY}
              x2={cX}
              y2={tauTopY}
              stroke="#6b7280"
              strokeWidth="1"
              strokeDasharray="3 3"
            />

            {/* Angle 2*theta_p arc */}
            {showArc && (
              <>
                <path
                  d={`M ${cX + arcR} ${xAxisY} A ${arcR} ${arcR} 0 ${largeArc} ${sweepFlag} ${arcEndX} ${arcEndY}`}
                  fill="none"
                  stroke="#111827"
                  strokeWidth="1.1"
                />
                <text
                  x={cX + arcR + 6}
                  y={xAxisY + (res.twoThetaRad >= 0 ? -6 : 13)}
                  fontSize="10"
                  fontFamily="Consolas, monospace"
                  fill="#111827"
                >
                  2θp={fmt(res.twoThetaDeg, 1)}°
                </text>
              </>
            )}

            {/* Key points */}
            <circle cx={cX} cy={xAxisY} r="3.2" fill="#111827" />
            <text
              x={cX}
              y={xAxisY + 15}
              textAnchor="middle"
              fontSize="10.5"
              fontFamily="Consolas, monospace"
              fill="#374151"
            >
              C({fmt(res.center, 1)})
            </text>

            <circle cx={s1X} cy={xAxisY} r="4" fill="#111827" />
            <text
              x={Math.min(svgW - padR - 6, s1X + 6)}
              y={xAxisY + 15}
              textAnchor={s1X + 48 > svgW - padR ? "end" : "start"}
              fontSize="11"
              fontWeight="700"
              fontFamily="Consolas, monospace"
              fill="#111827"
            >
              σ₁={fmt(res.s1, 1)}
            </text>

            <circle cx={s2X} cy={xAxisY} r="4" fill="#111827" />
            <text
              x={Math.max(padL + 6, s2X - 6)}
              y={xAxisY + 15}
              textAnchor={s2X - 48 < padL ? "start" : "end"}
              fontSize="11"
              fontWeight="700"
              fontFamily="Consolas, monospace"
              fill="#111827"
            >
              σ₂={fmt(res.s2, 1)}
            </text>

            <circle cx={cX} cy={tauTopY} r="3.8" fill="#111827" />
            <text
              x={cX + 6}
              y={Math.max(padT + 12, tauTopY - 6)}
              fontSize="10.5"
              fontWeight="700"
              fontFamily="Consolas, monospace"
              fill="#111827"
            >
              τmax={fmt(res.tauMax, 1)}
            </text>

            <circle cx={pAX} cy={pAY} r="3.6" fill="#ffffff" stroke="#111827" strokeWidth="1.8" />
            <circle cx={pBX} cy={pBY} r="3.6" fill="#ffffff" stroke="#111827" strokeWidth="1.8" />
          </svg>
        </div>

        <table className="om-eng-table" data-testid="mohr-results">
          <thead>
            <tr>
              <th>σ₁ (MPa)</th>
              <th>σ₂ (MPa)</th>
              <th>τ_max (MPa)</th>
              <th>C (MPa)</th>
              <th>θ_p (°)</th>
              <th>σ_vm Мизес (MPa)</th>
              <th>σ_Треска (MPa)</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <td><strong>{fmt(res.s1)}</strong></td>
              <td><strong>{fmt(res.s2)}</strong></td>
              <td><strong>{fmt(res.tauMax)}</strong></td>
              <td>{fmt(res.center)}</td>
              <td>{fmt(res.thetaDeg)}°</td>
              <td><strong>{fmt(res.sigmaVm)}</strong></td>
              <td>{fmt(res.sigmaTresca)}</td>
            </tr>
          </tbody>
        </table>

        <div className="om-modal-footer">
          <span className="om-hint">
            2θ<sub>p</sub> = {fmt(res.twoThetaDeg)}° · R = {fmt(res.radius)} MPa
          </span>
          <div style={{ display: "flex", gap: 6 }}>
            <button type="button" className="om-btn" onClick={onClose}>
              {lang === "en" ? "Close" : "Закрыть"}
            </button>
            <button type="button" className="om-btn om-btn-primary" onClick={handleInsert}>
              {t("mohr.insertBtn")}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
};
