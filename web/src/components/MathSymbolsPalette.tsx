import { CloseIcon } from "./CloseIcon";
import React, { useEffect, useState } from "react";
import { useI18n } from "../i18n";

export interface SymbolInsertItem {
  label: string;
  latex: string;
  expr: string;
  descRu: string;
  descEn: string;
  isConst?: boolean;
}

interface MathSymbolsPaletteProps {
  onInsert: (item: SymbolInsertItem) => void;
  onClose: () => void;
}

type SymTab = "greek" | "operators" | "constants";

const GREEK_SYMBOLS: SymbolInsertItem[] = [
  { label: "α", latex: "\\alpha", expr: "alpha", descRu: "Альфа", descEn: "Alpha" },
  { label: "β", latex: "\\beta", expr: "beta", descRu: "Бета", descEn: "Beta" },
  { label: "γ", latex: "\\gamma", expr: "gamma", descRu: "Гамма", descEn: "Gamma" },
  { label: "δ", latex: "\\delta", expr: "delta", descRu: "Дельта (строч.)", descEn: "Delta (lower)" },
  { label: "ε", latex: "\\varepsilon", expr: "epsilon", descRu: "Эпсилон", descEn: "Epsilon" },
  { label: "η", latex: "\\eta", expr: "eta", descRu: "Эта (КПД)", descEn: "Eta (efficiency)" },
  { label: "θ", latex: "\\theta", expr: "theta", descRu: "Тета (угол)", descEn: "Theta (angle)" },
  { label: "λ", latex: "\\lambda", expr: "lambda", descRu: "Лямбда", descEn: "Lambda" },
  { label: "μ", latex: "\\mu", expr: "mu", descRu: "Мю (трение/вязкость)", descEn: "Mu" },
  { label: "ν", latex: "\\nu", expr: "nu", descRu: "Ню (Пуассон)", descEn: "Nu (Poisson)" },
  { label: "π", latex: "\\pi", expr: "pi", descRu: "Число пи", descEn: "Pi" },
  { label: "ρ", latex: "\\rho", expr: "rho", descRu: "Ро (плотность)", descEn: "Rho (density)" },
  { label: "σ", latex: "\\sigma", expr: "sigma", descRu: "Сигма (напряжение)", descEn: "Sigma (stress)" },
  { label: "τ", latex: "\\tau", expr: "tau", descRu: "Тау (касательное)", descEn: "Tau (shear)" },
  { label: "φ", latex: "\\varphi", expr: "phi", descRu: "Фи (устойчивость)", descEn: "Phi" },
  { label: "ω", latex: "\\omega", expr: "omega", descRu: "Омега (угловая частота)", descEn: "Omega (angular freq)" },
  { label: "Δ", latex: "\\Delta", expr: "Delta", descRu: "Дельта (приращение)", descEn: "Delta (increment)" },
  { label: "Σ", latex: "\\Sigma", expr: "Sigma", descRu: "Сигма (сумма)", descEn: "Sigma (sum)" },
  { label: "Ω", latex: "\\Omega", expr: "Omega", descRu: "Омега (Ом)", descEn: "Omega (Ohm)" },
  { label: "Φ", latex: "\\Phi", expr: "Phi", descRu: "Фи (поток)", descEn: "Phi (flux)" },
];

const OPERATOR_SYMBOLS: SymbolInsertItem[] = [
  { label: ":=", latex: ":=", expr: " := ", descRu: "Присваивание", descEn: "Definition" },
  { label: "√", latex: "\\sqrt{#0}", expr: "sqrt(x)", descRu: "Квадратный корень", descEn: "Square root" },
  { label: "^2", latex: "^{2}", expr: "^2", descRu: "Возведение в квадрат", descEn: "Square power" },
  { label: "∫", latex: "\\int_{0}^{1} #0\\,dx", expr: "integrate(x^2, x, 0, 1)", descRu: "Определённый интеграл", descEn: "Definite integral" },
  { label: "d/dx", latex: "\\frac{d}{dx}\\left(#0\\right)", expr: "diff(x^3, x)", descRu: "Производная по x", descEn: "Derivative d/dx" },
  { label: "Σ", latex: "\\sum_{i=1}^{n} #0", expr: "summation(i, i, 1, 10)", descRu: "Суммирование ряда", descEn: "Summation" },
  { label: "≤", latex: "\\le", expr: " <= ", descRu: "Меньше или равно", descEn: "Less or equal" },
  { label: "≥", latex: "\\ge", expr: " >= ", descRu: "Больше или равно", descEn: "Greater or equal" },
  { label: "≠", latex: "\\ne", expr: " != ", descRu: "Не равно", descEn: "Not equal" },
  { label: "±", latex: "\\pm", expr: " +- ", descRu: "Плюс-минус (допуск)", descEn: "Plus-minus" },
  { label: "°", latex: "^{\\circ}", expr: " deg", descRu: "Градусы", descEn: "Degrees" },
  { label: "∞", latex: "\\infty", expr: "inf", descRu: "Бесконечность", descEn: "Infinity" },
  { label: "->", latex: "\\to", expr: " -> ", descRu: "Символьный вывод (->)", descEn: "Symbolic evaluation" },
];

const CONSTANT_SYMBOLS: SymbolInsertItem[] = [
  {
    label: "g",
    latex: "g_0 := 9.80665\\,\\mathrm{m/s^2}",
    expr: "g_0 := 9.80665 m/s^2",
    descRu: "Ускорение свободного падения (9.80665 м/с²)",
    descEn: "Standard gravity (9.80665 m/s²)",
    isConst: true,
  },
  {
    label: "pi",
    latex: "\\pi",
    expr: "pi_val := pi",
    descRu: "Математическая константа π ≈ 3.141593",
    descEn: "Archimedes constant π ≈ 3.141593",
    isConst: true,
  },
  {
    label: "e",
    latex: "e",
    expr: "e_val := e",
    descRu: "Число Эйлера e ≈ 2.718282",
    descEn: "Euler's number e ≈ 2.718282",
    isConst: true,
  },
  {
    label: "R_gas",
    latex: "R_{gas} := 8.31446\\,\\mathrm{J/(mol\\cdot K)}",
    expr: "R_gas := 8.31446 J/(mol*K)",
    descRu: "Универсальная газовая постоянная (8.31446 Дж/(моль·К))",
    descEn: "Universal gas constant (8.31446 J/(mol·K))",
    isConst: true,
  },
  {
    label: "c_0",
    latex: "c_0 := 299792458\\,\\mathrm{m/s}",
    expr: "c_0 := 299792458 m/s",
    descRu: "Скорость света в вакууме (299 792 458 м/с)",
    descEn: "Speed of light in vacuum (299 792 458 m/s)",
    isConst: true,
  },
];

export const MathSymbolsPalette: React.FC<MathSymbolsPaletteProps> = ({
  onInsert,
  onClose,
}) => {
  const { lang, t } = useI18n();
  const [tab, setTab] = useState<SymTab>("greek");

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

  return (
    <div
      className="om-symbols-palette"
      role="dialog"
      aria-label="Палитра математических символов"
    >
      <div className="om-sym-head">
        <strong>{t("sym.title")}</strong>
        <button type="button" className="om-mini-btn" onClick={onClose} title="Закрыть">
          <CloseIcon />
        </button>
      </div>

      <div className="om-sym-tabs" role="tablist" aria-label="Разделы палитры символов">
        <button
          type="button"
          role="tab"
          aria-selected={tab === "greek"}
          className={`om-mini-btn ${tab === "greek" ? "om-mini-btn-active" : ""}`}
          onClick={() => setTab("greek")}
        >
          {t("sym.tabGreek")}
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={tab === "operators"}
          className={`om-mini-btn ${tab === "operators" ? "om-mini-btn-active" : ""}`}
          onClick={() => setTab("operators")}
        >
          {t("sym.tabOps")}
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={tab === "constants"}
          className={`om-mini-btn ${tab === "constants" ? "om-mini-btn-active" : ""}`}
          onClick={() => setTab("constants")}
        >
          {t("sym.tabConsts")}
        </button>
      </div>

      {tab !== "constants" ? (
        <div className="om-sym-grid" data-testid="symbols-palette-grid">
          {(tab === "greek" ? GREEK_SYMBOLS : OPERATOR_SYMBOLS).map((item) => (
            <button
              key={item.label}
              type="button"
              className="om-sym-btn"
              title={`${lang === "en" ? item.descEn : item.descRu} (${item.latex})`}
              aria-label={`${item.label} — ${lang === "en" ? item.descEn : item.descRu}`}
              onMouseDown={(e) => e.preventDefault()}
              onClick={() => onInsert(item)}
            >
              {item.label}
            </button>
          ))}
        </div>
      ) : (
        <div className="om-sym-const-list" data-testid="symbols-palette-consts">
          {CONSTANT_SYMBOLS.map((item) => (
            <button
              key={item.label}
              type="button"
              className="om-sym-const-row"
              onMouseDown={(e) => e.preventDefault()}
              onClick={() => onInsert(item)}
            >
              <code>{item.label}</code>
              <span>{lang === "en" ? item.descEn : item.descRu}</span>
            </button>
          ))}
        </div>
      )}
    </div>
  );
};
