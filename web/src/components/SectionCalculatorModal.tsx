import { CloseIcon } from "./CloseIcon";
import React, { useEffect, useMemo, useState } from "react";
import { useI18n } from "../i18n";

export type SectionKind = "rect" | "ibeam" | "channel" | "pipe" | "box";

interface SectionCalculatorModalProps {
  onInsertExpression: (expr: string) => void;
  onClose: () => void;
}

interface SectionOption {
  id: SectionKind;
  labelRu: string;
  labelEn: string;
}

const SECTION_OPTIONS: SectionOption[] = [
  { id: "rect", labelRu: "Прямоугольник", labelEn: "Rectangle" },
  { id: "ibeam", labelRu: "Двутавр (I-beam)", labelEn: "I-Beam" },
  { id: "channel", labelRu: "Швеллер (U)", labelEn: "Channel (U)" },
  { id: "pipe", labelRu: "Круглая труба", labelEn: "Round Pipe" },
  { id: "box", labelRu: "Профильная труба (ГСП)", labelEn: "RHS / Box" },
];

const DEFAULT_DIMS: Record<SectionKind, { h: string; b: string; tw: string; tf: string; D: string; t: string }> = {
  rect: { h: "160", b: "80", tw: "6", tf: "10", D: "159", t: "6" },
  ibeam: { h: "200", b: "100", tw: "5.2", tf: "8.4", D: "159", t: "6" },
  channel: { h: "200", b: "76", tw: "5.2", tf: "9.0", D: "159", t: "6" },
  pipe: { h: "160", b: "160", tw: "6", tf: "10", D: "159", t: "6" },
  box: { h: "160", b: "120", tw: "6", tf: "6", D: "159", t: "6" },
};

function num(s: string, fallback: number): number {
  const v = Number(s.replace(",", "."));
  return Number.isFinite(v) && v > 0 ? v : fallback;
}

function fmt(v: number, digits = 2): string {
  if (!Number.isFinite(v)) return "—";
  return v.toFixed(digits);
}

export const SectionCalculatorModal: React.FC<SectionCalculatorModalProps> = ({
  onInsertExpression,
  onClose,
}) => {
  const { lang, t } = useI18n();
  const [kind, setKind] = useState<SectionKind>("ibeam");
  const [hStr, setHStr] = useState(DEFAULT_DIMS.ibeam.h);
  const [bStr, setBStr] = useState(DEFAULT_DIMS.ibeam.b);
  const [twStr, setTwStr] = useState(DEFAULT_DIMS.ibeam.tw);
  const [tfStr, setTfStr] = useState(DEFAULT_DIMS.ibeam.tf);
  const [dStr, setDStr] = useState(DEFAULT_DIMS.ibeam.D);
  const [tStr, setTStr] = useState(DEFAULT_DIMS.ibeam.t);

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

  const selectKind = (next: SectionKind) => {
    setKind(next);
    const d = DEFAULT_DIMS[next];
    setHStr(d.h);
    setBStr(d.b);
    setTwStr(d.tw);
    setTfStr(d.tf);
    setDStr(d.D);
    setTStr(d.t);
  };

  const calc = useMemo(() => {
    const h = num(hStr, 200);
    const b = num(bStr, 100);
    const tw = Math.min(num(twStr, 5.2), b * 0.9);
    const tf = Math.min(num(tfStr, 8.4), h * 0.45);
    const D = num(dStr, 159);
    const t = Math.min(num(tStr, 6), (kind === "pipe" ? D : Math.min(h, b)) * 0.48);

    let areaMm2 = 0;
    let ixMm4 = 0;
    let iyMm4 = 0;
    let wxMm3 = 0;
    let wyMm3 = 0;

    if (kind === "rect") {
      areaMm2 = b * h;
      ixMm4 = (b * h ** 3) / 12;
      iyMm4 = (h * b ** 3) / 12;
      wxMm3 = ixMm4 / (h / 2);
      wyMm3 = iyMm4 / (b / 2);
    } else if (kind === "ibeam") {
      const hw = Math.max(1, h - 2 * tf);
      areaMm2 = 2 * b * tf + hw * tw;
      ixMm4 = (b * h ** 3 - (b - tw) * hw ** 3) / 12;
      iyMm4 = (2 * tf * b ** 3 + hw * tw ** 3) / 12;
      wxMm3 = ixMm4 / (h / 2);
      wyMm3 = iyMm4 / (b / 2);
    } else if (kind === "channel") {
      const hw = Math.max(1, h - 2 * tf);
      areaMm2 = 2 * b * tf + hw * tw;
      const xc = (hw * tw * (tw / 2) + 2 * b * tf * (b / 2)) / areaMm2;
      ixMm4 = (b * h ** 3 - (b - tw) * hw ** 3) / 12;
      iyMm4 =
        (hw * tw ** 3) / 12 +
        hw * tw * (xc - tw / 2) ** 2 +
        2 * ((tf * b ** 3) / 12 + b * tf * (b / 2 - xc) ** 2);
      wxMm3 = ixMm4 / (h / 2);
      wyMm3 = iyMm4 / Math.max(xc, b - xc);
    } else if (kind === "pipe") {
      const dIn = Math.max(0, D - 2 * t);
      areaMm2 = (Math.PI * (D ** 2 - dIn ** 2)) / 4;
      ixMm4 = (Math.PI * (D ** 4 - dIn ** 4)) / 64;
      iyMm4 = ixMm4;
      wxMm3 = ixMm4 / (D / 2);
      wyMm3 = wxMm3;
    } else {
      // box (RHS / ГСП)
      const hi = Math.max(0, h - 2 * t);
      const bi = Math.max(0, b - 2 * t);
      areaMm2 = b * h - bi * hi;
      ixMm4 = (b * h ** 3 - bi * hi ** 3) / 12;
      iyMm4 = (h * b ** 3 - hi * bi ** 3) / 12;
      wxMm3 = ixMm4 / (h / 2);
      wyMm3 = iyMm4 / (b / 2);
    }

    const areaCm2 = areaMm2 / 100;
    const ixCm4 = ixMm4 / 1e4;
    const iyCm4 = iyMm4 / 1e4;
    const wxCm3 = wxMm3 / 1e3;
    const wyCm3 = wyMm3 / 1e3;
    const radXCm = areaCm2 > 0 ? Math.sqrt(ixCm4 / areaCm2) : 0;
    const radYCm = areaCm2 > 0 ? Math.sqrt(iyCm4 / areaCm2) : 0;
    const massKgM = areaCm2 * 0.785;

    return {
      h,
      b,
      tw,
      tf,
      D,
      t,
      areaCm2,
      ixCm4,
      iyCm4,
      wxCm3,
      wyCm3,
      radXCm,
      radYCm,
      massKgM,
    };
  }, [kind, hStr, bStr, twStr, tfStr, dStr, tStr]);

  // Monochrome engineering SVG drawing (360 x 240)
  const svgW = 360;
  const svgH = 240;
  const cx = 180;
  const cy = 122;
  const maxDrawW = 175;
  const maxDrawH = 148;
  const outerW = kind === "pipe" ? calc.D : calc.b;
  const outerH = kind === "pipe" ? calc.D : calc.h;
  const sc = Math.min(maxDrawW / Math.max(1, outerW), maxDrawH / Math.max(1, outerH));
  const wPx = outerW * sc;
  const hPx = outerH * sc;
  const x0 = cx - wPx / 2;
  const y0 = cy - hPx / 2;

  const renderProfileSvg = () => {
    if (kind === "rect") {
      return (
        <rect
          x={x0}
          y={y0}
          width={wPx}
          height={hPx}
          fill="url(#om-sec-hatch)"
          stroke="#111827"
          strokeWidth="1.8"
        />
      );
    }
    if (kind === "ibeam") {
      const tfPx = Math.max(4, calc.tf * sc);
      const twPx = Math.max(4, calc.tw * sc);
      const xw0 = cx - twPx / 2;
      const xw1 = cx + twPx / 2;
      const pts = [
        [x0, y0],
        [x0 + wPx, y0],
        [x0 + wPx, y0 + tfPx],
        [xw1, y0 + tfPx],
        [xw1, y0 + hPx - tfPx],
        [x0 + wPx, y0 + hPx - tfPx],
        [x0 + wPx, y0 + hPx],
        [x0, y0 + hPx],
        [x0, y0 + hPx - tfPx],
        [xw0, y0 + hPx - tfPx],
        [xw0, y0 + tfPx],
        [x0, y0 + tfPx],
      ]
        .map(([px, py]) => `${px.toFixed(1)},${py.toFixed(1)}`)
        .join(" ");
      return <polygon points={pts} fill="url(#om-sec-hatch)" stroke="#111827" strokeWidth="1.8" />;
    }
    if (kind === "channel") {
      const tfPx = Math.max(4, calc.tf * sc);
      const twPx = Math.max(4, calc.tw * sc);
      const pts = [
        [x0, y0],
        [x0 + wPx, y0],
        [x0 + wPx, y0 + tfPx],
        [x0 + twPx, y0 + tfPx],
        [x0 + twPx, y0 + hPx - tfPx],
        [x0 + wPx, y0 + hPx - tfPx],
        [x0 + wPx, y0 + hPx],
        [x0, y0 + hPx],
      ]
        .map(([px, py]) => `${px.toFixed(1)},${py.toFixed(1)}`)
        .join(" ");
      return <polygon points={pts} fill="url(#om-sec-hatch)" stroke="#111827" strokeWidth="1.8" />;
    }
    if (kind === "pipe") {
      const rOut = wPx / 2;
      const rIn = Math.max(2, ((calc.D - 2 * calc.t) / 2) * sc);
      return (
        <>
          <circle cx={cx} cy={cy} r={rOut} fill="url(#om-sec-hatch)" stroke="#111827" strokeWidth="1.8" />
          <circle cx={cx} cy={cy} r={rIn} fill="#ffffff" stroke="#111827" strokeWidth="1.6" />
        </>
      );
    }
    // box (ГСП)
    const tPx = Math.max(3, calc.t * sc);
    return (
      <>
        <rect
          x={x0}
          y={y0}
          width={wPx}
          height={hPx}
          fill="url(#om-sec-hatch)"
          stroke="#111827"
          strokeWidth="1.8"
        />
        <rect
          x={x0 + tPx}
          y={y0 + tPx}
          width={Math.max(2, wPx - 2 * tPx)}
          height={Math.max(2, hPx - 2 * tPx)}
          fill="#ffffff"
          stroke="#111827"
          strokeWidth="1.5"
        />
      </>
    );
  };

  const handleInsert = () => {
    const wxVal = Number(calc.wxCm3.toFixed(2));
    const expr = `W_x_sec := ${wxVal} cm^3`;
    onInsertExpression(expr);
    onClose();
  };

  return (
    <div className="om-modal-backdrop" onMouseDown={onClose}>
      <div
        className="om-modal om-sec-modal"
        role="dialog"
        aria-modal="true"
        aria-label={t("sec.title")}
        onMouseDown={(e) => e.stopPropagation()}
      >
        <div className="om-modal-header">
          <h3>{t("sec.title")}</h3>
          <button type="button" className="om-mini-btn" aria-label="Закрыть" onClick={onClose}>
            <CloseIcon />
          </button>
        </div>

        <div className="om-sec-tabs" role="tablist" aria-label="Тип инженерного сечения">
          {SECTION_OPTIONS.map((opt) => (
            <button
              key={opt.id}
              type="button"
              role="tab"
              aria-selected={kind === opt.id}
              className={`om-fn-cat-btn ${kind === opt.id ? "om-fn-cat-active" : ""}`}
              onClick={() => selectKind(opt.id)}
            >
              {lang === "en" ? opt.labelEn : opt.labelRu}
            </button>
          ))}
        </div>

        <div className="om-sec-body">
          <div className="om-sec-inputs">
            {kind === "pipe" ? (
              <>
                <label className="om-inline-field">
                  D (мм):
                  <input
                    type="number"
                    step="any"
                    className="om-mini-input om-mohr-num"
                    aria-label="D (мм)"
                    value={dStr}
                    onChange={(e) => setDStr(e.target.value)}
                  />
                </label>
                <label className="om-inline-field">
                  t (мм):
                  <input
                    type="number"
                    step="any"
                    className="om-mini-input om-mohr-num"
                    aria-label="t (мм)"
                    value={tStr}
                    onChange={(e) => setTStr(e.target.value)}
                  />
                </label>
              </>
            ) : (
              <>
                <label className="om-inline-field">
                  h (мм):
                  <input
                    type="number"
                    step="any"
                    className="om-mini-input om-mohr-num"
                    aria-label="h (мм)"
                    value={hStr}
                    onChange={(e) => setHStr(e.target.value)}
                  />
                </label>
                <label className="om-inline-field">
                  b (мм):
                  <input
                    type="number"
                    step="any"
                    className="om-mini-input om-mohr-num"
                    aria-label="b (мм)"
                    value={bStr}
                    onChange={(e) => setBStr(e.target.value)}
                  />
                </label>
                {(kind === "ibeam" || kind === "channel") && (
                  <>
                    <label className="om-inline-field">
                      <span>
                        t<sub>w</sub> (мм):
                      </span>
                      <input
                        type="number"
                        step="any"
                        className="om-mini-input om-mohr-num"
                        aria-label="tw (мм)"
                        value={twStr}
                        onChange={(e) => setTwStr(e.target.value)}
                      />
                    </label>
                    <label className="om-inline-field">
                      <span>
                        t<sub>f</sub> (мм):
                      </span>
                      <input
                        type="number"
                        step="any"
                        className="om-mini-input om-mohr-num"
                        aria-label="tf (мм)"
                        value={tfStr}
                        onChange={(e) => setTfStr(e.target.value)}
                      />
                    </label>
                  </>
                )}
                {kind === "box" && (
                  <label className="om-inline-field">
                    t (мм):
                    <input
                      type="number"
                      step="any"
                      className="om-mini-input om-mohr-num"
                      aria-label="t (мм)"
                      value={tStr}
                      onChange={(e) => setTStr(e.target.value)}
                    />
                  </label>
                )}
              </>
            )}
          </div>

          <div className="om-sec-svg-wrap">
            <svg
              viewBox={`0 0 ${svgW} ${svgH}`}
              width="100%"
              height="230"
              data-testid="section-svg"
              role="img"
              aria-label="Чертёж поперечного сечения"
            >
              <defs>
                <pattern
                  id="om-sec-hatch"
                  width="7"
                  height="7"
                  patternTransform="rotate(45 0 0)"
                  patternUnits="userSpaceOnUse"
                >
                  <line x1="0" y1="0" x2="0" y2="7" stroke="#374151" strokeWidth="0.9" />
                </pattern>
              </defs>
              <rect x="0" y="0" width={svgW} height={svgH} fill="#ffffff" />

              {/* Centerlines X-X and Y-Y */}
              <line
                x1={x0 - 24}
                y1={cy}
                x2={x0 + wPx + 24}
                y2={cy}
                stroke="#6b7280"
                strokeWidth="0.9"
                strokeDasharray="10 3 2 3"
              />
              <text x={x0 + wPx + 28} y={cy + 3} fontSize="10" fontFamily="Consolas, monospace" fill="#374151">
                X
              </text>
              <line
                x1={cx}
                y1={y0 - 20}
                x2={cx}
                y2={y0 + hPx + 20}
                stroke="#6b7280"
                strokeWidth="0.9"
                strokeDasharray="10 3 2 3"
              />
              <text x={cx + 5} y={y0 - 12} fontSize="10" fontFamily="Consolas, monospace" fill="#374151">
                Y
              </text>

              {renderProfileSvg()}

              {/* Width dimension line (top) */}
              <line x1={x0} y1={y0 - 22} x2={x0 + wPx} y2={y0 - 22} stroke="#111827" strokeWidth="0.9" />
              <line x1={x0} y1={y0 - 4} x2={x0} y2={y0 - 26} stroke="#6b7280" strokeWidth="0.7" />
              <line x1={x0 + wPx} y1={y0 - 4} x2={x0 + wPx} y2={y0 - 26} stroke="#6b7280" strokeWidth="0.7" />
              <text
                x={cx}
                y={y0 - 26}
                textAnchor="middle"
                fontSize="10.5"
                fontWeight="700"
                fontFamily="Consolas, monospace"
                fill="#111827"
              >
                {kind === "pipe" ? `Ø${fmt(calc.D, 0)}×${fmt(calc.t, 1)} мм` : `b = ${fmt(calc.b, 0)} мм`}
              </text>

              {/* Height dimension line (left) */}
              {kind !== "pipe" && (
                <>
                  <line x1={x0 - 22} y1={y0} x2={x0 - 22} y2={y0 + hPx} stroke="#111827" strokeWidth="0.9" />
                  <line x1={x0 - 4} y1={y0} x2={x0 - 26} y2={y0} stroke="#6b7280" strokeWidth="0.7" />
                  <line x1={x0 - 4} y1={y0 + hPx} x2={x0 - 26} y2={y0 + hPx} stroke="#6b7280" strokeWidth="0.7" />
                  <text
                    x={x0 - 27}
                    y={cy}
                    textAnchor="middle"
                    transform={`rotate(-90 ${x0 - 27} ${cy})`}
                    fontSize="10.5"
                    fontWeight="700"
                    fontFamily="Consolas, monospace"
                    fill="#111827"
                  >
                    h = {fmt(calc.h, 0)} мм
                  </text>
                </>
              )}
            </svg>
          </div>
        </div>

        <table className="om-eng-table" data-testid="section-results">
          <thead>
            <tr>
              <th>A (см²)</th>
              <th>I<sub>x</sub> (см⁴)</th>
              <th>I<sub>y</sub> (см⁴)</th>
              <th>W<sub>x</sub> (см³)</th>
              <th>W<sub>y</sub> (см³)</th>
              <th>i<sub>x</sub> (см)</th>
              <th>i<sub>y</sub> (см)</th>
              <th>m сталь (кг/м)</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <td><strong>{fmt(calc.areaCm2)}</strong></td>
              <td><strong>{fmt(calc.ixCm4)}</strong></td>
              <td>{fmt(calc.iyCm4)}</td>
              <td><strong>{fmt(calc.wxCm3)}</strong></td>
              <td>{fmt(calc.wyCm3)}</td>
              <td>{fmt(calc.radXCm)}</td>
              <td>{fmt(calc.radYCm)}</td>
              <td><strong>{fmt(calc.massKgM)}</strong></td>
            </tr>
          </tbody>
        </table>

        <div className="om-modal-footer">
          <span className="om-hint">
            ρ<sub>сталь</sub> = 7850 кг/м³ · W<sub>x</sub> = {fmt(calc.wxCm3)} см³ · I<sub>x</sub> = {fmt(calc.ixCm4)} см⁴
          </span>
          <div style={{ display: "flex", gap: 6 }}>
            <button type="button" className="om-btn" onClick={onClose}>
              {lang === "en" ? "Close" : "Закрыть"}
            </button>
            <button type="button" className="om-btn om-btn-primary" onClick={handleInsert}>
              {t("sec.insertBtn")}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
};
