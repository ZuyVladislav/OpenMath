import { CloseIcon } from "./CloseIcon";
import React, { useCallback, useEffect, useMemo, useState } from "react";
import { fetchDesignChecks } from "../api";
import { useI18n } from "../i18n";
import type { DesignChecksReport, Region, Worksheet } from "../types";

interface ChecksDrawerProps {
  worksheet: Worksheet;
  selectedId: string | null;
  onSelectRegion: (region: Region) => void;
  onClose: () => void;
}

export const ChecksDrawer: React.FC<ChecksDrawerProps> = ({
  worksheet,
  selectedId,
  onSelectRegion,
  onClose,
}) => {
  const { t } = useI18n();
  const [report, setReport] = useState<DesignChecksReport | null>(null);
  const [fallbackMode, setFallbackMode] = useState(false);
  const [busy, setBusy] = useState(false);
  const [filter, setFilter] = useState<"all" | "PASS" | "FAIL">("all");

  const runChecks = useCallback(async () => {
    setBusy(true);
    try {
      const { report: rep, fallback } = await fetchDesignChecks(worksheet);
      setReport(rep);
      setFallbackMode(fallback);
    } finally {
      setBusy(false);
    }
  }, [worksheet]);

  useEffect(() => {
    const timer = window.setTimeout(() => {
      void runChecks();
    }, 180);
    return () => window.clearTimeout(timer);
  }, [runChecks]);

  const regionById = useMemo(
    () => new Map(worksheet.regions.map((r) => [r.id, r])),
    [worksheet.regions]
  );

  const filteredChecks = useMemo(() => {
    if (!report) return [];
    return report.checks.filter((c) => filter === "all" || c.status === filter);
  }, [report, filter]);

  return (
    <aside className="om-vars-drawer om-checks-drawer" aria-label="Нормативные проверки листа">
      <div className="om-vars-head">
        <strong>
          {t("checks.title")} ({report ? report.total_checks : "…"})
        </strong>
        <div style={{ display: "flex", gap: 4 }}>
          <button
            type="button"
            className="om-mini-btn"
            disabled={busy}
            onClick={() => void runChecks()}
            title={t("checks.refresh")}
          >
            {busy ? "…" : "↻"}
          </button>
          <button type="button" className="om-mini-btn" onClick={onClose} title="Закрыть панель">
            <CloseIcon />
          </button>
        </div>
      </div>

      {report && (
        <div className="om-vars-controls">
          <div className="om-checks-summary">
            <span className="om-check-badge om-check-badge-pass">PASS: {report.passed}</span>
            <span
              className={`om-check-badge ${
                report.failed > 0 ? "om-check-badge-fail" : "om-check-badge-neutral"
              }`}
            >
              FAIL: {report.failed}
            </span>
            {typeof report.max_utilization_pct === "number" && (
              <span className="om-checks-max-util">
                {t("checks.maxUtil")}: <strong>{report.max_utilization_pct.toFixed(1)}%</strong>
              </span>
            )}
          </div>
          {fallbackMode && <div className="om-checks-fallback">{t("checks.fallbackHint")}</div>}
          <div className="om-fn-cats">
            <button
              type="button"
              className={`om-fn-cat-btn ${filter === "all" ? "om-fn-cat-active" : ""}`}
              onClick={() => setFilter("all")}
            >
              {t("checks.all")} ({report.total_checks})
            </button>
            <button
              type="button"
              className={`om-fn-cat-btn ${filter === "PASS" ? "om-fn-cat-active" : ""}`}
              onClick={() => setFilter("PASS")}
            >
              PASS ({report.passed})
            </button>
            <button
              type="button"
              className={`om-fn-cat-btn ${filter === "FAIL" ? "om-fn-cat-active" : ""}`}
              onClick={() => setFilter("FAIL")}
            >
              FAIL ({report.failed})
            </button>
          </div>
        </div>
      )}

      <div className="om-vars-list">
        {!report || filteredChecks.length === 0 ? (
          <div className="om-fn-empty">{busy ? "…" : t("checks.empty")}</div>
        ) : (
          <table className="om-vars-table">
            <thead>
              <tr>
                <th>{t("checks.colLabel")}</th>
                <th>{t("checks.colStatus")}</th>
                <th>{t("checks.colUtil")}</th>
                <th>{t("checks.colMargin")}</th>
              </tr>
            </thead>
            <tbody>
              {filteredChecks.map((chk) => {
                const reg = regionById.get(chk.id);
                return (
                  <tr
                    key={`${chk.id}_${chk.label}`}
                    className={`om-vars-row ${selectedId === chk.id ? "om-vars-row-active" : ""} ${
                      chk.status === "FAIL" ? "om-vars-row-err" : ""
                    }`}
                    title={chk.expression || chk.message}
                    onClick={() => {
                      if (reg) onSelectRegion(reg);
                    }}
                  >
                    <td className="om-vars-name">
                      <code>{chk.label}</code>
                      <div className="om-check-val">
                        {chk.display_value} {chk.unit}
                      </div>
                    </td>
                    <td>
                      <span
                        className={`om-check-badge ${
                          chk.status === "PASS" ? "om-check-badge-pass" : "om-check-badge-fail"
                        }`}
                      >
                        {chk.status}
                      </span>
                    </td>
                    <td className="om-vars-page">
                      {typeof chk.utilization_pct === "number"
                        ? `${chk.utilization_pct.toFixed(1)}%`
                        : "—"}
                    </td>
                    <td className="om-vars-page">
                      {typeof chk.margin === "number" ? chk.margin.toFixed(2) : "—"}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
      </div>
    </aside>
  );
};
