import React, { useState } from "react";
import { useI18n } from "../i18n";
import type { Region } from "../types";

export interface SnippetBlockTemplate {
  dx: number;
  dy: number;
  region: Partial<Region> & { kind: Region["kind"] };
}

export interface SnippetItem {
  id: string;
  name: string;
  builtin?: boolean;
  blocks: SnippetBlockTemplate[];
}

const SNIPPETS_STORAGE_KEY = "openmath_snippets_v1";

const BUILTIN_SNIPPETS: SnippetItem[] = [
  {
    id: "builtin_strength_check",
    name: "Проверка прочности σ ≤ Ry",
    builtin: true,
    blocks: [
      {
        dx: 0,
        dy: 0,
        region: {
          kind: "text",
          width: 165,
          text: "Проверка прочности сечения (σ ≤ R_y)",
          text_style: "heading",
        },
      },
      {
        dx: 0,
        dy: 14,
        region: {
          kind: "math",
          width: 80,
          expression: "R_y_chk := 240 MPa",
          operator: "define",
        },
      },
      {
        dx: 85,
        dy: 14,
        region: {
          kind: "math",
          width: 80,
          expression: "sigma_chk := 150 MPa",
          operator: "define",
        },
      },
      {
        dx: 0,
        dy: 30,
        region: {
          kind: "math",
          width: 165,
          expression: "k_zap_chk := R_y_chk / sigma_chk",
          operator: "define_eval",
        },
      },
    ],
  },
  {
    id: "builtin_section_header",
    name: "Шапка раздела",
    builtin: true,
    blocks: [
      {
        dx: 0,
        dy: 0,
        region: {
          kind: "text",
          width: 165,
          text: "Раздел 1. Исходные данные и расчётная схема",
          text_style: "heading",
        },
      },
      {
        dx: 0,
        dy: 14,
        region: {
          kind: "text",
          width: 165,
          text: "Расчёт выполнен в соответствии с действующими нормами ГОСТ и СП.",
          text_style: "body",
        },
      },
    ],
  },
  {
    id: "builtin_gost_beam",
    name: "Расчёт по ГОСТ",
    builtin: true,
    blocks: [
      {
        dx: 0,
        dy: 0,
        region: {
          kind: "area",
          width: 165,
          area_title: "Параметры профиля по ГОСТ 8239 / ГОСТ 27772",
          area_collapsed: false,
          area_height_mm: 52,
        },
      },
      {
        dx: 0,
        dy: 16,
        region: {
          kind: "math",
          width: 165,
          expression: 'W_gost := gost_ibeam("20", "Wx")',
          operator: "define_eval",
          result_unit: "cm^3",
        },
      },
      {
        dx: 0,
        dy: 32,
        region: {
          kind: "math",
          width: 165,
          expression: 'Ry_gost := gost_steel("С245", "Ry")',
          operator: "define_eval",
          result_unit: "MPa",
        },
      },
    ],
  },
];

function loadCustomSnippets(): SnippetItem[] {
  try {
    const raw = window.localStorage.getItem(SNIPPETS_STORAGE_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    return Array.isArray(parsed) ? (parsed as SnippetItem[]) : [];
  } catch {
    return [];
  }
}

function saveCustomSnippets(items: SnippetItem[]): void {
  try {
    window.localStorage.setItem(SNIPPETS_STORAGE_KEY, JSON.stringify(items));
  } catch {
    // ignore storage quota errors
  }
}

interface UnitsPaletteProps {
  onInsertLatex: (snippet: string) => void;
  selectedRegions?: Region[];
  onInsertSnippet?: (snippet: SnippetItem) => void;
}

const OPERATORS = [
  { label: "a/b", title: "Fraction", latex: "\\frac{#0}{#?}" },
  { label: "√x", title: "Square root", latex: "\\sqrt{#0}" },
  { label: "ⁿ√x", title: "Nth root", latex: "\\sqrt[#?]{#0}" },
  { label: "xⁿ", title: "Power", latex: "^{#0}" },
  { label: "xᵢ", title: "Subscript", latex: "_{#0}" },
  { label: "∫", title: "Definite integral", latex: "\\int_{0}^{1} #0 \\,dx" },
  { label: "∑", title: "Summation", latex: "\\sum_{i=1}^{n} #0" },
  { label: "[M]", title: "2x2 Matrix", latex: "\\begin{bmatrix} 1 & 0 \\\\ 0 & 1 \\end{bmatrix}" },
  { label: ":=", title: "Define", latex: ":=" },
  { label: "→", title: "Symbolic", latex: "\\rightarrow " },
];

const GREEK = [
  { label: "α", latex: "\\alpha " },
  { label: "β", latex: "\\beta " },
  { label: "γ", latex: "\\gamma " },
  { label: "δ", latex: "\\delta " },
  { label: "ε", latex: "\\varepsilon " },
  { label: "η", latex: "\\eta " },
  { label: "θ", latex: "\\theta " },
  { label: "λ", latex: "\\lambda " },
  { label: "μ", latex: "\\mu " },
  { label: "π", latex: "\\pi " },
  { label: "ρ", latex: "\\rho " },
  { label: "σ", latex: "\\sigma " },
  { label: "τ", latex: "\\tau " },
  { label: "φ", latex: "\\varphi " },
  { label: "ω", latex: "\\omega " },
  { label: "Δ", latex: "\\Delta " },
];

const UNITS = [
  "mm", "cm", "m", "km",
  "N", "kN", "MN",
  "Pa", "kPa", "MPa", "GPa",
  "N*m", "kN*m",
  "W", "kW", "MW",
  "rpm", "rad/s", "deg",
  "kg", "kg/m^3", "s", "hour",
];

export const UnitsPalette: React.FC<UnitsPaletteProps> = ({
  onInsertLatex,
  selectedRegions = [],
  onInsertSnippet,
}) => {
  const { t } = useI18n();
  const [tab, setTab] = useState<"ops" | "snippets">("ops");
  const [customSnippets, setCustomSnippets] = useState<SnippetItem[]>(() => loadCustomSnippets());
  const [snippetName, setSnippetName] = useState<string>("");

  const handleSaveSelected = () => {
    if (selectedRegions.length === 0) return;
    const minX = Math.min(...selectedRegions.map((r) => r.x));
    const minY = Math.min(...selectedRegions.map((r) => r.y));
    const blocks: SnippetBlockTemplate[] = selectedRegions.map((r) => {
      const { id: _id, result: _res, page: _p, ...rest } = r;
      return {
        dx: Math.round(r.x - minX),
        dy: Math.round(r.y - minY),
        region: rest,
      };
    });
    const cleanName =
      snippetName.trim() ||
      selectedRegions[0].expression?.slice(0, 24) ||
      selectedRegions[0].text?.slice(0, 24) ||
      `Сниппет ${customSnippets.length + 1}`;
    const item: SnippetItem = {
      id: `snip_${Date.now().toString(36)}`,
      name: cleanName,
      builtin: false,
      blocks,
    };
    const next = [item, ...customSnippets];
    setCustomSnippets(next);
    saveCustomSnippets(next);
    setSnippetName("");
  };

  const handleDeleteCustom = (id: string) => {
    const next = customSnippets.filter((s) => s.id !== id);
    setCustomSnippets(next);
    saveCustomSnippets(next);
  };

  return (
    <aside className="om-palette">
      <div className="om-palette-tabs" role="tablist" aria-label="Разделы палитры">
        <button
          type="button"
          role="tab"
          aria-selected={tab === "ops"}
          className={`om-palette-tab ${tab === "ops" ? "om-palette-tab-active" : ""}`}
          onClick={() => setTab("ops")}
        >
          {t("palette.tabOps")}
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={tab === "snippets"}
          className={`om-palette-tab ${tab === "snippets" ? "om-palette-tab-active" : ""}`}
          onClick={() => setTab("snippets")}
        >
          {t("palette.tabSnippets")}
        </button>
      </div>

      {tab === "ops" ? (
        <>
          <div className="om-palette-section">
            <div className="om-palette-title">{t("palette.operators")}</div>
            <div className="om-palette-grid">
              {OPERATORS.map((op) => (
                <button
                  key={op.label}
                  type="button"
                  className="om-chip"
                  title={op.title}
                  onMouseDown={(e) => {
                    e.preventDefault();
                    onInsertLatex(op.latex);
                  }}
                >
                  {op.label}
                </button>
              ))}
            </div>
          </div>

          <div className="om-palette-section">
            <div className="om-palette-title">{t("palette.greek")}</div>
            <div className="om-palette-grid om-grid-4">
              {GREEK.map((g) => (
                <button
                  key={g.label}
                  type="button"
                  className="om-chip"
                  onMouseDown={(e) => {
                    e.preventDefault();
                    onInsertLatex(g.latex);
                  }}
                >
                  {g.label}
                </button>
              ))}
            </div>
          </div>

          <div className="om-palette-section">
            <div className="om-palette-title">{t("palette.units")}</div>
            <div className="om-palette-grid">
              {UNITS.map((u) => (
                <button
                  key={u}
                  type="button"
                  className="om-chip om-chip-unit"
                  onMouseDown={(e) => {
                    e.preventDefault();
                    onInsertLatex(`\\,\\mathrm{${u}}`);
                  }}
                >
                  {u}
                </button>
              ))}
            </div>
          </div>
        </>
      ) : (
        <div className="om-snippets-panel" aria-label="Библиотека сниппетов">
          <div className="om-palette-section">
            <div className="om-palette-title">{t("snippets.saveTitle")}</div>
            <div className="om-snippet-save-box">
              <input
                type="text"
                className="om-mini-input"
                placeholder={t("snippets.namePlaceholder")}
                value={snippetName}
                onChange={(e) => setSnippetName(e.target.value)}
              />
              <button
                type="button"
                className="om-mini-btn om-btn-primary"
                disabled={selectedRegions.length === 0}
                onClick={handleSaveSelected}
              >
                {t("snippets.saveBtn")} ({selectedRegions.length})
              </button>
            </div>
            {selectedRegions.length === 0 && (
              <div className="om-snippet-hint">{t("snippets.selectHint")}</div>
            )}
          </div>

          <div className="om-palette-section">
            <div className="om-palette-title">{t("snippets.builtin")}</div>
            <div className="om-snippet-list">
              {BUILTIN_SNIPPETS.map((sn) => (
                <button
                  key={sn.id}
                  type="button"
                  className="om-snippet-card"
                  onClick={() => onInsertSnippet?.(sn)}
                >
                  <span className="om-snippet-name">{sn.name}</span>
                  <span className="om-snippet-meta">{sn.blocks.length} бл.</span>
                </button>
              ))}
            </div>
          </div>

          {customSnippets.length > 0 && (
            <div className="om-palette-section">
              <div className="om-palette-title">{t("snippets.custom")}</div>
              <div className="om-snippet-list">
                {customSnippets.map((sn) => (
                  <div key={sn.id} className="om-snippet-custom-row">
                    <button
                      type="button"
                      className="om-snippet-card"
                      onClick={() => onInsertSnippet?.(sn)}
                    >
                      <span className="om-snippet-name">{sn.name}</span>
                      <span className="om-snippet-meta">{sn.blocks.length} бл.</span>
                    </button>
                    <button
                      type="button"
                      className="om-mini-btn"
                      title="Удалить сниппет"
                      onClick={() => handleDeleteCustom(sn.id)}
                    >
                      ×
                    </button>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      )}
    </aside>
  );
};
