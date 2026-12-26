import React, { useEffect } from "react";
import { useI18n } from "../i18n";

export type QuickStartActionId =
  | "fits"
  | "mohr"
  | "section"
  | "beam"
  | "joint"
  | "gear"
  | "spring"
  | "pipe"
  | "bearing"
  | "matrix"
  | "optimize"
  | "batch"
  | "calculator"
  | "depGraph"
  | "audit"
  | "sheetTests"
  | "a4Check"
  | "sensitivity"
  | "examplesGallery"
  | "handbook"
  | "doctor"
  | "units"
  | "cmdPalette"
  | "hotkeys";

interface QuickStartModalProps {
  examplesCount: number;
  functionsCount: number;
  onAction: (action: QuickStartActionId) => void;
  onClose: () => void;
}

export const QuickStartModal: React.FC<QuickStartModalProps> = ({
  examplesCount,
  functionsCount,
  onAction,
  onClose,
}) => {
  const { lang, t } = useI18n();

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

  const run = (id: QuickStartActionId) => {
    onClose();
    onAction(id);
  };

  const wizards: Array<{ id: QuickStartActionId; ru: string; en: string }> = [
    { id: "fits", ru: "Ø Посадки (ISO 286)", en: "Ø ISO 286 Fits" },
    { id: "mohr", ru: "◯ Круг Мора 2D", en: "◯ 2D Mohr Circle" },
    { id: "section", ru: "⌶ Сечения (5 профилей)", en: "⌶ Cross-Sections" },
    { id: "beam", ru: "⏥ Балка (Q / M / w)", en: "⏥ Beam Q / M / w" },
    { id: "joint", ru: "🔩 Узлы (СП 16)", en: "🔩 SP 16 Joints" },
    { id: "gear", ru: "⚙ Передача (ГОСТ 21354)", en: "⚙ GOST 21354 Gears" },
    { id: "spring", ru: "〰 Пружина (ГОСТ 13765)", en: "〰 GOST 13765 Spring" },
    { id: "pipe", ru: "≋ Труба (Дарси–Вейсбах)", en: "≋ Pipe Flow (Darcy)" },
    { id: "bearing", ru: "◎ Подшипник (ГОСТ 8338)", en: "◎ ISO 281 Bearing" },
    { id: "matrix", ru: "⊞ Редактор матриц", en: "⊞ Matrix Editor" },
  ];

  const analysis: Array<{ id: QuickStartActionId; ru: string; en: string }> = [
    { id: "optimize", ru: "⚡ Оптимизация", en: "⚡ Optimization" },
    { id: "batch", ru: "⊞ Пакет вариантов", en: "⊞ Batch Variants" },
    { id: "calculator", ru: "🖩 Режим калькулятора", en: "🖩 Calculator Form" },
    { id: "depGraph", ru: "☍ Граф связей формул", en: "☍ Dependency Graph" },
    { id: "audit", ru: "✓ Экспертиза (Audit)", en: "✓ Quality Audit" },
    { id: "sheetTests", ru: "🧪 Автотесты листа", en: "🧪 Sheet Regression Tests" },
    { id: "a4Check", ru: "📐 Проверить макет A4", en: "📐 Check A4 Layout" },
    { id: "sensitivity", ru: "📊 Торнадо / Чувствительность", en: "📊 Sensitivity / Tornado" },
  ];

  const libraries: Array<{ id: QuickStartActionId; ru: string; en: string }> = [
    {
      id: "examplesGallery",
      ru: `📚 Галерея примеров (${examplesCount || 40})`,
      en: `📚 Examples Gallery (${examplesCount || 40})`,
    },
    {
      id: "handbook",
      ru: `📖 Справочник функций (${functionsCount})`,
      en: `📖 Function Handbook (${functionsCount})`,
    },
    {
      id: "doctor",
      ru: "🩺 Диагностика и Книга Верификации (50 эталонов)",
      en: "🩺 System Doctor & 50 Verification Benchmarks",
    },
    {
      id: "units",
      ru: "⇄ Конвертер единиц (СИ / ГОСТ / USCS)",
      en: "⇄ Engineering Unit Converter",
    },
    {
      id: "cmdPalette",
      ru: "⌘ Палитра команд (Ctrl+K)",
      en: "⌘ Command Palette (Ctrl+K)",
    },
    {
      id: "hotkeys",
      ru: "⌨ Шпаргалка горячих клавиш (F1)",
      en: "⌨ Keyboard Shortcuts (F1)",
    },
  ];

  return (
    <div className="om-modal-backdrop" onMouseDown={onClose}>
      <div
        className="om-modal om-qs-modal"
        role="dialog"
        aria-modal="true"
        aria-label={t("qs.title")}
        onMouseDown={(e) => e.stopPropagation()}
      >
        <div className="om-modal-header">
          <div>
            <h3>{t("qs.title")}</h3>
            <div className="om-hint">
              {lang === "en"
                ? `${functionsCount} functions · ${examplesCount || 40} examples · 10 SVG engineering wizards`
                : `${functionsCount} инженерных функций · ${examplesCount || 40} примеров · 10 SVG-мастеров`}
            </div>
          </div>
          <button type="button" className="om-mini-btn" aria-label="Закрыть" onClick={onClose}>
            ✕
          </button>
        </div>

        <div className="om-qs-grid" data-testid="quickstart-grid">
          <section className="om-qs-section">
            <div className="om-qs-section-title">
              {lang === "en"
                ? "1. Engineering Wizards (10 SVG Calculators)"
                : "1. Инженерные мастера (10 SVG-калькуляторов)"}
            </div>
            <div className="om-qs-btn-grid">
              {wizards.map((w) => (
                <button
                  key={w.id}
                  type="button"
                  className="om-qs-btn"
                  onClick={() => run(w.id)}
                >
                  {lang === "en" ? w.en : w.ru}
                </button>
              ))}
            </div>
          </section>

          <section className="om-qs-section">
            <div className="om-qs-section-title">
              {lang === "en"
                ? "2. Analysis, Optimization & Quality Control"
                : "2. Анализ, оптимизация и контроль качества"}
            </div>
            <div className="om-qs-btn-grid">
              {analysis.map((a) => (
                <button
                  key={a.id}
                  type="button"
                  className="om-qs-btn"
                  onClick={() => run(a.id)}
                >
                  {lang === "en" ? a.en : a.ru}
                </button>
              ))}
            </div>
          </section>

          <section className="om-qs-section">
            <div className="om-qs-section-title">
              {lang === "en"
                ? "3. Examples Gallery, Handbook & Verification"
                : "3. Галерея примеров, справочник и верификация"}
            </div>
            <div className="om-qs-btn-list">
              {libraries.map((lib) => (
                <button
                  key={lib.id}
                  type="button"
                  className="om-qs-btn"
                  onClick={() => run(lib.id)}
                >
                  {lang === "en" ? lib.en : lib.ru}
                </button>
              ))}
            </div>
          </section>

          <section className="om-qs-section">
            <div className="om-qs-section-title">
              {lang === "en"
                ? "4. Exchange Formats, Reports & CAD"
                : "4. Форматы обмена, отчёты и САПР"}
            </div>
            <table className="om-eng-table om-qs-formats-table">
              <tbody>
                <tr>
                  <th>{lang === "en" ? "Import" : "Импорт"}</th>
                  <td>.mcdx (Mathcad Prime), .sm (SMath), .m (MATLAB), .ipynb, .xlsx, .csv / .tsv, .omath.json</td>
                </tr>
                <tr>
                  <th>{lang === "en" ? "Reports" : "Отчёты"}</th>
                  <td>PDF 2D (+ штамп SHA-256), DOCX (нативный OMML + BOM ГОСТ), LaTeX (ГОСТ / IEEE), HTML, Markdown, XLSX, ZIP</td>
                </tr>
                <tr>
                  <th>{lang === "en" ? "Code & CAD" : "Код и САПР"}</th>
                  <td>Python (.py), MATLAB (.m), Jupyter (.ipynb), DXF R12 (рамка ГОСТ 2.104), 3D STL, STEP AP214</td>
                </tr>
              </tbody>
            </table>
          </section>
        </div>

        <div className="om-modal-footer">
          <span className="om-hint">
            {lang === "en"
              ? "Tip: press Ctrl+K anywhere for instant command search, or F1 for keyboard shortcuts."
              : "Подсказка: нажмите Ctrl+K для быстрого поиска любой команды или F1 для шпаргалки клавиш."}
          </span>
          <button type="button" className="om-btn om-btn-primary" onClick={onClose}>
            {lang === "en" ? "Close" : "Закрыть"}
          </button>
        </div>
      </div>
    </div>
  );
};
