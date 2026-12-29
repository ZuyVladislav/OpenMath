import { CloseIcon } from "./CloseIcon";
import React, { useEffect, useMemo, useState } from "react";
import { useI18n } from "../i18n";

interface SpringWizardModalProps {
  onInsertExpression: (expr: string) => void;
  onClose: () => void;
}

interface SpringMaterial {
  id: string;
  labelRu: string;
  labelEn: string;
  G_MPa: number;
  tauAdm_MPa: number;
}

const SPRING_MATERIALS: SpringMaterial[] = [
  {
    id: "65g",
    labelRu: "Сталь 65Г (G = 78.5 ГПа)",
    labelEn: "Steel 65G (G = 78.5 GPa)",
    G_MPa: 78500,
    tauAdm_MPa: 750,
  },
  {
    id: "12kh18",
    labelRu: "Нерж. 12Х18Н10Т (G = 72 ГПа)",
    labelEn: "Stainless 12Kh18N10T (G = 72 GPa)",
    G_MPa: 72000,
    tauAdm_MPa: 580,
  },
  {
    id: "vt6",
    labelRu: "Титан ВТ6 (G = 42 ГПа)",
    labelEn: "Titanium VT6 (G = 42 GPa)",
    G_MPa: 42000,
    tauAdm_MPa: 620,
  },
];

function pos(s: string, fallback: number): number {
  const v = Number(s.replace(",", "."));
  return Number.isFinite(v) && v > 0 ? v : fallback;
}

function fmt(v: number, digits = 2): string {
  if (!Number.isFinite(v)) return "—";
  return v.toFixed(digits);
}

export const SpringWizardModal: React.FC<SpringWizardModalProps> = ({
  onInsertExpression,
  onClose,
}) => {
  const { lang, t } = useI18n();
  const [matId, setMatId] = useState<string>("65g");
  const [dStr, setDStr] = useState("4");
  const [DStr, setDStrMean] = useState("32");
  const [nStr, setNStr] = useState("8");
  const [FStr, setFStr] = useState("250");
  const [tauAdmStr, setTauAdmStr] = useState("750");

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

  const material = useMemo(
    () => SPRING_MATERIALS.find((m) => m.id === matId) ?? SPRING_MATERIALS[0],
    [matId]
  );

  const handleMaterialChange = (newId: string) => {
    setMatId(newId);
    const found = SPRING_MATERIALS.find((m) => m.id === newId);
    if (found) {
      setTauAdmStr(String(found.tauAdm_MPa));
    }
  };

  const calc = useMemo(() => {
    const d = pos(dStr, 4);
    const D = Math.max(d * 2.5, pos(DStr, 32));
    const n = Math.max(2, pos(nStr, 8));
    const F = pos(FStr, 250);
    const tauAdm = pos(tauAdmStr, material.tauAdm_MPa);
    const G = material.G_MPa;

    const c = D / d;
    const Kw = (4 * c - 1) / Math.max(0.5, 4 * c - 4) + 0.615 / c;
    const k = (G * Math.pow(d, 4)) / (8 * Math.pow(D, 3) * n); // N/mm
    const f = F / k; // mm
    const tau = (Kw * 8 * F * D) / (Math.PI * Math.pow(d, 3)); // MPa
    const sf = tau > 0 ? tauAdm / tau : 99;
    const H3 = (n + 1.5) * d; // solid height (ground & closed ends)
    const H0 = H3 + 1.15 * f; // free height
    const D1 = D + d; // outer diameter
    const D2 = Math.max(0.5, D - d); // inner diameter

    return { d, D, n, F, tauAdm, G, c, Kw, k, f, tau, sf, H3, H0, D1, D2 };
  }, [dStr, DStr, nStr, FStr, tauAdmStr, material]);

  // Monochrome GOST 2.401 / ESKD SVG drawing of compression coil spring (580 x 244)
  const svgW = 580;
  const svgH = 244;
  const cx = 265;
  const yTop = 52;
  const yBot = 196;
  const spanH = yBot - yTop;
  const halfD = Math.max(38, Math.min(72, (calc.D / Math.max(calc.H0, 1)) * spanH * 0.72));
  const nVis = Math.max(4, Math.min(9, Math.round(calc.n)));
  const pitchPx = spanH / (nVis + 0.6);
  const rWire = Math.max(3.6, Math.min(7.5, pitchPx * 0.24));

  // Coil centers on left (xL) and right (xR) walls
  const xL = cx - halfD;
  const xR = cx + halfD;
  const leftCoils: number[] = [];
  const rightCoils: number[] = [];
  for (let i = 0; i < nVis; i++) {
    leftCoils.push(yTop + rWire + i * pitchPx);
    rightCoils.push(yTop + rWire + (i + 0.5) * pitchPx);
  }
  const yEndBot = yTop + rWire + nVis * pitchPx;
  const actualBot = Math.min(yBot, yEndBot + rWire);
  const dimXRight = xR + rWire + 44;
  const dimYBottom = actualBot + 24;
  const calloutIdx = Math.min(2, leftCoils.length - 1);
  const calloutY = leftCoils[calloutIdx];

  const handleInsert = () => {
    const expr = `k_spring := (${calc.G} MPa) * (${calc.d} mm)^4 / (8 * (${calc.D} mm)^3 * ${calc.n})`;
    onInsertExpression(expr);
    onClose();
  };

  return (
    <div className="om-modal-backdrop" onMouseDown={onClose}>
      <div
        className="om-modal om-spring-modal"
        role="dialog"
        aria-modal="true"
        aria-label={t("spring.title")}
        onMouseDown={(e) => e.stopPropagation()}
      >
        <div className="om-modal-header">
          <h3>{t("spring.title")}</h3>
          <button type="button" className="om-mini-btn" aria-label="Закрыть" onClick={onClose}>
            <CloseIcon />
          </button>
        </div>

        <div className="om-mohr-controls">
          <label className="om-inline-field">
            <span>{lang === "en" ? "Material:" : "Материал:"}</span>
            <select
              className="om-select"
              aria-label="Материал пружины"
              value={matId}
              onChange={(e) => handleMaterialChange(e.target.value)}
            >
              {SPRING_MATERIALS.map((m) => (
                <option key={m.id} value={m.id}>
                  {lang === "en" ? m.labelEn : m.labelRu}
                </option>
              ))}
            </select>
          </label>
          <label className="om-inline-field">
            <span>d (мм):</span>
            <input
              type="number"
              step="any"
              className="om-mini-input om-mohr-num"
              aria-label="Диаметр проволоки d (мм)"
              value={dStr}
              onChange={(e) => setDStr(e.target.value)}
            />
          </label>
          <label className="om-inline-field">
            <span>D (мм):</span>
            <input
              type="number"
              step="any"
              className="om-mini-input om-mohr-num"
              aria-label="Средний диаметр D (мм)"
              value={DStr}
              onChange={(e) => setDStrMean(e.target.value)}
            />
          </label>
          <label className="om-inline-field">
            <span>n:</span>
            <input
              type="number"
              step="any"
              className="om-mini-input om-mohr-num"
              aria-label="Число рабочих витков n"
              value={nStr}
              onChange={(e) => setNStr(e.target.value)}
            />
          </label>
          <label className="om-inline-field">
            <span>F (Н):</span>
            <input
              type="number"
              step="any"
              className="om-mini-input om-mohr-num"
              aria-label="Рабочая нагрузка F (Н)"
              value={FStr}
              onChange={(e) => setFStr(e.target.value)}
            />
          </label>
          <label className="om-inline-field">
            <span>
              τ<sub>adm</sub> (МПа):
            </span>
            <input
              type="number"
              step="any"
              className="om-mini-input om-mohr-num"
              aria-label="Допускаемое напряжение tau_adm (МПа)"
              value={tauAdmStr}
              onChange={(e) => setTauAdmStr(e.target.value)}
            />
          </label>
        </div>

        <div className="om-spring-svg-wrap">
          <svg
            viewBox={`0 0 ${svgW} ${svgH}`}
            width="100%"
            height="236"
            data-testid="spring-svg"
            role="img"
            aria-label="Эскиз цилиндрической винтовой пружины сжатия ГОСТ 13765"
          >
            <rect x="0" y="0" width={svgW} height={svgH} fill="#ffffff" />

            {/* Vertical symmetry axis */}
            <line
              x1={cx}
              y1={yTop - 16}
              x2={cx}
              y2={actualBot + 16}
              stroke="#6b7280"
              strokeWidth="0.9"
              strokeDasharray="10 3 2 3"
            />

            {/* Axial compression force arrow F */}
            <line x1={cx} y1={12} x2={cx} y2={yTop - 4} stroke="#111827" strokeWidth="1.8" />
            <polygon
              points={`${cx},${yTop - 2} ${cx - 4.5},${yTop - 11} ${cx + 4.5},${yTop - 11}`}
              fill="#111827"
            />
            <text
              x={cx + 10}
              y={26}
              fontSize="11"
              fontWeight="700"
              fontFamily="Consolas, monospace"
              fill="#111827"
            >
              F = {fmt(calc.F, 0)} Н
            </text>

            {/* Top and bottom ground bearing end plates */}
            <line x1={xL - rWire - 8} y1={yTop} x2={xR + rWire + 8} y2={yTop} stroke="#111827" strokeWidth="1.6" />
            <line
              x1={xL - rWire - 14}
              y1={actualBot}
              x2={xR + rWire + 14}
              y2={actualBot}
              stroke="#111827"
              strokeWidth="1.8"
            />
            {/* Ground hatch strokes under bottom support */}
            {Array.from({ length: 11 }).map((_, idx) => {
              const hx = xL - rWire - 10 + idx * ((2 * (halfD + rWire) + 20) / 10);
              return (
                <line
                  key={`h-${idx}`}
                  x1={hx}
                  y1={actualBot}
                  x2={hx - 6}
                  y2={actualBot + 7}
                  stroke="#6b7280"
                  strokeWidth="0.9"
                />
              );
            })}

            {/* Rear coil segments (dashed) */}
            {leftCoils.map((yL, i) => {
              const yR = rightCoils[i];
              return (
                <line
                  key={`back-${i}`}
                  x1={xL}
                  y1={yL}
                  x2={xR}
                  y2={yR}
                  stroke="#9ca3af"
                  strokeWidth="1.4"
                  strokeDasharray="4 3"
                />
              );
            })}

            {/* Front coil segments (solid double-contour wire outline) */}
            {rightCoils.map((yR, i) => {
              const yNextL = i + 1 < leftCoils.length ? leftCoils[i + 1] : yEndBot;
              return (
                <g key={`front-${i}`}>
                  <line
                    x1={xR}
                    y1={yR}
                    x2={xL}
                    y2={yNextL}
                    stroke="#111827"
                    strokeWidth={rWire * 2}
                    strokeLinecap="round"
                  />
                  <line
                    x1={xR}
                    y1={yR}
                    x2={xL}
                    y2={yNextL}
                    stroke="#ffffff"
                    strokeWidth={Math.max(1.4, rWire * 2 - 2.6)}
                    strokeLinecap="round"
                  />
                </g>
              );
            })}

            {/* Wire cross-section circles on left & right walls (GOST 2.401 axial cut) */}
            {leftCoils.map((yL, i) => (
              <circle
                key={`lc-${i}`}
                cx={xL}
                cy={yL}
                r={rWire}
                fill="#ffffff"
                stroke="#111827"
                strokeWidth="1.4"
              />
            ))}
            <circle
              cx={xL}
              cy={yEndBot}
              r={rWire}
              fill="#ffffff"
              stroke="#111827"
              strokeWidth="1.4"
            />
            {rightCoils.map((yR, i) => (
              <circle
                key={`rc-${i}`}
                cx={xR}
                cy={yR}
                r={rWire}
                fill="#ffffff"
                stroke="#111827"
                strokeWidth="1.4"
              />
            ))}

            {/* Mean diameter D dimension (bottom) */}
            <line x1={xL} y1={yEndBot + rWire + 2} x2={xL} y2={dimYBottom + 5} stroke="#4b5563" strokeWidth="0.8" />
            <line x1={xR} y1={rightCoils[rightCoils.length - 1] + rWire + 2} x2={xR} y2={dimYBottom + 5} stroke="#4b5563" strokeWidth="0.8" />
            <line x1={xL} y1={dimYBottom} x2={xR} y2={dimYBottom} stroke="#111827" strokeWidth="1.1" />
            <polygon points={`${xL},${dimYBottom} ${xL + 7},${dimYBottom - 3} ${xL + 7},${dimYBottom + 3}`} fill="#111827" />
            <polygon points={`${xR},${dimYBottom} ${xR - 7},${dimYBottom - 3} ${xR - 7},${dimYBottom + 3}`} fill="#111827" />
            <text
              x={cx}
              y={dimYBottom + 14}
              textAnchor="middle"
              fontSize="11"
              fontWeight="700"
              fontFamily="Consolas, monospace"
              fill="#111827"
            >
              D = {fmt(calc.D, 1)} мм
            </text>

            {/* Free height H_0 dimension (right) */}
            <line x1={xR + rWire + 8} y1={yTop} x2={dimXRight + 6} y2={yTop} stroke="#4b5563" strokeWidth="0.8" />
            <line x1={xR + rWire + 14} y1={actualBot} x2={dimXRight + 6} y2={actualBot} stroke="#4b5563" strokeWidth="0.8" />
            <line x1={dimXRight} y1={yTop} x2={dimXRight} y2={actualBot} stroke="#111827" strokeWidth="1.1" />
            <polygon points={`${dimXRight},${yTop} ${dimXRight - 3},${yTop + 7} ${dimXRight + 3},${yTop + 7}`} fill="#111827" />
            <polygon points={`${dimXRight},${actualBot} ${dimXRight - 3},${actualBot - 7} ${dimXRight + 3},${actualBot - 7}`} fill="#111827" />
            <text
              x={dimXRight + 10}
              y={(yTop + actualBot) / 2 + 4}
              fontSize="11"
              fontWeight="700"
              fontFamily="Consolas, monospace"
              fill="#111827"
            >
              H<tspan dy="2.5" fontSize="8">0</tspan><tspan dy="-2.5"> = {fmt(calc.H0, 1)} мм</tspan>
            </text>

            {/* Wire diameter d leader callout (left) */}
            <line
              x1={xL - rWire}
              y1={calloutY}
              x2={xL - rWire - 26}
              y2={calloutY - 18}
              stroke="#111827"
              strokeWidth="1.0"
            />
            <line
              x1={xL - rWire - 26}
              y1={calloutY - 18}
              x2={xL - rWire - 118}
              y2={calloutY - 18}
              stroke="#111827"
              strokeWidth="1.0"
            />
            <polygon
              points={`${xL - rWire},${calloutY} ${xL - rWire - 8},${calloutY - 2} ${xL - rWire - 4},${calloutY - 7}`}
              fill="#111827"
            />
            <text
              x={xL - rWire - 114}
              y={calloutY - 23}
              fontSize="11"
              fontWeight="700"
              fontFamily="Consolas, monospace"
              fill="#111827"
            >
              d = {fmt(calc.d, 1)} мм
            </text>
          </svg>
        </div>

        <table className="om-eng-table" data-testid="spring-results">
          <thead>
            <tr>
              <th>c = D/d</th>
              <th>K<sub>w</sub> (Валь)</th>
              <th>k (Н/мм)</th>
              <th>f (мм)</th>
              <th>τ (МПа)</th>
              <th>SF</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <td>{fmt(calc.c)}</td>
              <td>{fmt(calc.Kw, 3)}</td>
              <td><strong>{fmt(calc.k)}</strong></td>
              <td>{fmt(calc.f)}</td>
              <td><strong>{fmt(calc.tau, 1)}</strong></td>
              <td>
                <span className={calc.sf >= 1 ? "om-joint-pass" : "om-joint-fail"}>
                  {fmt(calc.sf)} ({calc.sf >= 1 ? "OK" : "> τ_adm"})
                </span>
              </td>
            </tr>
          </tbody>
        </table>

        <div className="om-modal-footer">
          <span className="om-hint">
            ГОСТ 13765-87 · D<sub>1</sub> = {fmt(calc.D1, 1)} мм · D<sub>2</sub> = {fmt(calc.D2, 1)} мм · H<sub>3</sub> = {fmt(calc.H3, 1)} мм
          </span>
          <div style={{ display: "flex", gap: 6 }}>
            <button type="button" className="om-btn" onClick={onClose}>
              {lang === "en" ? "Close" : "Закрыть"}
            </button>
            <button type="button" className="om-btn om-btn-primary" onClick={handleInsert}>
              {t("spring.insertBtn")}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
};
