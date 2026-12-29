import { CloseIcon } from "./CloseIcon";
import React, { useCallback, useEffect, useState } from "react";
import { fetchDoctorReport, fetchVerificationBenchmarks } from "../api";
import { useI18n } from "../i18n";
import type { DoctorReport, VerificationBookReport } from "../types";

interface DoctorModalProps {
  autoRunVerify?: boolean;
  onClose: () => void;
}

function buildVerificationMarkdown(rep: VerificationBookReport): string {
  const lines: string[] = [
    "# Протокол верификации расчётного ядра OpenMath",
    "",
    `- Версия OpenMath: **v${rep.openmath_version}**`,
    `- Пройдено эталонов: **${rep.passed_cases} / ${rep.total_cases}** (${rep.ok ? "PASS" : "FAIL"})`,
    `- Максимальная относительная погрешность: **${rep.max_rel_error_pct.toFixed(4)}%**`,
    `- Время прогона: **${rep.elapsed_ms.toFixed(1)} мс**`,
    "",
    "| ID | Эталон | Теория | OpenMath | Погрешность % | Статус |",
    "| --- | --- | ---: | ---: | ---: | :---: |",
  ];
  for (const c of rep.cases) {
    const unit = c.unit ? ` ${c.unit}` : "";
    lines.push(
      `| ${c.id} | ${c.title} | ${c.expected.toPrecision(6)}${unit} | ${c.computed.toPrecision(6)}${unit} | ${c.rel_error_pct.toFixed(4)}% | ${c.passed ? "PASS" : "FAIL"} |`
    );
  }
  lines.push("");
  return lines.join("\n");
}

export const DoctorModal: React.FC<DoctorModalProps> = ({ autoRunVerify = false, onClose }) => {
  const { t } = useI18n();
  const [report, setReport] = useState<DoctorReport | null>(null);
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);

  const [verifyReport, setVerifyReport] = useState<VerificationBookReport | null>(null);
  const [verifyBusy, setVerifyBusy] = useState(false);
  const [verifyError, setVerifyError] = useState<string | null>(null);

  const load = useCallback(async () => {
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
  }, []);

  const runVerification = useCallback(async () => {
    setVerifyBusy(true);
    setVerifyError(null);
    try {
      const rep = await fetchVerificationBenchmarks();
      setVerifyReport(rep);
    } catch (err) {
      setVerifyError(err instanceof Error ? err.message : String(err));
    } finally {
      setVerifyBusy(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    if (autoRunVerify) {
      void runVerification();
    }
  }, [autoRunVerify, runVerification]);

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
    const text = JSON.stringify(
      verifyReport ? { doctor: report, verification: verifyReport } : report,
      null,
      2
    );
    if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
      void navigator.clipboard.writeText(text).catch(() => {});
    }
    setCopied(true);
    window.setTimeout(() => setCopied(false), 1800);
  };

  const handleDownloadProtocolMd = () => {
    if (!verifyReport) return;
    const md = buildVerificationMarkdown(verifyReport);
    const blob = new Blob([md], { type: "text/markdown;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "OpenMath Verification Protocol.md";
    a.click();
    URL.revokeObjectURL(url);
  };

  const pkgEntries = Object.entries(report?.packages || {});
  const cadEntries = Object.entries(report?.cad_bridges || report?.cad_backends || {});
  const verStr = report?.openmath_version || report?.version || "0.7.10";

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
            <CloseIcon />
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

            {/* Live Analytical Verification Section (W30) */}
            <div className="om-report-section-title">{t("doctor.verifyTitle")}</div>
            <div className="om-verify-toolbar">
              <button
                type="button"
                className="om-btn"
                disabled={verifyBusy}
                onClick={() => void runVerification()}
              >
                {verifyBusy ? t("doctor.runningVerify") : t("doctor.runVerify")}
              </button>
              {verifyReport && (
                <>
                  <span
                    className={`om-check-badge ${
                      verifyReport.ok ? "om-check-badge-pass" : "om-check-badge-fail"
                    }`}
                  >
                    {verifyReport.passed_cases}/{verifyReport.total_cases} PASS · max err{" "}
                    {verifyReport.max_rel_error_pct.toFixed(4)}%
                  </span>
                  <button
                    type="button"
                    className="om-mini-btn"
                    onClick={handleDownloadProtocolMd}
                  >
                    {t("doctor.downloadVerifyMd")}
                  </button>
                </>
              )}
            </div>

            {verifyError && <div className="om-error-banner">{verifyError}</div>}
            {verifyReport?.fallback && (
              <div className="om-checks-fallback">{t("doctor.verifyFallback")}</div>
            )}

            {verifyReport && verifyReport.cases.length > 0 && (
              <div className="om-verify-table-wrap" data-testid="doctor-verify-table">
                <table className="om-eng-table">
                  <thead>
                    <tr>
                      <th>Эталон</th>
                      <th>Теория</th>
                      <th>OpenMath</th>
                      <th>Погрешность %</th>
                      <th>Статус</th>
                    </tr>
                  </thead>
                  <tbody>
                    {verifyReport.cases.map((c) => (
                      <tr key={c.id}>
                        <td>
                          <code>{c.id}</code> {c.title}
                        </td>
                        <td>
                          {c.expected.toPrecision(5)} {c.unit}
                        </td>
                        <td>
                          {c.computed.toPrecision(5)} {c.unit}
                        </td>
                        <td>{c.rel_error_pct.toFixed(4)}%</td>
                        <td>
                          <span
                            className={`om-check-badge ${
                              c.passed ? "om-check-badge-pass" : "om-check-badge-fail"
                            }`}
                          >
                            {c.passed ? "PASS" : "FAIL"}
                          </span>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        )}

        <div className="om-modal-footer">
          <button type="button" className="om-btn" onClick={() => void load()} disabled={busy}>
            {t("checks.refresh")}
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
