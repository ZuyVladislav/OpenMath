import { CloseIcon } from "./CloseIcon";
import React from "react";
import { useI18n } from "../i18n";

interface HotkeysModalProps {
  onClose: () => void;
}

interface HotkeyGroup {
  title: string;
  items: Array<{ keys: string; desc: string }>;
}

const HOTKEY_GROUPS: HotkeyGroup[] = [
  {
    title: "Ввод формул (MathLive, 1-в-1 с Mathcad Prime)",
    items: [
      { keys: ":", desc: "Оператор присваивания (:=)" },
      { keys: "=", desc: "Вычислить численное значение" },
      { keys: "/", desc: "Дробь (числитель / знаменатель)" },
      { keys: "^ / _", desc: "Степень / нижний индекс" },
      { keys: "Space", desc: "Выход из знаменателя, степени или индекса" },
      { keys: "\\", desc: "Ввод LaTeX-символа (например \\sigma, \\alpha, \\pi)" },
      { keys: '"', desc: "Создать текстовый блок из красного курсора (+)" },
    ],
  },
  {
    title: "Вставка блоков на лист A4",
    items: [
      { keys: "Двойной клик", desc: "Создать формулу в точке клика" },
      { keys: "Ctrl + Shift + T", desc: "Вставить текстовый блок" },
      { keys: "Ctrl + Shift + M", desc: "Вставить матрицу 2×2" },
      { keys: "Ctrl + Shift + P", desc: "Вставить программный блок (Mathcad / Python)" },
      { keys: "Ctrl + Shift + A", desc: "Вставить сворачиваемую область (Area)" },
      { keys: "Ctrl + 2", desc: "Вставить 2D-график XY" },
    ],
  },
  {
    title: "Редактирование, выделение и расчёт",
    items: [
      { keys: "F9", desc: "Принудительно пересчитать весь лист (с замером мс)" },
      { keys: "Ctrl + K", desc: "Командная палитра (Обзор, 10 SVG-мастеров, 276 функций, примеры)" },
      { keys: "Ctrl + F", desc: "Быстрый поиск по переменным, тексту и таблицам" },
      { keys: "Ctrl + H", desc: "Поиск и замена по листу (с Undo и пересчётом)" },
      { keys: "Ctrl + Z / Ctrl + Y", desc: "Отменить / повторить действие (+ меню истории)" },
      { keys: "↑ ↓ ← → / Shift+Стрелки", desc: "Сдвиг выделенных блоков на шаг сетки / 1 мм" },
      { keys: "Ctrl + = / Ctrl + -", desc: "Увеличить / уменьшить масштаб полотна A4 на ±10%" },
      { keys: "Ctrl + 0", desc: "Сбросить масштаб полотна A4 на 100%" },
      { keys: "Ctrl + Колесо мыши", desc: "Плавное масштабирование полотна A4" },
      { keys: "Рамка мышью / Shift+клик", desc: "Выделение нескольких блоков (marquee)" },
      { keys: "Ctrl + C / X / V", desc: "Копировать / вырезать / вставить выделенные блоки" },
      { keys: "Ctrl + D", desc: "Дублировать выделенный блок / блоки со сдвигом (с Undo)" },
      { keys: "Del / Backspace", desc: "Удалить выделенные блоки" },
      { keys: "Esc", desc: "Снять выделение или закрыть активную панель" },
    ],
  },
  {
    title: "Отчёт, печать и файлы",
    items: [
      { keys: "Ctrl + S", desc: "Быстро сохранить расчёт в файл .omath.json" },
      { keys: "Ctrl + P", desc: "Печать чистого документа A4 / ГОСТ (@media print)" },
      { keys: "Drag & Drop", desc: "Перетащить .mcdx, .omath.json, .ipynb, .sm, .m, .xlsx или .csv на окно" },
      { keys: "F1 или ?", desc: "Открыть / закрыть эту шпаргалку горячих клавиш" },
    ],
  },
];

export const HotkeysModal: React.FC<HotkeysModalProps> = ({ onClose }) => {
  const { t } = useI18n();
  return (
    <div className="om-modal-backdrop" onMouseDown={onClose}>
      <div
        className="om-modal om-hotkeys-modal"
        role="dialog"
        aria-modal="true"
        aria-label="Шпаргалка горячих клавиш"
        onMouseDown={(e) => e.stopPropagation()}
      >
        <div className="om-modal-header">
          <h3>{t("hotkeys.title")}</h3>
          <button type="button" className="om-btn" onClick={onClose}>
            <CloseIcon />
          </button>
        </div>

        <div className="om-hotkeys-grid">
          {HOTKEY_GROUPS.map((grp) => (
            <div key={grp.title} className="om-hotkeys-section">
              <div className="om-hotkeys-title">{grp.title}</div>
              <table className="om-hotkeys-table">
                <tbody>
                  {grp.items.map((it) => (
                    <tr key={it.keys}>
                      <td className="om-hotkey-keys">
                        <kbd>{it.keys}</kbd>
                      </td>
                      <td>{it.desc}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
};
