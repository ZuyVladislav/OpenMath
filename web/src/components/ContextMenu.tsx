import React, { useEffect, useRef } from "react";
import { useI18n } from "../i18n";
import type { Region } from "../types";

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
  onClose: () => void;
  onInsertAt: (page: number, xMm: number, yMm: number, kind: ContextInsertKind) => void;
  onDuplicate: (id: string) => void;
  onDelete: (id: string) => void;
  onCopyLatex: (region: Region) => void;
  onCopyValue: (region: Region) => void;
  onToggleSubstitution: (region: Region) => void;
  onToggleSlider: (id: string) => void;
}

export const ContextMenu: React.FC<ContextMenuProps> = ({
  menu,
  onClose,
  onInsertAt,
  onDuplicate,
  onDelete,
  onCopyLatex,
  onCopyValue,
  onToggleSubstitution,
  onToggleSlider,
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

  const menuW = 225;
  const menuH = menu.mode === "canvas" ? 265 : 210;
  const left = Math.min(menu.clientX, Math.max(8, window.innerWidth - menuW - 8));
  const top = Math.min(menu.clientY, Math.max(8, window.innerHeight - menuH - 8));

  return (
    <div
      ref={rootRef}
      className="om-context-menu"
      role="menu"
      aria-label="Контекстное меню"
      style={{ left: `${left}px`, top: `${top}px` }}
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
