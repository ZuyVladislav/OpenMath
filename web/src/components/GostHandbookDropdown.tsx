import { useEffect, useMemo, useRef, useState } from "react";
import { ChevronDown, Layers, Plus, Search, X } from "lucide-react";
import {
  fetchGostHandbook,
  type GostHandbookCategory,
  type GostHandbookItem,
} from "../api";
import { useI18n } from "../i18n";

function ParameterGrid({ item }: { item: GostHandbookItem }) {
  const parts = item.summary.split(", ");
  const cells = parts.map((param) => /^([^=]+)=([+-]?[\d.,]+)\s*(.*)$/.exec(param));
  const structured = cells.length > 1 && cells.every((cell) => cell !== null);
  return (
    <div className="om-gost-item-summary" data-category={item.category} data-structured={structured}>
      {structured ? cells.map((cell, i) => (
        <span key={i} className="om-gost-param">
          <span>{cell[1]}</span>
          <b>{cell[2]}</b>
          <span>{cell[3]}</span>
        </span>
      )) : <span>{item.summary}</span>}
    </div>
  );
}

type CategoryId = "rolled" | "fits" | "threads" | "materials";

const FALLBACK_CATEGORIES: GostHandbookCategory[] = [
  { id: "rolled", label: "Прокат", standard: "ГОСТ 8239 / 8240 / 8509 / 10704 / 30245", count: 7 },
  { id: "fits", label: "Посадки", standard: "ГОСТ 25346 / 25347 (ЕСДП)", count: 3 },
  { id: "threads", label: "Резьбы", standard: "ГОСТ 24705 / 8724 (M3..M64)", count: 3 },
  { id: "materials", label: "Материалы", standard: "Стали / Алюминий / Бетон / Арматура", count: 4 },
];

const FALLBACK_ITEMS: GostHandbookItem[] = [
  {
    id: "rolled:ibeam:20",
    category: "rolled",
    subkind: "ibeam",
    title: "Двутавр №20",
    standard: "ГОСТ 8239-89",
    summary: "h=200 мм, b=100 мм, Wx=184 см³, Ix=1840 см⁴, m=21 кг/м",
    snippet: 'W_b := gost_ibeam("20", "Wx")',
    multi_snippets: ['h_b := gost_ibeam("20", "h")', 'A_b := gost_ibeam("20", "A")', 'I_x := gost_ibeam("20", "Ix")', 'W_x := gost_ibeam("20", "Wx")'],
  },
  {
    id: "rolled:pick_ibeam",
    category: "rolled",
    subkind: "ibeam",
    title: "Подбор двутавра по Wx",
    standard: "ГОСТ 8239-89",
    summary: "Минимальный номер профиля по требуемому Wx [см³]",
    snippet: "N_prof := gost_pick_ibeam(210 cm^3)",
    multi_snippets: ["W_req := 210*cm^3", "N_prof := gost_pick_ibeam(W_req)"],
  },
  {
    id: "rolled:channel:16",
    category: "rolled",
    subkind: "channel",
    title: "Швеллер №16П",
    standard: "ГОСТ 8240-97",
    summary: "h=160 мм, b=64 мм, Wx=93.4 см³, Ix=747 см⁴, m=14.2 кг/м",
    snippet: 'W_ch := gost_channel("16", "Wx")',
    multi_snippets: ['h_ch := gost_channel("16", "h")', 'I_ch := gost_channel("16", "Ix")', 'W_ch := gost_channel("16", "Wx")'],
  },
  {
    id: "rolled:angle:63x5",
    category: "rolled",
    subkind: "angle",
    title: "Уголок 63×5",
    standard: "ГОСТ 8509-93",
    summary: "b=63 мм, t=5 мм, A=6.13 см², Ix=23.1 см⁴, m=4.81 кг/м",
    snippet: 'A_ang := gost_angle("63x5", "A")',
    multi_snippets: ['b_ang := gost_angle("63x5", "b")', 'A_ang := gost_angle("63x5", "A")', 'I_ang := gost_angle("63x5", "Ix")'],
  },
  {
    id: "rolled:pipe:108x4",
    category: "rolled",
    subkind: "pipe",
    title: "Труба Ø108×4",
    standard: "ГОСТ 10704-91",
    summary: "D=108 мм, t=4 мм, A=13.07 см², Wx=32.8 см³, m=10.26 кг/м",
    snippet: 'W_pipe := gost_pipe("108x4", "Wx")',
    multi_snippets: ['D_p := gost_pipe("108x4", "D")', 'A_p := gost_pipe("108x4", "A")', 'W_p := gost_pipe("108x4", "Wx")'],
  },
  {
    id: "fits:H7/g6",
    category: "fits",
    subkind: "clearance",
    title: "Посадка H7/g6 — Скользящая",
    standard: "ГОСТ 25346 / 25347 (ЕСДП)",
    summary: "Ø50 мм (с зазором): ES=+25/EI=0, es=-9/ei=-25 мкм; S_max=50, S_min=9 мкм",
    snippet: 'S_max := iso286_fit(50*mm, "H7", "g6", "S_max")',
    multi_snippets: ['d_nom := 50*mm', 'ES_h := iso286_fit(d_nom, "H7", "g6", "ES")', 'ei_s := iso286_fit(d_nom, "H7", "g6", "ei")', 'S_max := iso286_fit(d_nom, "H7", "g6", "S_max")'],
  },
  {
    id: "fits:H7/k6",
    category: "fits",
    subkind: "transition",
    title: "Посадка H7/k6 — Переходная плотная",
    standard: "ГОСТ 25346 / 25347 (ЕСДП)",
    summary: "Ø50 мм (переходная): ES=+25/EI=0, es=+18/ei=+2 мкм; S_max=23, N_max=18 мкм",
    snippet: 'S_max := iso286_fit(50*mm, "H7", "k6", "S_max")',
    multi_snippets: ['d_nom := 50*mm', 'ES_h := iso286_fit(d_nom, "H7", "k6", "ES")', 'es_s := iso286_fit(d_nom, "H7", "k6", "es")', 'N_max := iso286_fit(d_nom, "H7", "k6", "N_max")'],
  },
  {
    id: "fits:H7/js6",
    category: "fits",
    subkind: "transition",
    title: "Посадка H7/js6 — Переходная симметричная",
    standard: "ГОСТ 25346 / 25347 (ЕСДП)",
    summary: "Ø50 мм (переходная): ES=+25/EI=0, es=+8/ei=-8 мкм; S_max=33, N_max=8 мкм",
    snippet: 'S_max := iso286_fit(50*mm, "H7", "js6", "S_max")',
    multi_snippets: ['d_nom := 50*mm', 'S_max := iso286_fit(d_nom, "H7", "js6", "S_max")', 'N_max := iso286_fit(d_nom, "H7", "js6", "N_max")'],
  },
  {
    id: "threads:coarse:M16",
    category: "threads",
    subkind: "coarse",
    title: "Резьба M16 (крупный шаг)",
    standard: "ГОСТ 24705 / 8724",
    summary: "P=2 мм, d1=13.835 мм, d2=14.701 мм, As=157 мм²",
    snippet: 'A_s := gost_thread("M16", "As")',
    multi_snippets: ['P_th := gost_thread("M16", "P")', 'd_1 := gost_thread("M16", "d1")', 'd_2 := gost_thread("M16", "d2")', 'A_s := gost_thread("M16", "As")'],
  },
  {
    id: "materials:steel:С245",
    category: "materials",
    subkind: "steel",
    title: "Сталь С245",
    standard: "ГОСТ 27772 / 380",
    summary: "Ry=240 МПа, Ru=370 МПа, E=206 ГПа, ρ=7850 кг/м³",
    snippet: 'R_y := gost_steel("С245", "Ry")',
    multi_snippets: ['R_y := gost_steel("С245", "Ry")', 'R_u := gost_steel("С245", "Ru")', 'E_st := gost_steel("С245", "E")'],
  },
  {
    id: "materials:concrete:B25",
    category: "materials",
    subkind: "concrete",
    title: "Бетон B25",
    standard: "СП 63.13330.2018",
    summary: "Rb=14.5 МПа, Rbt=1.05 МПа, Eb=30000 МПа, ρ=2400 кг/м³",
    snippet: 'R_b := sp_concrete("B25", "Rb")',
    multi_snippets: ['R_b := sp_concrete("B25", "Rb")', 'R_bt := sp_concrete("B25", "Rbt")', 'E_b := sp_concrete("B25", "Eb")'],
  },
  {
    id: "materials:aluminum:Д16Т",
    category: "materials",
    subkind: "aluminum",
    title: "Алюминий Д16Т",
    standard: "ГОСТ 4784 / СП 128",
    summary: "Ry=290 МПа, Ru=430 МПа, E=72 ГПа, ρ=2780 кг/м³",
    snippet: 'R_y := gost_aluminum("Д16Т", "Ry")',
    multi_snippets: ['R_y := gost_aluminum("Д16Т", "Ry")', 'R_u := gost_aluminum("Д16Т", "Ru")', 'E_al := gost_aluminum("Д16Т", "E")'],
  },
];

export function GostHandbookDropdown({
  onPick,
  onPickMany,
}: {
  onPick: (expression: string) => void;
  onPickMany?: (expressions: string[]) => void;
}) {
  const { t } = useI18n();
  const [open, setOpen] = useState(false);
  const [category, setCategory] = useState<CategoryId>("rolled");
  const [query, setQuery] = useState("");
  const [nominalText, setNominalText] = useState("50");
  const [categories, setCategories] = useState<GostHandbookCategory[]>(FALLBACK_CATEGORIES);
  const [items, setItems] = useState<GostHandbookItem[]>(FALLBACK_ITEMS);
  const [loading, setLoading] = useState(false);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const searchRef = useRef<HTMLInputElement>(null);

  const nominalMm = useMemo(() => {
    const parsed = Number(nominalText.replace(",", "."));
    if (!Number.isFinite(parsed) || parsed <= 0) return 50;
    return Math.min(500, Math.max(1, parsed));
  }, [nominalText]);

  useEffect(() => {
    if (!open) return;
    let cancelled = false;
    setLoading(true);
    const timer = window.setTimeout(() => {
      fetchGostHandbook({
        category: query.trim() ? "" : category,
        q: query.trim(),
        nominal_mm: nominalMm,
        limit: 80,
      })
        .then((res) => {
          if (cancelled) return;
          if (res.categories?.length) setCategories(res.categories);
          setItems(res.items || []);
        })
        .catch(() => {
          if (cancelled) return;
          const qNorm = query.trim().toLowerCase().replace("×", "x");
          const fallback = FALLBACK_ITEMS.filter((it) => {
            if (!qNorm && it.category !== category) return false;
            if (!qNorm) return true;
            return `${it.title} ${it.standard} ${it.summary}`.toLowerCase().replace("×", "x").includes(qNorm);
          });
          setItems(fallback);
        })
        .finally(() => {
          if (!cancelled) setLoading(false);
        });
    }, query.trim() ? 60 : 0);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [open, category, query, nominalMm]);

  useEffect(() => {
    if (open) {
      window.requestAnimationFrame(() => searchRef.current?.focus());
    }
  }, [open]);

  const visibleItems = useMemo(() => {
    if (query.trim()) return items;
    const byCat = items.filter((it) => it.category === category);
    return byCat;
  }, [items, category, query]);

  return (
    <div
      className="om-fn-dropdown om-gost-anchor"
      onBlur={(event) => {
        if (!event.currentTarget.contains(event.relatedTarget)) setOpen(false);
      }}
      onKeyDown={(event) => {
        if (open && event.key === "Escape") {
          event.stopPropagation();
          setOpen(false);
          triggerRef.current?.focus();
        }
      }}
    >
      <button
        type="button"
        ref={triggerRef}
        className="om-rbtn-sm om-catalog-trigger"
        aria-expanded={open}
        aria-haspopup="dialog"
        onClick={() => setOpen((v) => !v)}
      >
        <Layers size={15} />
        {t("math.gostSelect")}
        <ChevronDown size={12} />
      </button>

      {open && (
        <div
          className="om-gost-catalog"
          role="dialog"
          aria-label="Инженерный справочник ГОСТ"
        >
          <div className="om-gost-heading">
            <Layers size={18} /> Справочник ГОСТ
            <button type="button" className="om-qat-btn" aria-label="Закрыть справочник"
              onClick={() => { setOpen(false); triggerRef.current?.focus(); }}>
              <X size={16} />
            </button>
          </div>
          <div className="om-gost-search-row">
            <Search size={14} className="om-gost-search-icon" />
            <input
              ref={searchRef}
              type="text"
              className="om-gost-search-input"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Найти во всех разделах, например H7/g6 или M16"
              aria-label="Поиск по справочнику ГОСТ"
            />
            {query && (
              <button
                type="button"
                className="om-gost-clear-btn"
                onMouseDown={(e) => e.preventDefault()}
                onClick={() => { setQuery(""); searchRef.current?.focus(); }}
                title="Очистить поиск"
              >
                <X size={14} />
              </button>
            )}
          </div>

          <div className="om-gost-tabs" role="tablist" aria-label="Разделы справочника ГОСТ">
            {categories.map((cat) => (
              <button
                key={cat.id}
                type="button"
                role="tab"
                aria-selected={!query.trim() && category === cat.id}
                className={`om-gost-tab${!query.trim() && category === cat.id ? " active" : ""}`}
                onMouseDown={(e) => e.preventDefault()}
                onClick={() => {
                  setQuery("");
                  setCategory(cat.id);
                }}
              >
                {cat.label}
              </button>
            ))}
          </div>

          {(!query.trim() && category === "fits") && (
            <div className="om-gost-fit-bar">
              <label htmlFor="om-gost-fit-nominal">Номинальный диаметр Ø, мм:</label>
              <input
                id="om-gost-fit-nominal"
                type="number"
                min={1}
                max={500}
                step={1}
                value={nominalText}
                onChange={(e) => setNominalText(e.target.value)}
                className="om-gost-fit-input"
              />
              <span className="om-gost-fit-hint">ЕСДП (1..500 мм)</span>
            </div>
          )}

          <div className="om-gost-columns">
            <span>Наименование и параметры</span>
            <span>Формулы СИ</span>
          </div>
          <div className="om-gost-list" key={category + query + nominalMm} aria-busy={loading}>
            {visibleItems.length === 0 ? (
              <div className="om-gost-empty">
                {loading ? "Загрузка справочника..." : "Ничего не найдено по запросу"}
              </div>
            ) : (
              visibleItems.map((item) => (
                <div key={item.id} className="om-gost-row">
                  <button
                    type="button"
                    className="om-gost-item-btn"
                    disabled={loading}
                    onMouseDown={(e) => e.preventDefault()}
                    onClick={() => {
                      setOpen(false);
                      onPick(item.snippet);
                    }}
                    title={`Вставить: ${item.snippet}`}
                  >
                    <div className="om-gost-item-head">
                      <span className="om-gost-item-title">{item.title}</span>
                      <span className="om-gost-item-std">{item.standard}</span>
                    </div>
                    <ParameterGrid item={item} />
                    <span className="om-gost-item-expr om-sr-only">{item.snippet}</span>
                    <span className="om-gost-insert"><Plus size={14} />Вставить</span>
                  </button>
                  {onPickMany && item.multi_snippets.length > 1 && (
                    <button
                      type="button"
                      className="om-gost-batch-btn"
                      disabled={loading}
                      onMouseDown={(e) => e.preventDefault()}
                      onClick={() => {
                        setOpen(false);
                        onPickMany(item.multi_snippets);
                      }}
                      title={`Вставить набор (${item.multi_snippets.length} формул с единицами СИ)`}
                    >
                      Набор ({item.multi_snippets.length})
                    </button>
                  )}
                </div>
              ))
            )}
          </div>
        </div>
      )}
    </div>
  );
}
