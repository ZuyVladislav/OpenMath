import { CloseIcon } from "./CloseIcon";
import React, { useEffect, useState } from "react";
import { useI18n } from "../i18n";

export type QuickUnitMode = "formula" | "output";

interface QuickUnitsPopoverProps {
  hasSelectedMath: boolean;
  onInsertUnit: (unit: string, mode: QuickUnitMode) => void;
  onClose: () => void;
}

interface UnitCategory {
  id: string;
  labelRu: string;
  labelEn: string;
  units: string[];
}

const UNIT_CATEGORIES: UnitCategory[] = [
  {
    id: "len",
    labelRu: "Длина / Площадь",
    labelEn: "Length / Area",
    units: ["mm", "cm", "m", "km", "in", "mm^2", "cm^2", "m^2", "cm^4"],
  },
  {
    id: "force",
    labelRu: "Сила / Масса",
    labelEn: "Force / Mass",
    units: ["N", "kN", "MN", "kgf", "kg", "t", "g", "kN/m"],
  },
  {
    id: "stress",
    labelRu: "Напряжения / Давление",
    labelEn: "Stress / Pressure",
    units: ["Pa", "kPa", "MPa", "GPa", "bar", "atm", "psi", "ksi"],
  },
  {
    id: "energy",
    labelRu: "Момент / Энергия",
    labelEn: "Torque / Energy",
    units: ["N*m", "kN*m", "J", "kJ", "MJ", "kWh", "cal"],
  },
  {
    id: "power",
    labelRu: "Мощность",
    labelEn: "Power",
    units: ["W", "kW", "MW", "hp", "VA", "kVA"],
  },
  {
    id: "kin",
    labelRu: "Температура / Скорость",
    labelEn: "Temp / Velocity",
    units: ["degC", "K", "degF", "m/s", "km/hr", "rpm", "Hz", "rad/s", "L/min", "m^3/hr"],
  },
  {
    id: "elec",
    labelRu: "Электрика",
    labelEn: "Electrical",
    units: ["V", "kV", "A", "mA", "ohm", "F", "uF", "H", "mH"],
  },
];

export const QuickUnitsPopover: React.FC<QuickUnitsPopoverProps> = ({
  hasSelectedMath,
  onInsertUnit,
  onClose,
}) => {
  const { lang, t } = useI18n();
  const [mode, setMode] = useState<QuickUnitMode>(hasSelectedMath ? "output" : "formula");
  const [catId, setCatId] = useState<string>("stress");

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

  const activeCat = UNIT_CATEGORIES.find((c) => c.id === catId) || UNIT_CATEGORIES[0];

  return (
    <div
      className="om-quick-units-popover"
      role="dialog"
      aria-label="Быстрая вставка единиц измерения"
    >
      <div className="om-sym-head">
        <strong>{t("qunits.title")}</strong>
        <button type="button" className="om-mini-btn" onClick={onClose} title="Закрыть">
          <CloseIcon />
        </button>
      </div>

      <div className="om-qunits-mode" role="group" aria-label="Режим вставки единицы">
        <button
          type="button"
          className={`om-mini-btn ${mode === "formula" ? "om-mini-btn-active" : ""}`}
          onClick={() => setMode("formula")}
        >
          {t("qunits.modeFormula")}
        </button>
        <button
          type="button"
          className={`om-mini-btn ${mode === "output" ? "om-mini-btn-active" : ""}`}
          onClick={() => setMode("output")}
        >
          {t("qunits.modeOutput")}
        </button>
      </div>

      <div className="om-qunits-cats">
        {UNIT_CATEGORIES.map((c) => (
          <button
            key={c.id}
            type="button"
            className={`om-fn-cat-btn ${catId === c.id ? "om-fn-cat-active" : ""}`}
            onClick={() => setCatId(c.id)}
          >
            {lang === "en" ? c.labelEn : c.labelRu}
          </button>
        ))}
      </div>

      <div className="om-qunits-grid" data-testid="quick-units-grid">
        {activeCat.units.map((u) => (
          <button
            key={u}
            type="button"
            className="om-qunit-btn"
            onMouseDown={(e) => e.preventDefault()}
            onClick={() => onInsertUnit(u, mode)}
          >
            {u}
          </button>
        ))}
      </div>
    </div>
  );
};
