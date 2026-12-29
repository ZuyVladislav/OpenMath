import { CloseIcon } from "./CloseIcon";
import React, { useEffect, useMemo, useState } from "react";
import { useI18n } from "../i18n";

type JointTab = "bolts" | "weld";
type BoltClass = "5.8" | "8.8" | "10.9";
type ElectrodeType = "Э42" | "Э46" | "Э50";

interface JointWizardModalProps {
  onInsertExpression: (expr: string) => void;
  onClose: () => void;
}

const BOLT_DIAMS = [12, 16, 20, 24, 27, 30];
const BOLT_RBS: Record<BoltClass, number> = {
  "5.8": 210,
  "8.8": 320,
  "10.9": 400,
};
const ELECTRODE_RWF: Record<ElectrodeType, number> = {
  Э42: 180,
  Э46: 200,
  Э50: 215,
};

function pos(s: string, fallback: number): number {
  const v = Number(s.replace(",", "."));
  return Number.isFinite(v) && v > 0 ? v : fallback;
}

function fmt(v: number, digits = 2): string {
  if (!Number.isFinite(v)) return "—";
  return v.toFixed(digits);
}

export const JointWizardModal: React.FC<JointWizardModalProps> = ({
  onInsertExpression,
  onClose,
}) => {
  const { lang, t } = useI18n();
  const [tab, setTab] = useState<JointTab>("bolts");

  // Bolted joint state (SP 16.13330)
  const [boltD, setBoltD] = useState<number>(20);
  const [boltClass, setBoltClass] = useState<BoltClass>("8.8");
  const [nBoltsStr, setNBoltsStr] = useState("4");
  const [nPlanes, setNPlanes] = useState<1 | 2>(1);
  const [tPlateStr, setTPlateStr] = useState("12");
  const [nBoltLoadStr, setNBoltLoadStr] = useState("180");

  // Fillet weld state (SP 16.13330)
  const [kfStr, setKfStr] = useState("8");
  const [lwStr, setLwStr] = useState("160");
  const [nWelds, setNWelds] = useState<1 | 2 | 4>(2);
  const [electrode, setElectrode] = useState<ElectrodeType>("Э46");
  const [nWeldLoadStr, setNWeldLoadStr] = useState("240");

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

  const boltCalc = useMemo(() => {
    const nBolts = Math.max(1, Math.round(pos(nBoltsStr, 4)));
    const tPlate = pos(tPlateStr, 12);
    const loadKn = pos(nBoltLoadStr, 180);
    const rbs = BOLT_RBS[boltClass];
    const rbp = 475; // SP 16 C245/C255 bearing resistance MPa
    const gammaB = 0.9;
    const ab = (Math.PI * boltD * boltD) / 4; // mm^2
    const nBs = (nBolts * rbs * ab * nPlanes * gammaB) / 1000; // kN
    const nBp = (nBolts * rbp * boltD * tPlate * gammaB) / 1000; // kN
    const nCap = Math.min(nBs, nBp);
    const util = nCap > 0 ? loadKn / nCap : 99;
    const pass = util <= 1.0 + 1e-9;
    return { nBolts, tPlate, loadKn, rbs, nBs, nBp, nCap, util, pass };
  }, [boltD, boltClass, nBoltsStr, nPlanes, tPlateStr, nBoltLoadStr]);

  const weldCalc = useMemo(() => {
    const kf = pos(kfStr, 8);
    const lw = pos(lwStr, 160);
    const loadKn = pos(nWeldLoadStr, 240);
    const rwf = ELECTRODE_RWF[electrode];
    const rwz = 166; // C245/C255 fusion boundary resistance (0.45 * Run) MPa
    const betaF = 0.7;
    const betaZ = 1.0;
    const lEff = Math.max(10, lw - 10);
    const nWf = (nWelds * betaF * kf * lEff * rwf) / 1000; // kN
    const nWz = (nWelds * betaZ * kf * lEff * rwz) / 1000; // kN
    const nCap = Math.min(nWf, nWz);
    const util = nCap > 0 ? loadKn / nCap : 99;
    const sf = loadKn > 0 ? nCap / loadKn : 99;
    const pass = util <= 1.0 + 1e-9;
    return { kf, lw, lEff, loadKn, rwf, rwz, nWf, nWz, nCap, util, sf, pass };
  }, [kfStr, lwStr, nWelds, electrode, nWeldLoadStr]);

  const handleInsert = () => {
    if (tab === "bolts") {
      const expr = `util_bolts := sp16_bolt_group_check(${boltCalc.loadKn} kN, ${boltCalc.nBolts}, ${boltD} mm, "${boltClass}", ${boltCalc.tPlate} mm, 240 MPa, ${nPlanes}, "util")`;
      onInsertExpression(expr);
    } else {
      const expr = `N_weld_sp16 := ${nWelds} * weld_fillet_capacity(${weldCalc.kf} mm, ${weldCalc.lEff} mm, ${weldCalc.rwf} MPa, 0.7)`;
      onInsertExpression(expr);
    }
    onClose();
  };

  const boltPositions = useMemo(() => {
    const count = Math.min(12, Math.max(1, boltCalc.nBolts));
    const rows = count >= 4 ? 2 : 1;
    const cols = Math.ceil(count / rows);
    const pts: Array<{ x: number; y: number }> = [];
    const xStart = 215;
    const xSpan = Math.min(150, Math.max(40, (cols - 1) * 44));
    for (let i = 0; i < count; i++) {
      const r = Math.floor(i / cols);
      const c = i % cols;
      const x = cols === 1 ? xStart + 40 : xStart + (c / (cols - 1)) * xSpan;
      const y = rows === 1 ? 105 : r === 0 ? 82 : 128;
      pts.push({ x, y });
    }
    return pts;
  }, [boltCalc.nBolts]);

  return (
    <div className="om-modal-backdrop" onMouseDown={onClose}>
      <div
        className="om-modal om-joint-modal"
        role="dialog"
        aria-modal="true"
        aria-label={t("joint.title")}
        onMouseDown={(e) => e.stopPropagation()}
      >
        <div className="om-modal-header">
          <h3>{t("joint.title")}</h3>
          <button type="button" className="om-mini-btn" aria-label="Закрыть" onClick={onClose}>
            <CloseIcon />
          </button>
        </div>

        <div className="om-sec-tabs" role="tablist" aria-label="Тип соединения СП 16">
          <button
            type="button"
            role="tab"
            aria-selected={tab === "bolts"}
            className={`om-fn-cat-btn ${tab === "bolts" ? "om-fn-cat-active" : ""}`}
            onClick={() => setTab("bolts")}
          >
            {t("joint.tabBolts")}
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={tab === "weld"}
            className={`om-fn-cat-btn ${tab === "weld" ? "om-fn-cat-active" : ""}`}
            onClick={() => setTab("weld")}
          >
            {t("joint.tabWeld")}
          </button>
        </div>

        {tab === "bolts" ? (
          <>
            <div className="om-mohr-controls">
              <label className="om-inline-field">
                <span>Болт:</span>
                <select
                  className="om-select"
                  aria-label="Диаметр болта"
                  value={boltD}
                  onChange={(e) => setBoltD(Number(e.target.value))}
                >
                  {BOLT_DIAMS.map((d) => (
                    <option key={d} value={d}>
                      M{d}
                    </option>
                  ))}
                </select>
              </label>
              <label className="om-inline-field">
                <span>Класс:</span>
                <select
                  className="om-select"
                  aria-label="Класс прочности болта"
                  value={boltClass}
                  onChange={(e) => setBoltClass(e.target.value as BoltClass)}
                >
                  <option value="5.8">5.8</option>
                  <option value="8.8">8.8</option>
                  <option value="10.9">10.9</option>
                </select>
              </label>
              <label className="om-inline-field">
                <span>n шт.:</span>
                <input
                  type="number"
                  min={1}
                  max={24}
                  className="om-mini-input om-mohr-num"
                  aria-label="Число болтов"
                  value={nBoltsStr}
                  onChange={(e) => setNBoltsStr(e.target.value)}
                />
              </label>
              <label className="om-inline-field">
                <span>Срезов:</span>
                <select
                  className="om-select"
                  aria-label="Плоскостей среза"
                  value={nPlanes}
                  onChange={(e) => setNPlanes(Number(e.target.value) as 1 | 2)}
                >
                  <option value={1}>1 срез</option>
                  <option value={2}>2 среза</option>
                </select>
              </label>
              <label className="om-inline-field">
                <span>t (мм):</span>
                <input
                  type="number"
                  step="any"
                  className="om-mini-input om-mohr-num"
                  aria-label="Толщина элемента t (мм)"
                  value={tPlateStr}
                  onChange={(e) => setTPlateStr(e.target.value)}
                />
              </label>
              <label className="om-inline-field">
                <span>N (кН):</span>
                <input
                  type="number"
                  step="any"
                  className="om-mini-input om-mohr-num"
                  aria-label="Нагрузка N (кН)"
                  value={nBoltLoadStr}
                  onChange={(e) => setNBoltLoadStr(e.target.value)}
                />
              </label>
            </div>

            <div className="om-joint-svg-wrap">
              <svg
                viewBox="0 0 560 210"
                width="100%"
                height="200"
                data-testid="joint-svg"
                role="img"
                aria-label="Эскиз болтового стыка СП 16"
              >
                <defs>
                  <pattern
                    id="om-jnt-hatch"
                    width="7"
                    height="7"
                    patternTransform="rotate(45 0 0)"
                    patternUnits="userSpaceOnUse"
                  >
                    <line x1="0" y1="0" x2="0" y2="7" stroke="#4b5563" strokeWidth="0.8" />
                  </pattern>
                </defs>
                <rect x="0" y="0" width="560" height="210" fill="#ffffff" />

                {/* Left & right plates */}
                <rect x="70" y="54" width="110" height="102" fill="url(#om-jnt-hatch)" stroke="#111827" strokeWidth="1.6" />
                <rect x="180" y="46" width="230" height="118" fill="#ffffff" stroke="#111827" strokeWidth="1.8" />
                <rect x="410" y="54" width="80" height="102" fill="url(#om-jnt-hatch)" stroke="#111827" strokeWidth="1.6" />

                {/* Centerline */}
                <line x1="40" y1="105" x2="520" y2="105" stroke="#6b7280" strokeWidth="0.9" strokeDasharray="10 3 2 3" />

                {/* Bolts */}
                {boltPositions.map((pt, idx) => (
                  <g key={idx}>
                    <circle cx={pt.x} cy={pt.y} r="9" fill="#ffffff" stroke="#111827" strokeWidth="1.6" />
                    <circle cx={pt.x} cy={pt.y} r="4.5" fill="none" stroke="#374151" strokeWidth="1" />
                    <line x1={pt.x - 13} y1={pt.y} x2={pt.x + 13} y2={pt.y} stroke="#6b7280" strokeWidth="0.7" />
                    <line x1={pt.x} y1={pt.y - 13} x2={pt.x} y2={pt.y + 13} stroke="#6b7280" strokeWidth="0.7" />
                  </g>
                ))}

                {/* Force vectors N */}
                <line x1="65" y1="105" x2="22" y2="105" stroke="#111827" strokeWidth="2.2" />
                <polygon points="18,105 28,100 28,110" fill="#111827" />
                <text x="18" y="92" fontSize="11" fontWeight="700" fontFamily="Consolas, monospace" fill="#111827">
                  N={fmt(boltCalc.loadKn, 0)} кН
                </text>

                <line x1="495" y1="105" x2="538" y2="105" stroke="#111827" strokeWidth="2.2" />
                <polygon points="542,105 532,100 532,110" fill="#111827" />
                <text x="542" y="92" textAnchor="end" fontSize="11" fontWeight="700" fontFamily="Consolas, monospace" fill="#111827">
                  N={fmt(boltCalc.loadKn, 0)} кН
                </text>

                <text x="295" y="28" textAnchor="middle" fontSize="11" fontWeight="700" fontFamily="Consolas, monospace" fill="#111827">
                  {boltCalc.nBolts}×M{boltD} (кл. {boltClass}) · {nPlanes} {nPlanes === 1 ? "срез" : "среза"} · t = {boltCalc.tPlate} мм
                </text>
                <text x="295" y="190" textAnchor="middle" fontSize="10.5" fontFamily="Consolas, monospace" fill="#374151">
                  СП 16.13330 п. 14.2 · N_bs = {fmt(boltCalc.nBs, 1)} кН · N_bp = {fmt(boltCalc.nBp, 1)} кН
                </text>
              </svg>
            </div>

            <table className="om-eng-table" data-testid="joint-results">
              <thead>
                <tr>
                  <th>N_bs срез (кН)</th>
                  <th>N_bp смятие (кН)</th>
                  <th>N_cap (кН)</th>
                  <th>К_исп (util)</th>
                  <th>Статус СП 16</th>
                </tr>
              </thead>
              <tbody>
                <tr>
                  <td><strong>{fmt(boltCalc.nBs)}</strong></td>
                  <td><strong>{fmt(boltCalc.nBp)}</strong></td>
                  <td><strong>{fmt(boltCalc.nCap)}</strong></td>
                  <td><strong>{(boltCalc.util * 100).toFixed(1)}%</strong> ({fmt(boltCalc.util, 3)})</td>
                  <td>
                    <span className={boltCalc.pass ? "om-joint-pass" : "om-joint-fail"}>
                      {boltCalc.pass ? "PASS" : "FAIL"}
                    </span>
                  </td>
                </tr>
              </tbody>
            </table>
          </>
        ) : (
          <>
            <div className="om-mohr-controls">
              <label className="om-inline-field">
                <span>
                  k<sub>f</sub> (мм):
                </span>
                <input
                  type="number"
                  step="any"
                  className="om-mini-input om-mohr-num"
                  aria-label="Катет шва kf (мм)"
                  value={kfStr}
                  onChange={(e) => setKfStr(e.target.value)}
                />
              </label>
              <label className="om-inline-field">
                <span>
                  l<sub>w</sub> (мм):
                </span>
                <input
                  type="number"
                  step="any"
                  className="om-mini-input om-mohr-num"
                  aria-label="Длина шва lw (мм)"
                  value={lwStr}
                  onChange={(e) => setLwStr(e.target.value)}
                />
              </label>
              <label className="om-inline-field">
                <span>Швов:</span>
                <select
                  className="om-select"
                  aria-label="Число швов"
                  value={nWelds}
                  onChange={(e) => setNWelds(Number(e.target.value) as 1 | 2 | 4)}
                >
                  <option value={1}>1 шов</option>
                  <option value={2}>2 шва</option>
                  <option value={4}>4 шва</option>
                </select>
              </label>
              <label className="om-inline-field">
                <span>Электрод:</span>
                <select
                  className="om-select"
                  aria-label="Электрод"
                  value={electrode}
                  onChange={(e) => setElectrode(e.target.value as ElectrodeType)}
                >
                  <option value="Э42">Э42 (Rwf=180)</option>
                  <option value="Э46">Э46 (Rwf=200)</option>
                  <option value="Э50">Э50 (Rwf=215)</option>
                </select>
              </label>
              <label className="om-inline-field">
                <span>N (кН):</span>
                <input
                  type="number"
                  step="any"
                  className="om-mini-input om-mohr-num"
                  aria-label="Нагрузка на шов N (кН)"
                  value={nWeldLoadStr}
                  onChange={(e) => setNWeldLoadStr(e.target.value)}
                />
              </label>
            </div>

            <div className="om-joint-svg-wrap">
              <svg
                viewBox="0 0 560 210"
                width="100%"
                height="200"
                data-testid="joint-svg"
                role="img"
                aria-label="Схема углового сварного шва СП 16"
              >
                <defs>
                  <pattern
                    id="om-wld-hatch"
                    width="7"
                    height="7"
                    patternTransform="rotate(45 0 0)"
                    patternUnits="userSpaceOnUse"
                  >
                    <line x1="0" y1="0" x2="0" y2="7" stroke="#4b5563" strokeWidth="0.8" />
                  </pattern>
                </defs>
                <rect x="0" y="0" width="560" height="210" fill="#ffffff" />

                {/* Base plate (horizontal) & web plate (vertical) */}
                <rect x="120" y="138" width="320" height="30" fill="url(#om-wld-hatch)" stroke="#111827" strokeWidth="1.6" />
                <rect x="242" y="34" width="28" height="104" fill="url(#om-wld-hatch)" stroke="#111827" strokeWidth="1.6" />

                {/* Fillet weld triangle (right side & left side if >= 2 welds) */}
                <polygon points="270,138 270,86 322,138" fill="#e5e7eb" stroke="#111827" strokeWidth="1.9" />
                {nWelds >= 2 && (
                  <polygon points="242,138 242,86 190,138" fill="#e5e7eb" stroke="#111827" strokeWidth="1.9" />
                )}

                {/* Throat beta_f * kf dashed line */}
                <line x1="270" y1="138" x2="296" y2="112" stroke="#111827" strokeWidth="1.3" strokeDasharray="4 2" />
                <text x="304" y="108" fontSize="10.5" fontWeight="700" fontFamily="Consolas, monospace" fill="#111827">
                  β_f·k_f = {fmt(0.7 * weldCalc.kf, 1)} мм
                </text>

                {/* Leg kf dimension */}
                <line x1="270" y1="180" x2="322" y2="180" stroke="#111827" strokeWidth="1" />
                <line x1="270" y1="168" x2="270" y2="185" stroke="#6b7280" strokeWidth="0.8" />
                <line x1="322" y1="142" x2="322" y2="185" stroke="#6b7280" strokeWidth="0.8" />
                <text x="296" y="196" textAnchor="middle" fontSize="10.5" fontWeight="700" fontFamily="Consolas, monospace" fill="#111827">
                  k_f = {weldCalc.kf} мм
                </text>

                <text x="280" y="20" textAnchor="middle" fontSize="11" fontWeight="700" fontFamily="Consolas, monospace" fill="#111827">
                  {nWelds}× шов k_f={weldCalc.kf} мм · l_w={weldCalc.lw} мм (l_eff={weldCalc.lEff} мм) · {electrode}
                </text>
              </svg>
            </div>

            <table className="om-eng-table" data-testid="joint-results">
              <thead>
                <tr>
                  <th>N_wf металл шва (кН)</th>
                  <th>N_wz граница сплавл. (кН)</th>
                  <th>N_cap (кН)</th>
                  <th>Запас / К_исп</th>
                  <th>Статус СП 16</th>
                </tr>
              </thead>
              <tbody>
                <tr>
                  <td><strong>{fmt(weldCalc.nWf)}</strong></td>
                  <td><strong>{fmt(weldCalc.nWz)}</strong></td>
                  <td><strong>{fmt(weldCalc.nCap)}</strong></td>
                  <td>
                    SF = {fmt(weldCalc.sf)} · <strong>{(weldCalc.util * 100).toFixed(1)}%</strong>
                  </td>
                  <td>
                    <span className={weldCalc.pass ? "om-joint-pass" : "om-joint-fail"}>
                      {weldCalc.pass ? "PASS" : "FAIL"}
                    </span>
                  </td>
                </tr>
              </tbody>
            </table>
          </>
        )}

        <div className="om-modal-footer">
          <span className="om-hint">
            СП 16.13330.2017 · Сталь С245/С255 (R<sub>y</sub> = 240 МПа)
          </span>
          <div style={{ display: "flex", gap: 6 }}>
            <button type="button" className="om-btn" onClick={onClose}>
              {lang === "en" ? "Close" : "Закрыть"}
            </button>
            <button type="button" className="om-btn om-btn-primary" onClick={handleInsert}>
              {t("joint.insertBtn")}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
};
