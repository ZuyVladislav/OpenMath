import React, { useEffect, useState } from "react";
import { fetchDoctorReport } from "../api";
import { useI18n } from "../i18n";
import type { DoctorReport } from "../types";

interface DoctorModalProps {
  onClose: () => void;
}

export const DoctorModal: React.FC<DoctorModalProps> = ({ onClose }) => {
  const { t } = useI18n();
  const [report, setReport] = useState<DoctorReport | null>(null);
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);

  const load = async () => {
    setBusy(true);
    setError(null);
    try {
      const rep = await fetchDoctorReport();
      setReport(rep);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  useEffect(() => {
    void load();
  }, []);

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

  const handleCopy = () => {
    if (!report) return;
    const text = JSON.stringify(report, null, 2);
    if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
      void navigator.clipboard.writeText(text).catch(() => {});
    }
    setCopied(true);
    window.setTimeout(() => setCopied(false), 1800);
  };

  const pkgEntries = Object.entries(report?.packages || {});
  const cadEntries = Object.entries(report?.cad_bridges || report?.cad_backends || {});
  const verStr = report?.openmath_version || report?.version || "1.2.0";

  return (
    <div className="om-modal-backdrop" onMouseDown={onClose}>
      <div
        className="om-modal om-doctor-modal"
        role="dialog"
        aria-modal="true"
        aria-label="Диагностика системы и о программе"
        onMouseDown={(e) => e.stopPropagation()}
      >
        <div className="om-modal-header">
          <h3>{t("doctor.title")}</h3>
          <button type="button" className="om-mini-btn" onClick={onClose} title="Закрыть">
            ✕
          </button>
        </div>

        {busy && <div className="om-fn-empty">Проверка системы...</div>}
        {error && <div className="om-error-banner">{error}</div>}

        {report && !busy && (
          <div className="om-doctor-body" data-testid="doctor-report">
            <div className="om-diff-meta">
              <span
                className={`om-check-badge ${
                  report.ok ? "om-check-badge-pass" : "om-check-badge-fail"
                }`}
              >
                {report.ok ? "✓ SYSTEM OK" : "✕ ISSUES"}
              </span>
              <span>
                <strong>OpenMath:</strong> v{verStr}
              </span>
              {report.python_version && (
                <span>
                  <strong>Python:</strong> {report.python_version}
                </span>
              )}
              {typeof report.examples_count === "number" && (
                <span>
                  <strong>Примеров:</strong> {report.examples_count}
                </span>
              )}
              {typeof report.engine_selftest_ok === "boolean" && (
                <span>
                  <strong>Self-test:</strong> {report.engine_selftest_ok ? "PASS" : "FAIL"}
                  {typeof report.engine_selftest_ms === "number"
                    ? ` (${report.engine_selftest_ms.toFixed(1)} ms)`
                    : ""}
                </span>
              )}
            </div>

            {report.fallback && (
              <div className="om-checks-fallback">{t("doctor.fallbackHint")}</div>
            )}

            {pkgEntries.length > 0 && (
              <>
                <div className="om-report-section-title">{t("doctor.packages")}</div>
                <div className="om-doctor-grid">
                  {pkgEntries.map(([name, val]) => (
                    <div key={name} className="om-doctor-cell">
                      <code>{name}</code>
                      <span className="om-history-meta">
                        {val === true ? "OK" : val === false ? "missing" : String(val || "—")}
                      </span>
                    </div>
                  ))}
                </div>
              </>
            )}

            {cadEntries.length > 0 && (
              <>
                <div className="om-report-section-title">{t("doctor.cad")}</div>
                <div className="om-doctor-grid">
                  {cadEntries.map(([name, val]) => (
                    <div key={name} className="om-doctor-cell">
                      <code>{name}</code>
                      <span className="om-history-meta">
                        {val === true ? "OK" : val === false ? "optional" : String(val)}
                      </span>
                    </div>
                  ))}
                </div>
              </>
            )}
          </div>
        )}

        <div className="om-modal-footer">
          <button type="button" className="om-btn" onClick={() => void load()} disabled={busy}>
            ↻ {t("checks.refresh")}
          </button>
          <button type="button" className="om-btn" onClick={handleCopy} disabled={!report}>
            {copied ? t("doctor.copied") : t("doctor.copyReport")}
          </button>
          <button type="button" className="om-btn om-btn-primary" onClick={onClose}>
            {t("portfolio.close")}
          </button>
        </div>
      </div>
    </div>
  );
};
