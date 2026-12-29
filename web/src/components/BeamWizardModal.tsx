import { CloseIcon } from "./CloseIcon";
import React, { useEffect, useMemo, useState } from "react";
import { useI18n } from "../i18n";

export type BeamSchemeId = "ss_udl" | "ss_point" | "cant_udl" | "cant_point";

interface BeamWizardModalProps {
  onInsertExpression: (expr: string) => void;
  onClose: () => void;
}

const SCHEMES: Array<{ id: BeamSchemeId; labelRu: string; labelEn: string }> = [
  { id: "ss_udl", labelRu: "Шарнирная + распределённая q", labelEn: "Simply Supported + UDL q" },
  { id: "ss_point", labelRu: "Шарнирная + сила P в центре", labelEn: "Simply Supported + Mid Point P" },
  { id: "cant_udl", labelRu: "Консоль + распределённая q", labelEn: "Cantilever + UDL q" },
  { id: "cant_point", labelRu: "Консоль + сила P на конце", labelEn: "Cantilever + Tip Point P" },
];

function posNum(s: string, fallback: number): number {
  const v = Number(s.replace(",", "."));
  return Number.isFinite(v) && v > 0 ? v : fallback;
}

function fmt(v: number, digits = 2): string {
  if (!Number.isFinite(v)) return "—";
  return v.toFixed(digits);
}

export const BeamWizardModal: React.FC<BeamWizardModalProps> = ({
  onInsertExpression,
  onClose,
}) => {
  const { lang, t } = useI18n();
  const [scheme, setScheme] = useState<BeamSchemeId>("ss_udl");
  const [lStr, setLStr] = useState("6");
  const [loadStr, setLoadStr] = useState("12");
  const [eStr, setEStr] = useState("206");
  const [iStr, setIStr] = useState("2550");
  const [wStr, setWStr] = useState("232");

  const isUdl = scheme === "ss_udl" || scheme === "cant_udl";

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
    const L = posNum(lStr, 6);
    const loadVal = posNum(loadStr, isUdl ? 12 : 40);
    const E_GPa = posNum(eStr, 206);
    const I_cm4 = posNum(iStr, 2550);
    const W_cm3 = posNum(wStr, 232);

    const EI = E_GPa * 1e9 * (I_cm4 * 1e-8); // N*m^2
    const N = 60;
    const xs: number[] = [];
    const qs: number[] = []; // kN
    const ms: number[] = []; // kN*m
    const ws: number[] = []; // mm (positive downward)

    let RA = 0;
    let RB = 0;
    let Mmax = 0;
    let wMaxMm = 0;

    if (scheme === "ss_udl") {
      const q = loadVal; // kN/m
      const qN = q * 1e3;
      RA = (q * L) / 2;
      RB = RA;
      Mmax = (q * L * L) / 8;
      wMaxMm = ((5 * qN * L ** 4) / (384 * EI)) * 1e3;
      for (let i = 0; i <= N; i++) {
        const x = (L * i) / N;
        xs.push(x);
        qs.push(q * (L / 2 - x));
        ms.push((q * x * (L - x)) / 2);
        ws.push(((qN * x * (L ** 3 - 2 * L * x * x + x ** 3)) / (24 * EI)) * 1e3);
      }
    } else if (scheme === "ss_point") {
      const P = loadVal; // kN
      const PN = P * 1e3;
      RA = P / 2;
      RB = P / 2;
      Mmax = (P * L) / 4;
      wMaxMm = ((PN * L ** 3) / (48 * EI)) * 1e3;
      for (let i = 0; i <= N; i++) {
        const x = (L * i) / N;
        xs.push(x);
        qs.push(i < N / 2 ? P / 2 : i > N / 2 ? -P / 2 : 0);
        const xr = x <= L / 2 ? x : L - x;
        ms.push((P * xr) / 2);
        ws.push(((PN * xr * (3 * L * L - 4 * xr * xr)) / (48 * EI)) * 1e3);
      }
    } else if (scheme === "cant_udl") {
      const q = loadVal;
      const qN = q * 1e3;
      RA = q * L;
      RB = 0;
      Mmax = (q * L * L) / 2;
      wMaxMm = ((qN * L ** 4) / (8 * EI)) * 1e3;
      for (let i = 0; i <= N; i++) {
        const x = (L * i) / N;
        const rem = L - x;
        xs.push(x);
        qs.push(q * rem);
        ms.push(-(q * rem * rem) / 2);
        ws.push(((qN * x * x * (6 * L * L - 4 * L * x + x * x)) / (24 * EI)) * 1e3);
      }
    } else {
      // cant_point
      const P = loadVal;
      const PN = P * 1e3;
      RA = P;
      RB = 0;
      Mmax = P * L;
      wMaxMm = ((PN * L ** 3) / (3 * EI)) * 1e3;
      for (let i = 0; i <= N; i++) {
        const x = (L * i) / N;
        xs.push(x);
        qs.push(P);
        ms.push(-P * (L - x));
        ws.push(((PN * x * x * (3 * L - x)) / (6 * EI)) * 1e3);
      }
    }

    const sigmaMaxMPa = (Mmax * 1e3) / W_cm3;
    const spanRatio = wMaxMm > 1e-9 ? Math.round((L * 1000) / wMaxMm) : 9999;

    return {
      L,
      loadVal,
      E_GPa,
      I_cm4,
      W_cm3,
      RA,
      RB,
      Mmax,
      sigmaMaxMPa,
      wMaxMm,
      spanRatio,
      xs,
      qs,
      ms,
      ws,
    };
  }, [scheme, lStr, loadStr, eStr, iStr, wStr, isUdl]);

  const svgW = 640;
  const svgH = 92;
  const padL = 64;
  const padR = 32;
  const plotW = svgW - padL - padR;

  const renderDiagramSvg = (
    testId: string,
    title: string,
    unit: string,
    vals: number[],
    invertDown: boolean,
    peakText: string
  ) => {
    const baseY = 48;
    const ampPx = 30;
    const maxAbs = Math.max(1e-6, ...vals.map((v) => Math.abs(v)));
    const pts = calc.xs.map((x, idx) => {
      const px = padL + (x / calc.L) * plotW;
      const sign = invertDown ? 1 : -1;
      const py = baseY + sign * (vals[idx] / maxAbs) * ampPx;
      return [px, py] as const;
    });
    const polyLine = pts.map(([px, py]) => `${px.toFixed(1)},${py.toFixed(1)}`).join(" ");
    const areaPoly = `${padL},${baseY} ${polyLine} ${(padL + plotW).toFixed(1)},${baseY}`;

    return (
      <div className="om-beam-svg-card">
        <svg
          viewBox={`0 0 ${svgW} ${svgH}`}
          width="100%"
          height="88"
          data-testid={testId}
          role="img"
          aria-label={title}
        >
          <rect x="0" y="0" width={svgW} height={svgH} fill="#ffffff" />
          <text
            x="8"
            y="16"
            fontSize="11"
            fontWeight="700"
            fontFamily="Consolas, monospace"
            fill="#111827"
          >
            {title}
          </text>
          <text
            x="8"
            y="30"
            fontSize="10"
            fontFamily="Consolas, monospace"
            fill="#4b5563"
          >
            [{unit}]
          </text>

          {/* Baseline axis */}
          <line x1={padL} y1={baseY} x2={padL + plotW} y2={baseY} stroke="#111827" strokeWidth="1.2" />

          {/* Supports markers */}
          {scheme === "ss_udl" || scheme === "ss_point" ? (
            <>
              <polygon
                points={`${padL},${baseY} ${padL - 5},${baseY + 8} ${padL + 5},${baseY + 8}`}
                fill="none"
                stroke="#374151"
                strokeWidth="1.1"
              />
              <polygon
                points={`${padL + plotW},${baseY} ${padL + plotW - 5},${baseY + 8} ${padL + plotW + 5},${baseY + 8}`}
                fill="none"
                stroke="#374151"
                strokeWidth="1.1"
              />
            </>
          ) : (
            <line
              x1={padL}
              y1={baseY - 14}
              x2={padL}
              y2={baseY + 14}
              stroke="#111827"
              strokeWidth="2.6"
            />
          )}

          {/* Ordinate hatching */}
          <polygon points={areaPoly} fill="#f3f4f6" stroke="none" />
          {pts.filter((_, idx) => idx % 4 === 0).map(([px, py], k) => (
            <line
              key={k}
              x1={px}
              y1={baseY}
              x2={px}
              y2={py}
              stroke="#9ca3af"
              strokeWidth="0.7"
            />
          ))}

          {/* Main curve */}
          <polyline points={polyLine} fill="none" stroke="#111827" strokeWidth="1.9" />

          {/* Peak readout */}
          <text
            x={svgW - 10}
            y="16"
            textAnchor="end"
            fontSize="10.5"
            fontWeight="700"
            fontFamily="Consolas, monospace"
            fill="#111827"
          >
            {peakText}
          </text>
        </svg>
      </div>
    );
  };

  const handleInsert = () => {
    let expr = "";
    if (scheme === "ss_udl") {
      expr = `M_max_beam := (${calc.loadVal} kN/m) * (${calc.L} m)^2 / 8`;
    } else if (scheme === "ss_point") {
      expr = `M_max_beam := (${calc.loadVal} kN) * (${calc.L} m) / 4`;
    } else if (scheme === "cant_udl") {
      expr = `M_max_beam := (${calc.loadVal} kN/m) * (${calc.L} m)^2 / 2`;
    } else {
      expr = `M_max_beam := (${calc.loadVal} kN) * (${calc.L} m)`;
    }
    onInsertExpression(expr);
    onClose();
  };

  return (
    <div className="om-modal-backdrop" onMouseDown={onClose}>
      <div
        className="om-modal om-beam-modal"
        role="dialog"
        aria-modal="true"
        aria-label={t("beam.title")}
        onMouseDown={(e) => e.stopPropagation()}
      >
        <div className="om-modal-header">
          <h3>{t("beam.title")}</h3>
          <button type="button" className="om-mini-btn" aria-label="Закрыть" onClick={onClose}>
            <CloseIcon />
          </button>
        </div>

        <div className="om-sec-tabs" role="tablist" aria-label="Расчётная схема балки">
          {SCHEMES.map((sc) => (
            <button
              key={sc.id}
              type="button"
              role="tab"
              aria-selected={scheme === sc.id}
              className={`om-fn-cat-btn ${scheme === sc.id ? "om-fn-cat-active" : ""}`}
              onClick={() => {
                setScheme(sc.id);
                if ((sc.id === "ss_point" || sc.id === "cant_point") && isUdl) {
                  setLoadStr("40");
                } else if ((sc.id === "ss_udl" || sc.id === "cant_udl") && !isUdl) {
                  setLoadStr("12");
                }
              }}
            >
              {lang === "en" ? sc.labelEn : sc.labelRu}
            </button>
          ))}
        </div>

        <div className="om-mohr-controls">
          <label className="om-inline-field">
            <span>L (м):</span>
            <input
              type="number"
              step="any"
              className="om-mini-input om-mohr-num"
              aria-label="L (м)"
              value={lStr}
              onChange={(e) => setLStr(e.target.value)}
            />
          </label>
          <label className="om-inline-field">
            <span>{isUdl ? "q (кН/м):" : "P (кН):"}</span>
            <input
              type="number"
              step="any"
              className="om-mini-input om-mohr-num"
              aria-label={isUdl ? "q (кН/м)" : "P (кН)"}
              value={loadStr}
              onChange={(e) => setLoadStr(e.target.value)}
            />
          </label>
          <label className="om-inline-field">
            <span>E (ГПа):</span>
            <input
              type="number"
              step="any"
              className="om-mini-input om-mohr-num"
              aria-label="E (ГПа)"
              value={eStr}
              onChange={(e) => setEStr(e.target.value)}
            />
          </label>
          <label className="om-inline-field">
            <span>
              I (см<sup>4</sup>):
            </span>
            <input
              type="number"
              step="any"
              className="om-mini-input om-mohr-num"
              aria-label="I (см4)"
              value={iStr}
              onChange={(e) => setIStr(e.target.value)}
            />
          </label>
          <label className="om-inline-field">
            <span>
              W (см<sup>3</sup>):
            </span>
            <input
              type="number"
              step="any"
              className="om-mini-input om-mohr-num"
              aria-label="W (см3)"
              value={wStr}
              onChange={(e) => setWStr(e.target.value)}
            />
          </label>
        </div>

        <div className="om-beam-diagrams">
          {renderDiagramSvg(
            "beam-svg-q",
            "Q(x)",
            "кН",
            calc.qs,
            false,
            `|Qmax| = ${fmt(Math.max(calc.RA, calc.RB))} кН`
          )}
          {renderDiagramSvg(
            "beam-svg-m",
            "M(x)",
            "кН·м",
            calc.ms,
            false,
            `|Mmax| = ${fmt(calc.Mmax)} кН·м`
          )}
          {renderDiagramSvg(
            "beam-svg-w",
            "w(x)",
            "мм",
            calc.ws,
            true,
            `wmax = ${fmt(calc.wMaxMm)} мм (L/${calc.spanRatio})`
          )}
        </div>

        <table className="om-eng-table" data-testid="beam-results">
          <thead>
            <tr>
              <th>R<sub>A</sub> (кН)</th>
              <th>R<sub>B</sub> (кН)</th>
              <th>M<sub>max</sub> (кН·м)</th>
              <th>σ<sub>max</sub> (МПа)</th>
              <th>w<sub>max</sub> (мм)</th>
              <th>L / w<sub>max</sub></th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <td><strong>{fmt(calc.RA)}</strong></td>
              <td>{fmt(calc.RB)}</td>
              <td><strong>{fmt(calc.Mmax)}</strong></td>
              <td><strong>{fmt(calc.sigmaMaxMPa)}</strong></td>
              <td><strong>{fmt(calc.wMaxMm)}</strong></td>
              <td>L / {calc.spanRatio}</td>
            </tr>
          </tbody>
        </table>

        <div className="om-modal-footer">
          <span className="om-hint">
            {scheme === "ss_udl"
              ? "Mmax = q·L²/8 · wmax = 5·q·L⁴/(384·E·I)"
              : scheme === "ss_point"
                ? "Mmax = P·L/4 · wmax = P·L³/(48·E·I)"
                : scheme === "cant_udl"
                  ? "Mmax = q·L²/2 · wmax = q·L⁴/(8·E·I)"
                  : "Mmax = P·L · wmax = P·L³/(3·E·I)"}
          </span>
          <div style={{ display: "flex", gap: 6 }}>
            <button type="button" className="om-btn" onClick={onClose}>
              {lang === "en" ? "Close" : "Закрыть"}
            </button>
            <button type="button" className="om-btn om-btn-primary" onClick={handleInsert}>
              {t("beam.insertBtn")}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
};
