import { CloseIcon } from "./CloseIcon";
import React, { useState } from "react";
import { signWorksheetApi, verifyWorksheetApi } from "../api";
import { useI18n } from "../i18n";
import type { SignoffStamp, VerifyReport, Worksheet } from "../types";

interface SignoffModalProps {
  worksheet: Worksheet;
  onSigned: (updatedWorksheet: Worksheet, stamp: SignoffStamp) => void;
  onClose: () => void;
}

export const SignoffModal: React.FC<SignoffModalProps> = ({
  worksheet,
  onSigned,
  onClose,
}) => {
  const { t } = useI18n();
  const existingStamp = (worksheet.metadata?.signoff as SignoffStamp | undefined) || null;

  const [author, setAuthor] = useState<string>(
    existingStamp?.author ||
      worksheet.page_settings.gost_stamp.author ||
      worksheet.author ||
      "Инженер"
  );
  const [role, setRole] = useState<string>(existingStamp?.role || "Нормоконтроль");
  const [comment, setComment] = useState<string>(existingStamp?.comment || "");
  const [stamp, setStamp] = useState<SignoffStamp | null>(existingStamp);
  const [verifyReport, setVerifyReport] = useState<VerifyReport | null>(null);
  const [busy, setBusy] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);

  const handleSign = async () => {
    setBusy(true);
    setError(null);
    setVerifyReport(null);
    try {
      const resp = await signWorksheetApi(worksheet, author, role, comment);
      setStamp(resp.signoff);
      onSigned(resp.worksheet, resp.signoff);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  const handleVerify = async () => {
    setBusy(true);
    setError(null);
    try {
      const rep = await verifyWorksheetApi(worksheet, false);
      setVerifyReport(rep);
      if (rep.stamp) setStamp(rep.stamp);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="om-modal-backdrop" onMouseDown={onClose}>
      <div
        className="om-modal om-signoff-modal"
        role="dialog"
        aria-label="Контрольный штамп SHA-256"
        onMouseDown={(e) => e.stopPropagation()}
      >
        <div className="om-modal-header">
          <h3>{t("signoff.title")}</h3>
          <button type="button" className="om-mini-btn" onClick={onClose} title="Закрыть">
            <CloseIcon />
          </button>
        </div>

        <div className="om-signoff-form">
          <label>
            {t("signoff.author")}:
            <input
              type="text"
              className="om-mini-input"
              value={author}
              onChange={(e) => setAuthor(e.target.value)}
            />
          </label>
          <label>
            {t("signoff.role")}:
            <input
              type="text"
              className="om-mini-input"
              value={role}
              onChange={(e) => setRole(e.target.value)}
            />
          </label>
          <label>
            {t("signoff.comment")}:
            <input
              type="text"
              className="om-mini-input"
              placeholder="Ревизия 1.0 / В производство"
              value={comment}
              onChange={(e) => setComment(e.target.value)}
            />
          </label>
        </div>

        <div className="om-signoff-actions">
          <button
            type="button"
            className="om-btn om-btn-primary"
            disabled={busy}
            onClick={() => void handleSign()}
          >
            {t("signoff.signBtn")}
          </button>
          <button
            type="button"
            className="om-btn"
            disabled={busy}
            onClick={() => void handleVerify()}
          >
            {t("signoff.verifyBtn")}
          </button>
        </div>

        {error && <div className="om-error-banner">{error}</div>}

        {verifyReport && (
          <div
            className={`om-signoff-verify-box ${
              verifyReport.ok ? "om-verify-ok" : "om-verify-fail"
            }`}
          >
            <strong>
              {verifyReport.ok ? `✓ ${t("signoff.verifiedOk")}` : `✕ ${t("signoff.verifiedFail")}`}
            </strong>
            {verifyReport.issues.length > 0 && (
              <ul>
                {verifyReport.issues.map((iss, i) => (
                  <li key={i}>{iss}</li>
                ))}
              </ul>
            )}
          </div>
        )}

        {stamp ? (
          <div className="om-signoff-stamp-card">
            <div className="om-signoff-meta-row">
              <span>
                <strong>{stamp.author}</strong> ({stamp.role})
              </span>
              <span>{stamp.signed_at_utc}</span>
            </div>
            <div className="om-signoff-hashes">
              <div>
                <span>Combined SHA-256:</span>
                <code>{stamp.combined_sha256}</code>
              </div>
              <div>
                <span>Formulas SHA-256:</span>
                <code>{stamp.formulas_sha256.slice(0, 32)}…</code>
              </div>
              <div>
                <span>Inputs SHA-256:</span>
                <code>{stamp.inputs_sha256.slice(0, 32)}…</code>
              </div>
              <div>
                <span>Results SHA-256:</span>
                <code>{stamp.results_sha256.slice(0, 32)}…</code>
              </div>
            </div>
          </div>
        ) : (
          <div className="om-diff-empty">{t("signoff.statusUnsigned")}</div>
        )}
      </div>
    </div>
  );
};
