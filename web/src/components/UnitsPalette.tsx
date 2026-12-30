import React, { useState } from "react";
import { ChevronDown, PanelLeftClose, PanelLeftOpen } from "lucide-react";
import { useI18n } from "../i18n";
import katex from "katex";
import { MATHCAD_GREEK_MAP } from "../mathShortcuts";
import type { Region } from "../types";

const UNIT_RU_LABELS: Record<string, string> = {
  mm: "мм",
  cm: "см",
  m: "м",
  km: "км",
  N: "Н",
  kN: "кН",
  MN: "МН",
  Pa: "Па",
  kPa: "кПа",
  MPa: "МПа",
  GPa: "ГПа",
  "N*m": "Н·м",
  "kN*m": "кН·м",
  W: "Вт",
  kW: "кВт",
  MW: "МВт",
  rpm: "об/мин",
  "rad/s": "рад/с",
  deg: "град",
  kg: "кг",
  "kg/m^3": "кг/м³",
  s: "с",
  hour: "ч",
};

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

const SYMBOLIC_KEYWORDS: ReadonlyArray<{ label: string; title: string; latex: string }> = [
  { label: "simplify", title: "Упростить (→ simplify)", latex: "\\rightarrow \\mathrm{simplify}" },
  { label: "expand", title: "Раскрыть скобки (→ expand)", latex: "\\rightarrow \\mathrm{expand}" },
  { label: "factor", title: "Разложить на множители (→ factor)", latex: "\\rightarrow \\mathrm{factor}" },
  { label: "parfrac", title: "Простейшие дроби (→ parfrac, s)", latex: "\\rightarrow \\mathrm{parfrac},\\, s" },
  { label: "collect", title: "Сгруппировать (→ collect, x)", latex: "\\rightarrow \\mathrm{collect},\\, x" },
  { label: "coeffs", title: "Коэффициенты полинома (→ coeffs, x)", latex: "\\rightarrow \\mathrm{coeffs},\\, x" },
  { label: "assume", title: "Предположение (→ assume, x>0)", latex: "\\rightarrow \\mathrm{assume},\\, x>0" },
  { label: "rewrite", title: "Переписать (→ rewrite, exp)", latex: "\\rightarrow \\mathrm{rewrite},\\, \\mathrm{exp}" },
  { label: "laplace", title: "Лаплас (→ laplace, t, s)", latex: "\\rightarrow \\mathrm{laplace},\\, t,\\, s" },
  { label: "fourier", title: "Фурье (→ fourier, t, w)", latex: "\\rightarrow \\mathrm{fourier},\\, t,\\, w" },
  { label: "ztrans", title: "Z-преобр. (→ ztrans, n, z)", latex: "\\rightarrow \\mathrm{ztrans},\\, n,\\, z" },
  { label: "eigenvals", title: "Собств. знач. (→ eigenvals)", latex: "\\rightarrow \\mathrm{eigenvals}" },
  { label: "substitute", title: "Подставить (→ substitute, x=2)", latex: "\\rightarrow \\mathrm{substitute},\\, x=2" },
  { label: "float", title: "Десятичная точность (→ float, 4)", latex: "\\rightarrow \\mathrm{float},\\, 4" },
  { label: "solve", title: "Решить уравнение (→ solve, x)", latex: "\\rightarrow \\mathrm{solve},\\, x" },
];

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
  {
    id: "builtin_fem_plane_stress",
    name: "2D МКЭ пластина Мизеса (fem_plane_stress)",
    builtin: true,
    blocks: [
      {
        dx: 0,
        dy: 0,
        region: {
          kind: "text",
          width: 165,
          text: "2D МКЭ пластина (плоское напряжённое состояние, Мизес)",
          text_style: "heading",
        },
      },
      {
        dx: 0,
        dy: 14,
        region: {
          kind: "math",
          width: 165,
          expression: "mesh_pl := fem_rect_mesh(0.6 m, 0.2 m, 6, 3)",
          operator: "define",
        },
      },
      {
        dx: 0,
        dy: 28,
        region: {
          kind: "math",
          width: 165,
          expression:
            'res_pl := fem_plane_stress(fem_mesh_nodes(mesh_pl), fem_mesh_elements(mesh_pl), 206 GPa, 0.3, 10 mm, [["left", "fixed"]], [["right", 0, -20 kN]])',
          operator: "define",
        },
      },
      {
        dx: 0,
        dy: 46,
        region: {
          kind: "math",
          width: 165,
          expression: "sigma_vm_pl := fem_plate_max_vm(res_pl)",
          operator: "define_eval",
          result_unit: "MPa",
          show_substitution: false,
        },
      },
    ],
  },
  {
    id: "builtin_fem_thermal_2d",
    name: "2D Тепловой МКЭ (fem_thermal_2d)",
    builtin: true,
    blocks: [
      {
        dx: 0,
        dy: 0,
        region: {
          kind: "text",
          width: 165,
          text: "2D Тепловой МКЭ (стационарная теплопроводность + конвекция)",
          text_style: "heading",
        },
      },
      {
        dx: 0,
        dy: 14,
        region: {
          kind: "math",
          width: 165,
          expression: "mesh_th := fem_rect_mesh(0.1 m, 0.04 m, 6, 3)",
          operator: "define",
        },
      },
      {
        dx: 0,
        dy: 28,
        region: {
          kind: "math",
          width: 165,
          expression:
            'res_th := fem_thermal_2d(fem_mesh_nodes(mesh_th), fem_mesh_elements(mesh_th), 200 W/(m*K), 5 mm, [["left", 85]], 0, [["right", 25, 25]])',
          operator: "define",
        },
      },
      {
        dx: 0,
        dy: 46,
        region: {
          kind: "math",
          width: 165,
          expression: "T_max_th := fem_thermal_t_max(res_th)",
          operator: "define_eval",
          show_substitution: false,
        },
      },
    ],
  },
  {
    id: "builtin_fem_truss_3d",
    name: "3D Ферма (fem_truss_3d)",
    builtin: true,
    blocks: [
      {
        dx: 0,
        dy: 0,
        region: {
          kind: "text",
          width: 165,
          text: "3D Пространственная ферма-тренога МКЭ (fem_truss_3d)",
          text_style: "heading",
        },
      },
      {
        dx: 0,
        dy: 14,
        region: {
          kind: "math",
          width: 165,
          expression: "nodes_t3 := [[0, 0, 0], [2, 0, 0], [1, 1.732, 0], [1, 0.577, 2.5]]",
          operator: "define",
        },
      },
      {
        dx: 0,
        dy: 28,
        region: {
          kind: "math",
          width: 165,
          expression:
            "res_t3 := fem_truss_3d(nodes_t3, [[0, 3], [1, 3], [2, 3]], 206 GPa, 10 cm^2, [[0, 1, 1, 1], [1, 1, 1, 1], [2, 1, 1, 1]], [[3, 0 kN, 0 kN, -30 kN]])",
          operator: "define",
        },
      },
      {
        dx: 0,
        dy: 46,
        region: {
          kind: "math",
          width: 165,
          expression: "sigma_t3 := fem_truss3d_max_stress(res_t3)",
          operator: "define_eval",
          result_unit: "MPa",
          show_substitution: false,
        },
      },
    ],
  },
  {
    id: "builtin_lqr_kalman",
    name: "LQR + Фильтр Калмана",
    builtin: true,
    blocks: [
      {
        dx: 0,
        dy: 0,
        region: {
          kind: "text",
          width: 165,
          text: "Синтез LQR-регулятора и 1D фильтр Калмана",
          text_style: "heading",
        },
      },
      {
        dx: 0,
        dy: 14,
        region: {
          kind: "math",
          width: 165,
          expression: "lqr_s := lqr_gain([[0, 1], [0, -0.5]], [[0], [1]], [[10, 0], [0, 1]], [[1]])",
          operator: "define",
        },
      },
      {
        dx: 0,
        dy: 28,
        region: {
          kind: "math",
          width: 80,
          expression: "K_lqr_s := lqr_K(lqr_s)",
          operator: "define_eval",
          show_substitution: false,
        },
      },
      {
        dx: 85,
        dy: 28,
        region: {
          kind: "math",
          width: 80,
          expression: "kf_s := kalman_filter_1d([5.4, 4.7, 5.2, 4.9, 5.1], 0.02, 0.36, 5.0, 0.5)",
          operator: "define",
        },
      },
      {
        dx: 0,
        dy: 44,
        region: {
          kind: "math",
          width: 165,
          expression: "x_kf_s := kalman_x_est(kf_s)",
          operator: "define_eval",
          show_substitution: false,
        },
      },
    ],
  },
  {
    id: "builtin_iso286_fit",
    name: "Посадка ГОСТ 25346 (iso286_fit)",
    builtin: true,
    blocks: [
      {
        dx: 0,
        dy: 0,
        region: {
          kind: "text",
          width: 165,
          text: "Расчёт посадки Ø50 H7/g6 по ГОСТ 25346 (ISO 286)",
          text_style: "heading",
        },
      },
      {
        dx: 0,
        dy: 14,
        region: {
          kind: "math",
          width: 78,
          expression: "d_fit_s := 50 mm",
          operator: "define",
        },
      },
      {
        dx: 84,
        dy: 14,
        region: {
          kind: "math",
          width: 82,
          expression: 'S_max_s := iso286_fit(d_fit_s, "H7", "g6", "S_max")',
          operator: "define_eval",
          show_substitution: false,
        },
      },
      {
        dx: 0,
        dy: 30,
        region: {
          kind: "math",
          width: 165,
          expression: 'S_min_s := iso286_fit(d_fit_s, "H7", "g6", "S_min")',
          operator: "define_eval",
          show_substitution: false,
        },
      },
    ],
  },
  {
    id: "builtin_sp16_column",
    name: "Устойчивость колонны СП 16 (sp16_column_stability)",
    builtin: true,
    blocks: [
      {
        dx: 0,
        dy: 0,
        region: {
          kind: "text",
          width: 165,
          text: "Проверка устойчивости стальной колонны по СП 16.13330",
          text_style: "heading",
        },
      },
      {
        dx: 0,
        dy: 14,
        region: {
          kind: "math",
          width: 165,
          expression:
            'phi_col_s := sp16_column_stability(1200 kN, 82 cm^2, 6.2 cm, 4.5 m, 240 MPa, "b", 206000 MPa, "phi")',
          operator: "define_eval",
          show_substitution: false,
        },
      },
      {
        dx: 0,
        dy: 30,
        region: {
          kind: "math",
          width: 165,
          expression:
            'util_col_s := sp16_column_stability(1200 kN, 82 cm^2, 6.2 cm, 4.5 m, 240 MPa, "b", 206000 MPa, "util")',
          operator: "define_eval",
          show_substitution: false,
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
  { label: "a/b", ru: "Дробь", key: "/", preview: "\\frac{a}{b}", title: "Fraction", latex: "\\frac{#0}{#?}" },
  { label: "√x", ru: "Квадратный корень", key: "\\sqrt", preview: "\\sqrt{x}", title: "Square root", latex: "\\sqrt{#0}" },
  { label: "ⁿ√x", ru: "Корень степени n", key: "\\sqrt[n]", preview: "\\sqrt[n]{x}", title: "Nth root", latex: "\\sqrt[#?]{#0}" },
  { label: "xⁿ", ru: "Степень", key: "^", preview: "x^n", title: "Power", latex: "^{#0}" },
  { label: "xᵢ", ru: "Нижний индекс", key: "_", preview: "x_i", title: "Subscript", latex: "_{#0}" },
  { label: "∫", ru: "Определенный интеграл", key: "\\int", preview: "\\int", title: "Definite integral", latex: "\\int_{0}^{1} #0 \\,dx" },
  { label: "∑", ru: "Сумма", key: "\\sum", preview: "\\sum", title: "Summation", latex: "\\sum_{i=1}^{n} #0" },
  { label: "[M]", ru: "Матрица 2×2", key: "Ctrl+M", preview: "[M]", title: "2x2 Matrix", latex: "\\begin{bmatrix} 1 & 0 \\\\ 0 & 1 \\end{bmatrix}" },
  { label: ":=", ru: "Присваивание", key: ":", preview: ":=", title: "Define", latex: ":=" },
  { label: "→", ru: "Символьное вычисление", key: "\\rightarrow", preview: "\\rightarrow", title: "Symbolic", latex: "\\rightarrow " },
].map((op) => ({
  ...op,
  html: katex.renderToString(op.preview, { output: "html", trust: false }),
}));

const greekHints = new Map(Object.entries(MATHCAD_GREEK_MAP).map(([key, symbol]) =>
  [symbol.unicode, symbol.name + " · " + key + " + Ctrl+G"] as const
));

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
  const { t, lang } = useI18n();
  const isRu = lang === "ru";
  const [tab, setTab] = useState<"ops" | "snippets">("ops");
  const [collapsed, setCollapsed] = useState<boolean>(false);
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

  if (collapsed) {
    return (
      <aside className="om-palette om-palette-collapsed" aria-label="Палитра операторов (свёрнута)">
        <button
          type="button"
          className="om-palette-collapse-btn"
          title="Развернуть палитру операторов и сниппетов"
          aria-label="Развернуть палитру"
          onClick={() => setCollapsed(false)}
        >
          <PanelLeftOpen size={15} strokeWidth={1.75} />
        </button>
      </aside>
    );
  }

  return (
    <aside className="om-palette">
      <div className="om-palette-head">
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
        <button
          type="button"
          className="om-palette-collapse-btn"
          title="Свернуть палитру"
          aria-label="Свернуть палитру"
          onClick={() => setCollapsed(true)}
        >
          <PanelLeftClose size={15} strokeWidth={1.75} />
        </button>
      </div>

      {tab === "ops" ? (
        <>
          <details className="om-palette-section" open>
            <summary className="om-palette-title">{t("palette.operators")}<ChevronDown size={13} /></summary>
            <div className="om-palette-grid om-op-grid">
              {OPERATORS.map((op) => (
                <button
                  key={op.label}
                  type="button"
                  className="om-chip"
                  aria-label={op.label}
                  title={(isRu ? op.ru : op.title) + " · " + op.key}
                  onMouseDown={(e) => e.preventDefault()}
                  onClick={() => onInsertLatex(op.latex)}
                >
                  <span aria-hidden="true" dangerouslySetInnerHTML={{ __html: op.html }} />
                </button>
              ))}
            </div>
          </details>

          <details className="om-palette-section" open>
            <summary className="om-palette-title">{t("palette.greek")}<ChevronDown size={13} /></summary>
            <div className="om-palette-grid om-grid-4">
              {GREEK.map((g) => (
                <button
                  key={g.label}
                  title={greekHints.get(g.label)}
                  type="button"
                  className="om-chip"
                  onMouseDown={(e) => e.preventDefault()}
                  onClick={() => onInsertLatex(g.latex)}
                >
                  {g.label}
                </button>
              ))}
            </div>
          </details>

          <details className="om-palette-section" open>
            <summary className="om-palette-title">{t("palette.units")}<ChevronDown size={13} /></summary>
            <div className="om-palette-grid">
              {UNITS.map((u) => (
                <button
                  key={u}
                  type="button"
                  className="om-chip om-chip-unit"
                  title={u + " · Ctrl+Space"}
                  onMouseDown={(e) => e.preventDefault()}
                  onClick={() => onInsertLatex(`\\,\\mathrm{${u}}`)}
                >
                  {isRu ? UNIT_RU_LABELS[u] || u : u}
                </button>
              ))}
            </div>
          </details>

          <details className="om-palette-section" data-testid="palette-symbolic-section">
            <summary className="om-palette-title">
              {isRu ? "Символика →" : "Symbolic (→)"}<ChevronDown size={13} />
            </summary>
            <div className="om-palette-grid om-grid-2 om-symbolic-grid">
              {SYMBOLIC_KEYWORDS.map((kw) => (
                <button
                  key={kw.label}
                  type="button"
                  className="om-chip"
                  title={kw.title}
                  onMouseDown={(e) => e.preventDefault()}
                  onClick={() => onInsertLatex(kw.latex)}
                >
                  {kw.label}
                </button>
              ))}
            </div>
          </details>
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
