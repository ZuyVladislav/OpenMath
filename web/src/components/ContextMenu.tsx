import React, { useEffect, useRef } from "react";
import { useI18n } from "../i18n";
import type { PageSettings, Region } from "../types";

export type ContextInsertKind = "math" | "text" | "table" | "plot" | "polar" | "area" | "program";

export type ContextMenuState =
  | {
      mode: "canvas";
      clientX: number;
      clientY: number;
      page: number;
      xMm: number;
      yMm: number;
    }
  | {
      mode: "region";
      clientX: number;
      clientY: number;
      region: Region;
      canSlider: boolean;
      sliderActive: boolean;
    };

interface ContextMenuProps {
  menu: ContextMenuState;
  numberFormat?: NonNullable<PageSettings["number_format"]>;
  precision?: number;
  onClose: () => void;
  onInsertAt: (page: number, xMm: number, yMm: number, kind: ContextInsertKind) => void;
  onDuplicate: (id: string) => void;
  onDelete: (id: string) => void;
  onCopyLatex: (region: Region) => void;
  onCopyValue: (region: Region) => void;
  onToggleSubstitution: (region: Region) => void;
  onToggleSlider: (id: string) => void;
  onSetNumberFormat?: (fmt: NonNullable<PageSettings["number_format"]>) => void;
  onSetPrecision?: (prec: number) => void;
  onSetResultUnit?: (region: Region, unit: string) => void;
  onAlignRegion?: (region: Region, mode: "left" | "grid") => void;
  onShowDependencies?: (region: Region) => void;
  onUpdateRegionDirect?: (updated: Region) => void;
  onExportPlot?: (region: Region, format: "svg" | "png") => void;
  onTableAction?: (region: Region, action: "addRow" | "delRow" | "addCol" | "delCol" | "copyTsv") => void;
}

const QUICK_UNITS = ["mm", "m", "kN", "MPa", "kN*m", "deg", ""];

const FMT_OPTIONS: Array<{ id: NonNullable<PageSettings["number_format"]>; label: string }> = [
  { id: "general", label: "Общ" },
  { id: "fixed", label: "Фикс" },
  { id: "scientific", label: "Науч" },
  { id: "engineering", label: "Инж" },
];

export const ContextMenu: React.FC<ContextMenuProps> = ({
  menu,
  numberFormat = "general",
  precision = 4,
  onClose,
  onInsertAt,
  onDuplicate,
  onDelete,
  onCopyLatex,
  onCopyValue,
  onToggleSubstitution,
  onToggleSlider,
  onSetNumberFormat,
  onSetPrecision,
  onSetResultUnit,
  onAlignRegion,
  onShowDependencies,
  onUpdateRegionDirect,
  onExportPlot,
  onTableAction,
}) => {
  const { t } = useI18n();
  const rootRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    const onDown = (e: MouseEvent) => {
      if (rootRef.current && !rootRef.current.contains(e.target as Node)) {
        onClose();
      }
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("mousedown", onDown, true);
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("mousedown", onDown, true);
      window.removeEventListener("keydown", onKey);
    };
  }, [onClose]);

  const menuW = 248;
  const estH =
    menu.mode === "canvas"
      ? 265
      : menu.region.kind === "math"
        ? 390
        : menu.region.kind === "plot"
          ? 320
          : menu.region.kind === "table"
            ? 290
            : 190;
  const left = Math.min(menu.clientX, Math.max(8, window.innerWidth - menuW - 8));
  const top = Math.min(menu.clientY, Math.max(8, window.innerHeight - estH - 8));

  return (
    <div
      ref={rootRef}
      className="om-context-menu"
      role="menu"
      aria-label="Контекстное меню"
      style={{ left: `${left}px`, top: `${top}px`, minWidth: `${menuW}px` }}
      onContextMenu={(e) => e.preventDefault()}
    >
      {menu.mode === "canvas" ? (
        <>
          <div className="om-ctx-header">
            {t("ctx.insertAt")} ({Math.round(menu.xMm)}×{Math.round(menu.yMm)} мм)
          </div>
          {(
            [
              ["math", t("ctx.addMath")],
              ["text", t("ctx.addText")],
              ["table", t("ctx.addTable")],
              ["plot", t("ctx.addPlot")],
              ["polar", t("ctx.addPolar")],
              ["area", t("ctx.addArea")],
              ["program", t("ctx.addProgram")],
            ] as const
          ).map(([kind, label]) => (
            <button
              key={kind}
              type="button"
              role="menuitem"
              className="om-ctx-item"
              onClick={() => {
                onInsertAt(menu.page, menu.xMm, menu.yMm, kind);
                onClose();
              }}
            >
              {label}
            </button>
          ))}
        </>
      ) : (
        <>
          <button
            type="button"
            role="menuitem"
            className="om-ctx-item"
            onClick={() => {
              onDuplicate(menu.region.id);
              onClose();
            }}
          >
            {t("ctx.duplicate")}
          </button>

          {menu.region.kind === "math" && (
            <>
              <button
                type="button"
                role="menuitem"
                className="om-ctx-item"
                onClick={() => {
                  onCopyLatex(menu.region);
                  onClose();
                }}
              >
                {t("ctx.copyLatex")}
              </button>
              <button
                type="button"
                role="menuitem"
                className="om-ctx-item"
                onClick={() => {
                  onCopyValue(menu.region);
                  onClose();
                }}
              >
                {t("ctx.copyValue")}
              </button>
              <button
                type="button"
                role="menuitem"
                className="om-ctx-item"
                onClick={() => {
                  onToggleSubstitution(menu.region);
                  onClose();
                }}
              >
                {t("ctx.toggleSub")} ({menu.region.show_substitution ? "ON" : "OFF"})
              </button>
              {menu.canSlider && (
                <button
                  type="button"
                  role="menuitem"
                  className="om-ctx-item"
                  onClick={() => {
                    onToggleSlider(menu.region.id);
                    onClose();
                  }}
                >
                  {t("ctx.toggleSlider")} ({menu.sliderActive ? "ON" : "OFF"})
                </button>
              )}

              {(onSetNumberFormat || onSetPrecision) && (
                <>
                  <div className="om-ctx-sep" />
                  <div className="om-ctx-section-lbl">Формат числа и точность</div>
                  <div className="om-ctx-pills">
                    {onSetNumberFormat &&
                      FMT_OPTIONS.map((opt) => (
                        <button
                          key={opt.id}
                          type="button"
                          className={`om-ctx-pill ${numberFormat === opt.id ? "om-ctx-pill-active" : ""}`}
                          onClick={() => {
                            onSetNumberFormat(opt.id);
                            onClose();
                          }}
                        >
                          {opt.label}
                        </button>
                      ))}
                    {onSetPrecision &&
                      [2, 4, 6].map((pVal) => (
                        <button
                          key={pVal}
                          type="button"
                          className={`om-ctx-pill ${precision === pVal ? "om-ctx-pill-active" : ""}`}
                          title={`Знаков: ${pVal}`}
                          onClick={() => {
                            onSetPrecision(pVal);
                            onClose();
                          }}
                        >
                          .{pVal}
                        </button>
                      ))}
                  </div>
                </>
              )}

              {onSetResultUnit && (
                <>
                  <div className="om-ctx-section-lbl">Единицы результата</div>
                  <div className="om-ctx-pills">
                    {QUICK_UNITS.map((u) => {
                      const lbl =
                        u === "mm"
                          ? "мм"
                          : u === "m"
                            ? "м"
                            : u === "kN"
                              ? "кН"
                              : u === "MPa"
                                ? "МПа"
                                : u === "kN*m"
                                  ? "кН·м"
                                  : u === "deg"
                                    ? "°"
                                    : "Сброс";
                      const active = (menu.region.result_unit || "") === u;
                      return (
                        <button
                          key={u || "reset"}
                          type="button"
                          className={`om-ctx-pill ${active ? "om-ctx-pill-active" : ""}`}
                          onClick={() => {
                            onSetResultUnit(menu.region, u);
                            onClose();
                          }}
                        >
                          {lbl}
                        </button>
                      );
                    })}
                  </div>
                </>
              )}

              {onShowDependencies && (
                <>
                  <div className="om-ctx-sep" />
                  <button
                    type="button"
                    role="menuitem"
                    className="om-ctx-item"
                    onClick={() => {
                      onShowDependencies(menu.region);
                      onClose();
                    }}
                  >
                    Показать зависимости (граф)
                  </button>
                </>
              )}
            </>
          )}

          {menu.region.kind === "plot" && (
            <>
              <div className="om-ctx-sep" />
              {onUpdateRegionDirect && (
                <>
                  <div className="om-ctx-section-lbl">Стиль и оси графика</div>
                  <div className="om-ctx-pills">
                    {(
                      [
                        ["xy", "XY"],
                        ["polar", "Поляр."],
                        ["contour", "Контур"],
                        ["surface3d", "3D"],
                      ] as const
                    ).map(([pt, lbl]) => (
                      <button
                        key={pt}
                        type="button"
                        className={`om-ctx-pill ${(menu.region.plot_type || "xy") === pt ? "om-ctx-pill-active" : ""}`}
                        onClick={() => {
                          onUpdateRegionDirect({ ...menu.region, plot_type: pt });
                          onClose();
                        }}
                      >
                        {lbl}
                      </button>
                    ))}
                  </div>
                  <div className="om-ctx-pills">
                    <button
                      type="button"
                      className={`om-ctx-pill ${menu.region.log_x ? "om-ctx-pill-active" : ""}`}
                      onClick={() => {
                        onUpdateRegionDirect({ ...menu.region, log_x: !menu.region.log_x });
                        onClose();
                      }}
                    >
                      Log X
                    </button>
                    <button
                      type="button"
                      className={`om-ctx-pill ${menu.region.log_y ? "om-ctx-pill-active" : ""}`}
                      onClick={() => {
                        onUpdateRegionDirect({ ...menu.region, log_y: !menu.region.log_y });
                        onClose();
                      }}
                    >
                      Log Y
                    </button>
                  </div>
                </>
              )}
              {onExportPlot && (
                <>
                  <div className="om-ctx-sep" />
                  <button
                    type="button"
                    role="menuitem"
                    className="om-ctx-item"
                    onClick={() => {
                      onExportPlot(menu.region, "svg");
                      onClose();
                    }}
                  >
                    Экспорт графика в SVG
                  </button>
                  <button
                    type="button"
                    role="menuitem"
                    className="om-ctx-item"
                    onClick={() => {
                      onExportPlot(menu.region, "png");
                      onClose();
                    }}
                  >
                    Экспорт графика в PNG
                  </button>
                </>
              )}
            </>
          )}

          {menu.region.kind === "table" && onTableAction && (
            <>
              <div className="om-ctx-sep" />
              <div className="om-ctx-section-lbl">Структура таблицы</div>
              <button
                type="button"
                role="menuitem"
                className="om-ctx-item"
                onClick={() => {
                  onTableAction(menu.region, "addRow");
                  onClose();
                }}
              >
                Добавить строку
              </button>
              <button
                type="button"
                role="menuitem"
                className="om-ctx-item"
                disabled={(menu.region.rows || []).length <= 1}
                onClick={() => {
                  onTableAction(menu.region, "delRow");
                  onClose();
                }}
              >
                Удалить последнюю строку
              </button>
              <button
                type="button"
                role="menuitem"
                className="om-ctx-item"
                onClick={() => {
                  onTableAction(menu.region, "addCol");
                  onClose();
                }}
              >
                Добавить столбец
              </button>
              <button
                type="button"
                role="menuitem"
                className="om-ctx-item"
                disabled={(menu.region.headers || []).length <= 1}
                onClick={() => {
                  onTableAction(menu.region, "delCol");
                  onClose();
                }}
              >
                Удалить последний столбец
              </button>
              <button
                type="button"
                role="menuitem"
                className="om-ctx-item"
                onClick={() => {
                  onTableAction(menu.region, "copyTsv");
                  onClose();
                }}
              >
                Копировать таблицу (TSV)
              </button>
            </>
          )}

          {onAlignRegion && (
            <>
              <div className="om-ctx-sep" />
              <div className="om-ctx-pills">
                <button
                  type="button"
                  className="om-ctx-pill"
                  onClick={() => {
                    onAlignRegion(menu.region, "left");
                    onClose();
                  }}
                >
                  К лев. краю
                </button>
                <button
                  type="button"
                  className="om-ctx-pill"
                  onClick={() => {
                    onAlignRegion(menu.region, "grid");
                    onClose();
                  }}
                >
                  По сетке
                </button>
              </div>
            </>
          )}

          <div className="om-ctx-sep" />
          <button
            type="button"
            role="menuitem"
            className="om-ctx-item om-ctx-danger"
            onClick={() => {
              onDelete(menu.region.id);
              onClose();
            }}
          >
            {t("ctx.delete")}
          </button>
        </>
      )}
    </div>
  );
};
