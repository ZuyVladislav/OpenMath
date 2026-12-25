import React from "react";
import { useI18n } from "../i18n";

interface UnitsPaletteProps {
  onInsertLatex: (snippet: string) => void;
}

const OPERATORS = [
  { label: "a/b", title: "Fraction", latex: "\\frac{#0}{#?}" },
  { label: "√x", title: "Square root", latex: "\\sqrt{#0}" },
  { label: "ⁿ√x", title: "Nth root", latex: "\\sqrt[#?]{#0}" },
  { label: "xⁿ", title: "Power", latex: "^{#0}" },
  { label: "xᵢ", title: "Subscript", latex: "_{#0}" },
  { label: "∫", title: "Definite integral", latex: "\\int_{0}^{1} #0 \\,dx" },
  { label: "∑", title: "Summation", latex: "\\sum_{i=1}^{n} #0" },
  { label: "[M]", title: "2x2 Matrix", latex: "\\begin{bmatrix} 1 & 0 \\\\ 0 & 1 \\end{bmatrix}" },
  { label: ":=", title: "Define", latex: ":=" },
  { label: "→", title: "Symbolic", latex: "\\rightarrow " },
];

const GREEK = [
  { label: "α", latex: "\\alpha " },
  { label: "β", latex: "\\beta " },
  { label: "γ", latex: "\\gamma " },
  { label: "δ", latex: "\\delta " },
  { label: "ε", latex: "\\varepsilon " },
  { label: "η", latex: "\\eta " },
  { label: "θ", latex: "\\theta " },
  { label: "λ", latex: "\\lambda " },
  { label: "μ", latex: "\\mu " },
  { label: "π", latex: "\\pi " },
  { label: "ρ", latex: "\\rho " },
  { label: "σ", latex: "\\sigma " },
  { label: "τ", latex: "\\tau " },
  { label: "φ", latex: "\\varphi " },
  { label: "ω", latex: "\\omega " },
  { label: "Δ", latex: "\\Delta " },
];

const UNITS = [
  "mm", "cm", "m", "km",
  "N", "kN", "MN",
  "Pa", "kPa", "MPa", "GPa",
  "N*m", "kN*m",
  "W", "kW", "MW",
  "rpm", "rad/s", "deg",
  "kg", "kg/m^3", "s", "hour",
];

export const UnitsPalette: React.FC<UnitsPaletteProps> = ({ onInsertLatex }) => {
  const { t } = useI18n();
  return (
    <aside className="om-palette">
      <div className="om-palette-section">
        <div className="om-palette-title">{t("palette.operators")}</div>
        <div className="om-palette-grid">
          {OPERATORS.map((op) => (
            <button
              key={op.label}
              type="button"
              className="om-chip"
              title={op.title}
              onMouseDown={(e) => {
                e.preventDefault();
                onInsertLatex(op.latex);
              }}
            >
              {op.label}
            </button>
          ))}
        </div>
      </div>

      <div className="om-palette-section">
        <div className="om-palette-title">{t("palette.greek")}</div>
        <div className="om-palette-grid om-grid-4">
          {GREEK.map((g) => (
            <button
              key={g.label}
              type="button"
              className="om-chip"
              onMouseDown={(e) => {
                e.preventDefault();
                onInsertLatex(g.latex);
              }}
            >
              {g.label}
            </button>
          ))}
        </div>
      </div>

      <div className="om-palette-section">
        <div className="om-palette-title">{t("palette.units")}</div>
        <div className="om-palette-grid">
          {UNITS.map((u) => (
            <button
              key={u}
              type="button"
              className="om-chip om-chip-unit"
              onMouseDown={(e) => {
                e.preventDefault();
                onInsertLatex(`\\,\\mathrm{${u}}`);
              }}
            >
              {u}
            </button>
          ))}
        </div>
      </div>
    </aside>
  );
};
