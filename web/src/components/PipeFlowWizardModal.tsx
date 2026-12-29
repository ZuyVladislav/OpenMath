import { CloseIcon } from "./CloseIcon";
import React, { useEffect, useMemo, useState } from "react";
import { useI18n } from "../i18n";

interface PipeFlowWizardModalProps {
  onInsertExpression: (expr: string) => void;
  onClose: () => void;
}

interface FluidPreset {
  id: string;
  labelRu: string;
  labelEn: string;
  rho: number; // kg/m^3
  nu: number; // m^2/s
}

interface RoughnessPreset {
  id: string;
  labelRu: string;
  labelEn: string;
  epsMm: number;
}

const FLUID_PRESETS: FluidPreset[] = [
  { id: "water20", labelRu: "Вода 20 °C", labelEn: "Water 20 °C", rho: 998, nu: 1.004e-6 },
  { id: "water80", labelRu: "Вода 80 °C", labelEn: "Water 80 °C", rho: 972, nu: 0.365e-6 },
  { id: "oil20", labelRu: "Масло И-20", labelEn: "Hydraulic Oil I-20", rho: 885, nu: 28.0e-6 },
];

const ROUGHNESS_PRESETS: RoughnessPreset[] = [
  { id: "steel", labelRu: "Сталь (0.15 мм)", labelEn: "Steel (0.15 mm)", epsMm: 0.15 },
  { id: "pe", labelRu: "ПЭ / ПП (0.01 мм)", labelEn: "PE / PP (0.01 mm)", epsMm: 0.01 },
  { id: "cast", labelRu: "Чугун (0.50 мм)", labelEn: "Cast iron (0.50 mm)", epsMm: 0.5 },
];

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

export const PipeFlowWizardModal: React.FC<PipeFlowWizardModalProps> = ({
  onInsertExpression,
  onClose,
}) => {
  const { lang, t } = useI18n();
  const [fluidId, setFluidId] = useState("water20");
  const [roughId, setRoughId] = useState("steel");
  const [epsStr, setEpsStr] = useState("0.15");
  const [QStr, setQStr] = useState("36");
  const [DStr, setDStr] = useState("100");
  const [LStr, setLStr] = useState("100");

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

  const fluid = useMemo(
    () => FLUID_PRESETS.find((f) => f.id === fluidId) ?? FLUID_PRESETS[0],
    [fluidId]
  );

  const handleRoughnessPreset = (id: string) => {
    setRoughId(id);
    const found = ROUGHNESS_PRESETS.find((r) => r.id === id);
    if (found) setEpsStr(String(found.epsMm));
  };

  const calc = useMemo(() => {
    const Qm3h = pos(QStr, 36);
    const Dmm = pos(DStr, 100);
    const Lm = pos(LStr, 100);
    const epsMm = nonNeg(epsStr, 0.15);

    const Q = Qm3h / 3600; // m^3/s
    const D = Dmm / 1000; // m
    const area = (Math.PI * D * D) / 4;
    const v = Q / Math.max(area, 1e-12); // m/s
    const Re = (v * D) / fluid.nu;
    const isLaminar = Re < 2300;
    const isTrans = Re >= 2300 && Re < 4000;
    const regimeRu = isLaminar ? "Ламинарный" : isTrans ? "Переходный" : "Турбулентный";
    const regimeEn = isLaminar ? "Laminar" : isTrans ? "Transitional" : "Turbulent";

    let lambda: number;
    if (isLaminar) {
      lambda = 64 / Math.max(Re, 1);
    } else {
      // Haaland explicit approximation of Colebrook-White (< 0.5% error)
      const relRough = (epsMm / 1000) / D;
      const term = Math.pow(relRough / 3.7, 1.11) + 6.9 / Re;
      const invSqrt = -1.8 * Math.log10(Math.max(term, 1e-12));
      lambda = 1 / (invSqrt * invSqrt);
    }

    const g = 9.80665;
    const hf = lambda * (Lm / D) * ((v * v) / (2 * g)); // m
    const dP_kPa = (fluid.rho * g * hf) / 1000; // kPa
    const P_hyd_kW = dP_kPa * Q; // kW

    return {
      Qm3h,
      Dmm,
      Lm,
      epsMm,
      v,
      Re,
      isLaminar,
      regimeRu,
      regimeEn,
      lambda,
      hf,
      dP_kPa,
      P_hyd_kW,
      rho: fluid.rho,
    };
  }, [QStr, DStr, LStr, epsStr, fluid]);

  // Monochrome engineering SVG: pipe section + HGL drop H1 -> H2 + velocity profile u(r) (580 x 236)
  const svgW = 580;
  const svgH = 236;
  const xPipeL = 104;
  const xPipeR = 456;
  const yPipeTop = 122;
  const yPipeBot = 178;
  const yMid = (yPipeTop + yPipeBot) / 2;
  const halfH = (yPipeBot - yPipeTop) / 2 - 4;
  const xP1 = 124;
  const xP2 = 436;
  const yH1 = 36;
  const yH2 = 80;

  // Build velocity profile polyline inside pipe
  const xProfBase = 310;
  const profMaxLen = 78;
  const profPoints: string[] = [];
  const samples = 24;
  for (let i = 0; i <= samples; i++) {
    const r = -1 + (2 * i) / samples; // -1..1
    const uNorm = calc.isLaminar
      ? Math.max(0, 1 - r * r)
      : Math.pow(Math.max(0, 1 - Math.abs(r)), 1 / 7);
    const px = xProfBase + uNorm * profMaxLen;
    const py = yMid + r * halfH;
    profPoints.push(`${px.toFixed(1)},${py.toFixed(1)}`);
  }

  const arrowFracs = [-0.72, -0.36, 0, 0.36, 0.72];

  const handleInsert = () => {
    const expr = `dP_pipe := ${calc.lambda.toFixed(4)} * (${calc.Lm} m / (${calc.Dmm} mm)) * (${calc.rho} kg/m^3) * (${calc.v.toFixed(3)} m/s)^2 / 2`;
    onInsertExpression(expr);
    onClose();
  };

  return (
    <div className="om-modal-backdrop" onMouseDown={onClose}>
      <div
        className="om-modal om-pipe-modal"
        role="dialog"
        aria-modal="true"
        aria-label={t("pipe.title")}
        onMouseDown={(e) => e.stopPropagation()}
      >
        <div className="om-modal-header">
          <h3>{t("pipe.title")}</h3>
          <button type="button" className="om-mini-btn" aria-label="Закрыть" onClick={onClose}>
            <CloseIcon />
          </button>
        </div>

        <div className="om-mohr-controls">
          <label className="om-inline-field">
            <span>{lang === "en" ? "Fluid:" : "Среда:"}</span>
            <select
              className="om-select"
              aria-label="Рабочая среда"
              value={fluidId}
              onChange={(e) => setFluidId(e.target.value)}
            >
              {FLUID_PRESETS.map((f) => (
                <option key={f.id} value={f.id}>
                  {lang === "en" ? f.labelEn : f.labelRu}
                </option>
              ))}
            </select>
          </label>
          <label className="om-inline-field">
            <span>{lang === "en" ? "Pipe:" : "Труба:"}</span>
            <select
              className="om-select"
              aria-label="Шероховатость трубы"
              value={roughId}
              onChange={(e) => handleRoughnessPreset(e.target.value)}
            >
              {ROUGHNESS_PRESETS.map((r) => (
                <option key={r.id} value={r.id}>
                  {lang === "en" ? r.labelEn : r.labelRu}
                </option>
              ))}
            </select>
          </label>
          <label className="om-inline-field">
            <span>ε (мм):</span>
            <input
              type="number"
              step="any"
              className="om-mini-input om-mohr-num"
              aria-label="Эквивалентная шероховатость eps (мм)"
              value={epsStr}
              onChange={(e) => setEpsStr(e.target.value)}
            />
          </label>
          <label className="om-inline-field">
            <span>Q (м³/ч):</span>
            <input
              type="number"
              step="any"
              className="om-mini-input om-mohr-num"
              aria-label="Расход Q (м3/ч)"
              value={QStr}
              onChange={(e) => setQStr(e.target.value)}
            />
          </label>
          <label className="om-inline-field">
            <span>D (мм):</span>
            <input
              type="number"
              step="any"
              className="om-mini-input om-mohr-num"
              aria-label="Внутренний диаметр D (мм)"
              value={DStr}
              onChange={(e) => setDStr(e.target.value)}
            />
          </label>
          <label className="om-inline-field">
            <span>L (м):</span>
            <input
              type="number"
              step="any"
              className="om-mini-input om-mohr-num"
              aria-label="Длина участка L (м)"
              value={LStr}
              onChange={(e) => setLStr(e.target.value)}
            />
          </label>
        </div>

        <div className="om-pipe-svg-wrap">
          <svg
            viewBox={`0 0 ${svgW} ${svgH}`}
            width="100%"
            height="228"
            data-testid="pipe-svg"
            role="img"
            aria-label="Схема гидравлического расчёта трубопровода (Дарси-Вейсбах, линия напора и профиль скорости)"
          >
            <rect x="0" y="0" width={svgW} height={svgH} fill="#ffffff" />

            {/* Piezometer risers at xP1 (H1) and xP2 (H2) */}
            <rect x={xP1 - 4} y={yH1 - 8} width="8" height={yPipeTop - (yH1 - 8)} fill="#ffffff" stroke="#111827" strokeWidth="1.1" />
            <rect x={xP2 - 4} y={yH1 - 8} width="8" height={yPipeTop - (yH1 - 8)} fill="#ffffff" stroke="#111827" strokeWidth="1.1" />

            {/* Piezometric water level ticks */}
            <line x1={xP1 - 10} y1={yH1} x2={xP1 + 10} y2={yH1} stroke="#111827" strokeWidth="1.4" />
            <line x1={xP2 - 10} y1={yH2} x2={xP2 + 10} y2={yH2} stroke="#111827" strokeWidth="1.4" />
            <text x={xP1 - 14} y={yH1 + 4} textAnchor="end" fontSize="10.5" fontWeight="700" fontFamily="Consolas, monospace" fill="#111827">
              H<tspan dy="2" fontSize="8">1</tspan>
            </text>
            <text x={xP2 - 14} y={yH2 + 4} textAnchor="end" fontSize="10.5" fontWeight="700" fontFamily="Consolas, monospace" fill="#111827">
              H<tspan dy="2" fontSize="8">2</tspan>
            </text>

            {/* Reference horizontal line from H1 and Hydraulic Grade Line H1 -> H2 */}
            <line x1={xP1} y1={yH1} x2={xP2 + 44} y2={yH1} stroke="#9ca3af" strokeWidth="0.9" strokeDasharray="4 3" />
            <line x1={xP2 + 10} y1={yH2} x2={xP2 + 44} y2={yH2} stroke="#9ca3af" strokeWidth="0.9" strokeDasharray="4 3" />
            <line x1={xP1} y1={yH1} x2={xP2} y2={yH2} stroke="#111827" strokeWidth="1.5" strokeDasharray="8 3" />
            <text
              x={(xP1 + xP2) / 2}
              y={(yH1 + yH2) / 2 - 10}
              textAnchor="middle"
              fontSize="10"
              fontWeight="700"
              fontFamily="Consolas, monospace"
              fill="#374151"
            >
              H₁ → H₂ (линия напора)
            </text>

            {/* Head loss h_f dimension on the right */}
            <line x1={xP2 + 36} y1={yH1} x2={xP2 + 36} y2={yH2} stroke="#111827" strokeWidth="1.1" />
            <polygon points={`${xP2 + 36},${yH1} ${xP2 + 33},${yH1 + 7} ${xP2 + 39},${yH1 + 7}`} fill="#111827" />
            <polygon points={`${xP2 + 36},${yH2} ${xP2 + 33},${yH2 - 7} ${xP2 + 39},${yH2 - 7}`} fill="#111827" />
            <text x={xP2 + 44} y={(yH1 + yH2) / 2 - 1} fontSize="10.5" fontWeight="700" fontFamily="Consolas, monospace" fill="#111827">
              h<tspan dy="2" fontSize="8">f</tspan><tspan dy="-2"> = {fmt(calc.hf)} м</tspan>
            </text>
            <text x={xP2 + 44} y={(yH1 + yH2) / 2 + 14} fontSize="10" fontFamily="Consolas, monospace" fill="#374151">
              ΔP = {fmt(calc.dP_kPa, 1)} кПа
            </text>

            {/* Pipe walls (monochrome double-line) */}
            <rect x={xPipeL} y={yPipeTop - 4} width={xPipeR - xPipeL} height="4" fill="#ffffff" stroke="#111827" strokeWidth="1.4" />
            <rect x={xPipeL} y={yPipeBot} width={xPipeR - xPipeL} height="4" fill="#ffffff" stroke="#111827" strokeWidth="1.4" />
            {/* Pipe centerline */}
            <line
              x1={xPipeL - 10}
              y1={yMid}
              x2={xPipeR + 14}
              y2={yMid}
              stroke="#9ca3af"
              strokeWidth="0.9"
              strokeDasharray="10 3 2 3"
            />

            {/* Inlet flow direction arrow Q */}
            <line x1={26} y1={yMid} x2={68} y2={yMid} stroke="#111827" strokeWidth="1.8" />
            <polygon points={`72,${yMid} 63,${yMid - 4.5} 63,${yMid + 4.5}`} fill="#111827" />
            <text x={48} y={yMid - 10} textAnchor="middle" fontSize="10" fontWeight="700" fontFamily="Consolas, monospace" fill="#111827">
              Q={fmt(calc.Qm3h, 1)}
            </text>

            {/* Diameter D dimension at left pipe end */}
            <line x1={xPipeL} y1={yPipeTop} x2={xPipeL - 22} y2={yPipeTop} stroke="#4b5563" strokeWidth="0.8" />
            <line x1={xPipeL} y1={yPipeBot} x2={xPipeL - 22} y2={yPipeBot} stroke="#4b5563" strokeWidth="0.8" />
            <line x1={xPipeL - 16} y1={yPipeTop} x2={xPipeL - 16} y2={yPipeBot} stroke="#111827" strokeWidth="1.0" />
            <polygon points={`${xPipeL - 16},${yPipeTop} ${xPipeL - 19},${yPipeTop + 6} ${xPipeL - 13},${yPipeTop + 6}`} fill="#111827" />
            <polygon points={`${xPipeL - 16},${yPipeBot} ${xPipeL - 19},${yPipeBot - 6} ${xPipeL - 13},${yPipeBot - 6}`} fill="#111827" />
            <text x={xPipeL - 24} y={yPipeBot + 16} textAnchor="end" fontSize="10.5" fontWeight="700" fontFamily="Consolas, monospace" fill="#111827">
              D = {fmt(calc.Dmm, 0)} мм
            </text>

            {/* Velocity profile u(r) inside pipe */}
            <line x1={xProfBase} y1={yPipeTop + 2} x2={xProfBase} y2={yPipeBot - 2} stroke="#4b5563" strokeWidth="1.0" />
            <polyline points={profPoints.join(" ")} fill="none" stroke="#111827" strokeWidth="1.8" />
            {arrowFracs.map((r, idx) => {
              const uNorm = calc.isLaminar
                ? Math.max(0, 1 - r * r)
                : Math.pow(Math.max(0, 1 - Math.abs(r)), 1 / 7);
              const tipX = xProfBase + uNorm * profMaxLen;
              const ay = yMid + r * halfH;
              return (
                <g key={`va-${idx}`}>
                  <line x1={xProfBase} y1={ay} x2={tipX - 3} y2={ay} stroke="#111827" strokeWidth="1.0" />
                  <polygon points={`${tipX},${ay} ${tipX - 5.5},${ay - 2.3} ${tipX - 5.5},${ay + 2.3}`} fill="#111827" />
                </g>
              );
            })}
            <text x={xPipeL + 95} y={yMid - 6} textAnchor="middle" fontSize="10.5" fontWeight="700" fontFamily="Consolas, monospace" fill="#111827">
              v = {fmt(calc.v, 2)} м/с
            </text>
            <text x={xPipeL + 95} y={yMid + 12} textAnchor="middle" fontSize="9.5" fontFamily="Consolas, monospace" fill="#374151">
              {calc.isLaminar ? "Ламинарный u(r)" : "Турбулентный u(r)"}
            </text>

            {/* Length L dimension at bottom */}
            <line x1={xP1} y1={yPipeBot + 5} x2={xP1} y2={svgH - 18} stroke="#4b5563" strokeWidth="0.8" />
            <line x1={xP2} y1={yPipeBot + 5} x2={xP2} y2={svgH - 18} stroke="#4b5563" strokeWidth="0.8" />
            <line x1={xP1} y1={svgH - 24} x2={xP2} y2={svgH - 24} stroke="#111827" strokeWidth="1.1" />
            <polygon points={`${xP1},${svgH - 24} ${xP1 + 7},${svgH - 27} ${xP1 + 7},${svgH - 21}`} fill="#111827" />
            <polygon points={`${xP2},${svgH - 24} ${xP2 - 7},${svgH - 27} ${xP2 - 7},${svgH - 21}`} fill="#111827" />
            <text x={(xP1 + xP2) / 2} y={svgH - 8} textAnchor="middle" fontSize="11" fontWeight="700" fontFamily="Consolas, monospace" fill="#111827">
              L = {fmt(calc.Lm, 1)} м
            </text>
          </svg>
        </div>

        <table className="om-eng-table" data-testid="pipe-results">
          <thead>
            <tr>
              <th>v (м/с)</th>
              <th>Re</th>
              <th>{lang === "en" ? "Regime" : "Режим"}</th>
              <th>λ</th>
              <th>h<sub>f</sub> (м)</th>
              <th>ΔP (кПа)</th>
              <th>P<sub>hyd</sub> (кВт)</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <td><strong>{fmt(calc.v, 2)}</strong></td>
              <td>{Math.round(calc.Re)}</td>
              <td>{lang === "en" ? calc.regimeEn : calc.regimeRu}</td>
              <td>{fmt(calc.lambda, 4)}</td>
              <td><strong>{fmt(calc.hf, 2)}</strong></td>
              <td><strong>{fmt(calc.dP_kPa, 2)}</strong></td>
              <td>{fmt(calc.P_hyd_kW, 3)}</td>
            </tr>
          </tbody>
        </table>

        <div className="om-modal-footer">
          <span className="om-hint">
            Дарси–Вейсбах (Хааланд) · ρ = {calc.rho} кг/м³ · ε/D = {(calc.epsMm / calc.Dmm).toFixed(5)}
          </span>
          <div style={{ display: "flex", gap: 6 }}>
            <button type="button" className="om-btn" onClick={onClose}>
              {lang === "en" ? "Close" : "Закрыть"}
            </button>
            <button type="button" className="om-btn om-btn-primary" onClick={handleInsert}>
              {t("pipe.insertBtn")}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
};
