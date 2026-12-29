import { CloseIcon } from "./CloseIcon";
import React, { useCallback, useEffect, useState } from "react";
import { convertUnitsApi, fetchUnitsCatalog } from "../api";
import { useI18n } from "../i18n";
import type { UnitCatalogCategory, UnitConvertResult } from "../types";

interface UnitConverterModalProps {
  onInsertExpression: (expr: string, resultUnit: string) => void;
  onClose: () => void;
}

const PRESETS: Array<{ labelRu: string; labelEn: string; expr: string; to: string }> = [
  { labelRu: "Давление", labelEn: "Pressure", expr: "240 MPa", to: "ksi" },
  { labelRu: "Момент", labelEn: "Torque", expr: "35.44 kN*m", to: "N*m" },
  { labelRu: "Расход", labelEn: "Flow", expr: "50 м3/ч", to: "L/s" },
  { labelRu: "Мощность", labelEn: "Power", expr: "15 kW", to: "hp" },
  { labelRu: "Температура", labelEn: "Temp", expr: "100 degC", to: "degF" },
];

export const UnitConverterModal: React.FC<UnitConverterModalProps> = ({
  onInsertExpression,
  onClose,
}) => {
  const { lang, t } = useI18n();
  const [expr, setExpr] = useState("240 MPa");
  const [targetUnit, setTargetUnit] = useState("ksi");
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<UnitConvertResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [catalog, setCatalog] = useState<UnitCatalogCategory[]>([]);

  useEffect(() => {
    let active = true;
    void fetchUnitsCatalog().then((cats) => {
      if (active) setCatalog(cats);
    });
    return () => {
      active = false;
    };
  }, []);

  const runConvert = useCallback(async (inExpr: string, inTo: string) => {
    if (!inExpr.trim() || !inTo.trim()) return;
    setBusy(true);
    setError(null);
    try {
      const res = await convertUnitsApi(inExpr.trim(), inTo.trim());
      setResult(res);
    } catch (err) {
      setResult(null);
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  }, []);

  useEffect(() => {
    const timer = window.setTimeout(() => {
      void runConvert(expr, targetUnit);
    }, 180);
    return () => window.clearTimeout(timer);
  }, [expr, targetUnit, runConvert]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        onClose();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const handleInsert = () => {
    const cleanExpr = expr.trim();
    const cleanTo = (result?.unit || targetUnit).trim();
    if (!cleanExpr) return;
    onInsertExpression(`u_conv := ${cleanExpr}`, cleanTo);
    onClose();
  };

  return (
    <div className="om-modal-backdrop" onMouseDown={onClose}>
      <div
        className="om-modal om-units-modal"
        role="dialog"
        aria-modal="true"
        aria-label="Конвертер инженерных единиц"
        onMouseDown={(e) => e.stopPropagation()}
      >
        <div className="om-modal-header">
          <h3>{t("units.title")}</h3>
          <button type="button" className="om-mini-btn" onClick={onClose} title="Закрыть">
            <CloseIcon />
          </button>
        </div>

        <div className="om-units-presets">
          <span className="om-units-presets-label">{t("units.presets")}</span>
          {PRESETS.map((p) => (
            <button
              key={`${p.expr}_${p.to}`}
              type="button"
              className={`om-mini-btn ${
                expr === p.expr && targetUnit === p.to ? "om-mini-btn-active" : ""
              }`}
              onClick={() => {
                setExpr(p.expr);
                setTargetUnit(p.to);
              }}
            >
              {lang === "en" ? p.labelEn : p.labelRu}: {p.expr} → {p.to}
            </button>
          ))}
        </div>

        <form
          className="om-units-form"
          onSubmit={(e) => {
            e.preventDefault();
            void runConvert(expr, targetUnit);
          }}
        >
          <label className="om-units-field">
            <span>{t("units.exprLabel")}</span>
            <input
              type="text"
              aria-label="Исходная величина с единицей"
              className="om-fn-search-input"
              value={expr}
              onChange={(e) => setExpr(e.target.value)}
              placeholder="240 MPa"
            />
          </label>
          <span className="om-units-arrow">→</span>
          <label className="om-units-field om-units-field-to">
            <span>{t("units.toLabel")}</span>
            <input
              type="text"
              aria-label="Целевая единица"
              className="om-fn-search-input"
              value={targetUnit}
              onChange={(e) => setTargetUnit(e.target.value)}
              placeholder="ksi"
            />
          </label>
          <button type="submit" className="om-btn om-btn-primary" disabled={busy}>
            {busy ? "…" : t("units.convertBtn")}
          </button>
        </form>

        {error && <div className="om-error-banner">{error}</div>}

        {result && (
          <div className="om-units-result" data-testid="unit-convert-result">
            <div className="om-units-result-main">
              <span className="om-units-result-src">
                {result.input_expr} =
              </span>{" "}
              <strong className="om-units-result-val">
                {result.display_value} {result.unit}
              </strong>
            </div>
            <div className="om-units-result-meta">
              <code>{result.dimensionality}</code>
              <button type="button" className="om-btn" onClick={handleInsert}>
                {t("units.insertBtn")}
              </button>
            </div>
          </div>
        )}

        {catalog.length > 0 && (
          <div className="om-units-catalog">
            <div className="om-units-catalog-title">{t("units.catalogTitle")}</div>
            <div className="om-units-catalog-grid">
              {catalog.map((cat) => (
                <div key={cat.category} className="om-units-cat-row">
                  <span className="om-units-cat-name">{cat.category}</span>
                  <div className="om-units-chips">
                    {cat.units.map((u) => (
                      <button
                        key={u}
                        type="button"
                        className={`om-mini-btn ${targetUnit === u ? "om-mini-btn-active" : ""}`}
                        onClick={() => setTargetUnit(u)}
                      >
                        {u}
                      </button>
                    ))}
                  </div>
                </div>
              ))}
            </div>
          </div>
        )}
      </div>
    </div>
  );
};
