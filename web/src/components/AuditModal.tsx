import { CloseIcon } from "./CloseIcon";
import React, { useCallback, useEffect, useState } from "react";
import { runAuditApi } from "../api";
import { useI18n } from "../i18n";
import type { AuditReport, Region, Worksheet } from "../types";

interface AuditModalProps {
  worksheet: Worksheet;
  onJumpToRegion: (region: Region) => void;
  onClose: () => void;
}

export const AuditModal: React.FC<AuditModalProps> = ({
  worksheet,
  onJumpToRegion,
  onClose,
}) => {
  const { t } = useI18n();
  const [report, setReport] = useState<AuditReport | null>(null);
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setBusy(true);
    setError(null);
    try {
      const rep = await runAuditApi(worksheet);
      setReport(rep);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  }, [worksheet]);

  useEffect(() => {
    void load();
  }, [load]);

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

  const jumpById = (regionId?: string | null) => {
    if (!regionId) return;
    const target = worksheet.regions.find((r) => r.id === regionId);
    if (target) {
      onJumpToRegion(target);
      onClose();
    }
  };

  return (
    <div className="om-modal-backdrop" onMouseDown={onClose}>
      <div
        className="om-modal om-audit-modal"
        role="dialog"
        aria-modal="true"
        aria-label="Экспертиза качества расчёта"
        onMouseDown={(e) => e.stopPropagation()}
      >
        <div className="om-modal-header">
          <h3>{t("audit.title")}</h3>
          <button type="button" className="om-mini-btn" onClick={onClose} title="Закрыть">
            <CloseIcon />
          </button>
        </div>

        {busy && <div className="om-fn-empty">{t("audit.running")}</div>}
        {error && <div className="om-error-banner">{error}</div>}

        {report && !busy && (
          <div className="om-audit-body" data-testid="audit-report">
            <div className="om-audit-hero">
              <div className={`om-audit-grade om-audit-grade-${report.grade}`}>
                <span>{t("audit.grade")}</span>
                <strong>{report.grade}</strong>
              </div>
              <div className="om-audit-score-col">
                <div className="om-audit-score-head">
                  <strong>
                    {report.score} / 100
                  </strong>
                  <span
                    className={`om-check-badge ${
                      report.ok ? "om-check-badge-pass" : "om-check-badge-fail"
                    }`}
                  >
                    {report.ok ? `✓ ${t("audit.ready")}` : `✕ ${t("audit.needsFix")}`}
                  </span>
                </div>
                <div className="om-audit-bar-track" aria-label={`Оценка качества ${report.score} из 100`}>
                  <div
                    className="om-audit-bar-fill"
                    style={{ width: `${Math.max(0, Math.min(100, report.score))}%` }}
                  />
                </div>
                <div className="om-audit-kpis">
                  <span>Ошибок: <strong>{report.math_errors}</strong></span>
                  <span>Предупреждений: <strong>{report.lint_warnings}</strong></span>
                  <span>Проверки: <strong>{report.checks_passed}/{report.checks_total}</strong></span>
                  <span>ГОСТ-штамп: <strong>{report.gost_ready ? "OK" : "—"}</strong></span>
                </div>
              </div>
            </div>

            {report.fallback && (
              <div className="om-checks-fallback">{t("audit.fallbackHint")}</div>
            )}

            <div className="om-report-section-title">
              {t("audit.findings")} ({report.findings.length})
            </div>
            {report.findings.length === 0 ? (
              <div className="om-table-note">{t("audit.noFindings")}</div>
            ) : (
              <div className="om-audit-list">
                {report.findings.map((f, idx) => (
                  <button
                    key={`${f.code}_${idx}`}
                    type="button"
                    className={`om-lint-row om-lint-${f.severity === "error" ? "error" : "warning"}`}
                    onClick={() => jumpById(f.region_id)}
                  >
                    <span className={`om-lint-sev-badge om-sev-${f.severity === "error" ? "error" : "warning"}`}>
                      {f.severity.toUpperCase()}
                    </span>
                    <code className="om-lint-code">{f.code}</code>
                    <span className="om-lint-msg">{f.message}</span>
                  </button>
                ))}
              </div>
            )}

            {report.recommendations.length > 0 && (
              <>
                <div className="om-report-section-title">{t("audit.recommendations")}</div>
                <ul className="om-audit-recs">
                  {report.recommendations.map((rec, idx) => (
                    <li key={idx}>{rec}</li>
                  ))}
                </ul>
              </>
            )}
          </div>
        )}

        <div className="om-modal-footer">
          <button type="button" className="om-btn" onClick={() => void load()} disabled={busy}>
            {t("checks.refresh")}
          </button>
          <button type="button" className="om-btn om-btn-primary" onClick={onClose}>
            {t("portfolio.close")}
          </button>
        </div>
      </div>
    </div>
  );
};
