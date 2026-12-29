import { CloseIcon } from "./CloseIcon";
import React, { useEffect, useState } from "react";
import { createScaffoldSheet, fetchScaffoldTemplates } from "../api";
import { useI18n } from "../i18n";
import type { ScaffoldTemplateInfo, Worksheet } from "../types";

interface NewSheetModalProps {
  onCreated: (ws: Worksheet, label: string) => void;
  onOpenFilePicker: () => void;
  onClose: () => void;
}

export const NewSheetModal: React.FC<NewSheetModalProps> = ({
  onCreated,
  onOpenFilePicker,
  onClose,
}) => {
  const { t } = useI18n();
  const [templates, setTemplates] = useState<ScaffoldTemplateInfo[]>([]);
  const [selected, setSelected] = useState<string>("gost-report");
  const [title, setTitle] = useState<string>("");
  const [author, setAuthor] = useState<string>("");
  const [organization, setOrganization] = useState<string>("");
  const [docCode, setDocCode] = useState<string>("");
  const [busy, setBusy] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    fetchScaffoldTemplates()
      .then((list) => {
        if (active) setTemplates(list);
      })
      .catch((err) => {
        if (active) setError(err instanceof Error ? err.message : String(err));
      });
    return () => {
      active = false;
    };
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

  const handleCreate = async () => {
    setBusy(true);
    setError(null);
    try {
      const ws = await createScaffoldSheet({
        template: selected,
        title: title.trim() || undefined,
        author: author.trim() || undefined,
        organization: organization.trim() || undefined,
        document_code: docCode.trim() || undefined,
      });
      onCreated(ws, selected);
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="om-modal-backdrop" onMouseDown={onClose}>
      <div
        className="om-modal om-new-sheet-modal"
        role="dialog"
        aria-modal="true"
        aria-label="Создать новый расчёт"
        onMouseDown={(e) => e.stopPropagation()}
      >
        <div className="om-modal-header">
          <h3>{t("newSheet.title")}</h3>
          <button type="button" className="om-mini-btn" onClick={onClose} title="Закрыть">
            <CloseIcon />
          </button>
        </div>

        <div className="om-tpl-grid">
          <button
            type="button"
            className={`om-tpl-card ${selected === "blank" ? "om-tpl-card-active" : ""}`}
            onClick={() => setSelected("blank")}
          >
            <div className="om-tpl-card-head">
              <strong>{t("newSheet.blankTitle")}</strong>
              <code>blank</code>
            </div>
            <div className="om-tpl-desc">{t("newSheet.blankDesc")}</div>
          </button>

          {templates.map((tpl) => (
            <button
              key={tpl.name}
              type="button"
              className={`om-tpl-card ${selected === tpl.name ? "om-tpl-card-active" : ""}`}
              onClick={() => setSelected(tpl.name)}
            >
              <div className="om-tpl-card-head">
                <strong>{tpl.title}</strong>
                <code>{tpl.name}</code>
              </div>
              <div className="om-tpl-desc">{tpl.description}</div>
            </button>
          ))}
        </div>

        <div className="om-signoff-form">
          <label>
            {t("newSheet.fieldTitle")}:
            <input
              type="text"
              className="om-mini-input"
              placeholder="По умолчанию из шаблона"
              value={title}
              onChange={(e) => setTitle(e.target.value)}
            />
          </label>
          <label>
            {t("newSheet.fieldAuthor")}:
            <input
              type="text"
              className="om-mini-input"
              placeholder="Инженер-расчетчик"
              value={author}
              onChange={(e) => setAuthor(e.target.value)}
            />
          </label>
          <label>
            {t("newSheet.fieldOrg")}:
            <input
              type="text"
              className="om-mini-input"
              placeholder="КБ / Проектный отдел"
              value={organization}
              onChange={(e) => setOrganization(e.target.value)}
            />
          </label>
          <label>
            {t("newSheet.fieldCode")}:
            <input
              type="text"
              className="om-mini-input"
              placeholder="ОМ-01-2026"
              value={docCode}
              onChange={(e) => setDocCode(e.target.value)}
            />
          </label>
        </div>

        {error && <div className="om-error-banner">{error}</div>}

        <div className="om-cad-actions">
          <button
            type="button"
            className="om-btn"
            onClick={() => {
              onClose();
              onOpenFilePicker();
            }}
          >
            {t("newSheet.openFile")}
          </button>
          <button
            type="button"
            className="om-btn om-btn-primary"
            disabled={busy}
            onClick={() => void handleCreate()}
          >
            {busy ? "..." : t("newSheet.createBtn")}
          </button>
        </div>
      </div>
    </div>
  );
};
