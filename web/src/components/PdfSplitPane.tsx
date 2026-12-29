import { CloseIcon } from "./CloseIcon";
import React, { useCallback, useEffect, useRef, useState } from "react";
import { downloadExport, fetchPdfBlob } from "../api";
import { useI18n } from "../i18n";
import type { Worksheet } from "../types";

interface PdfSplitPaneProps {
  worksheet: Worksheet;
  onClose: () => void;
}

export const PdfSplitPane: React.FC<PdfSplitPaneProps> = ({ worksheet, onClose }) => {
  const { t } = useI18n();
  const [pdfUrl, setPdfUrl] = useState<string | null>(null);
  const [pdfSizeKb, setPdfSizeKb] = useState<number | null>(null);
  const [loading, setLoading] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);
  const urlRef = useRef<string | null>(null);
  const abortRef = useRef<AbortController | null>(null);

  const refreshPdf = useCallback(async (ws: Worksheet) => {
    if (abortRef.current) {
      abortRef.current.abort();
    }
    const ctrl = new AbortController();
    abortRef.current = ctrl;
    setLoading(true);
    setError(null);
    try {
      const blob = await fetchPdfBlob(ws, ctrl.signal);
      const nextUrl = URL.createObjectURL(blob);
      if (urlRef.current) {
        URL.revokeObjectURL(urlRef.current);
      }
      urlRef.current = nextUrl;
      setPdfUrl(nextUrl);
      setPdfSizeKb(Math.max(1, Math.round(blob.size / 1024)));
    } catch (err) {
      if (err instanceof DOMException && err.name === "AbortError") return;
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
    }
  }, []);

  // Debounced live refresh whenever evaluated worksheet changes
  useEffect(() => {
    const timer = window.setTimeout(() => {
      void refreshPdf(worksheet);
    }, 350);
    return () => window.clearTimeout(timer);
  }, [worksheet, refreshPdf]);

  useEffect(() => {
    return () => {
      if (abortRef.current) abortRef.current.abort();
      if (urlRef.current) URL.revokeObjectURL(urlRef.current);
    };
  }, []);

  return (
    <aside className="om-pdf-split-pane" aria-label="Предпросмотр PDF A4">
      <div className="om-pdf-split-head">
        <div className="om-pdf-split-title-wrap">
          <strong>{t("splitPdf.title")}</strong>
          {pdfSizeKb !== null && (
            <span className="om-pdf-size-badge">PDF · {pdfSizeKb} KB</span>
          )}
        </div>
        <div className="om-pdf-split-actions">
          <button
            type="button"
            className="om-mini-btn"
            disabled={loading}
            onClick={() => void refreshPdf(worksheet)}
          >
            {t("splitPdf.refresh")}
          </button>
          {pdfUrl && (
            <a
              className="om-mini-btn"
              href={pdfUrl}
              target="_blank"
              rel="noreferrer"
              style={{ textDecoration: "none" }}
            >
              {t("splitPdf.openTab")}
            </a>
          )}
          <button
            type="button"
            className="om-mini-btn"
            onClick={() => void downloadExport(worksheet, "pdf")}
          >
            {t("splitPdf.download")}
          </button>
          <button type="button" className="om-mini-btn" onClick={onClose} title="Закрыть">
            <CloseIcon />
          </button>
        </div>
      </div>

      {error && <div className="om-error-banner">{error}</div>}

      <div className="om-pdf-split-body">
        {loading && !pdfUrl && <div className="om-pdf-loading">{t("splitPdf.loading")}</div>}
        {pdfUrl && (
          <iframe
            className="om-pdf-split-frame"
            src={pdfUrl}
            title="Предпросмотр PDF A4"
          />
        )}
      </div>
    </aside>
  );
};
