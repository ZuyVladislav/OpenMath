import React, { useEffect, useMemo, useRef, useState } from "react";
import { useI18n } from "../i18n";

export interface FunctionEntry {
  name: string;
  category: "ГОСТ / Сортамент" | "Нормы СП" | "ОДУ и решатели" | "Аппроксимация и ЦОС" | "Excel / CSV";
  signature: string;
  snippet: string;
  description: string;
  regionKind?: "math" | "solve";
}

const ENGINEERING_FUNCTIONS: FunctionEntry[] = [
  // ГОСТ / Сортамент
  {
    name: "gost_ibeam",
    category: "ГОСТ / Сортамент",
    signature: 'gost_ibeam("20", "Wx")',
    snippet: 'W_b := gost_ibeam("20", "Wx")',
    description: "Двутавр по ГОСТ 8239-89 (Wx, Ix, A, h, m)",
  },
  {
    name: "gost_pick_ibeam",
    category: "ГОСТ / Сортамент",
    signature: "gost_pick_ibeam(W_req)",
    snippet: "N_prof := gost_pick_ibeam(210 cm^3)",
    description: "Автоподбор номера двутавра по требуемому Wx",
  },
  {
    name: "gost_channel",
    category: "ГОСТ / Сортамент",
    signature: 'gost_channel("16", "Wx")',
    snippet: 'W_ch := gost_channel("16", "Wx")',
    description: "Швеллер по ГОСТ 8240-97 (Wx, Ix, A, m)",
  },
  {
    name: "gost_angle",
    category: "ГОСТ / Сортамент",
    signature: 'gost_angle("63x5", "A")',
    snippet: 'A_ang := gost_angle("63x5", "A")',
    description: "Равнополочный уголок по ГОСТ 8509-93",
  },
  {
    name: "gost_pipe",
    category: "ГОСТ / Сортамент",
    signature: 'gost_pipe("159x5", "Wx")',
    snippet: 'W_pipe := gost_pipe("159x5", "Wx")',
    description: "Труба стальная электросварная (Wx, Ix, A)",
  },
  {
    name: "gost_box",
    category: "ГОСТ / Сортамент",
    signature: 'gost_box("100x5", "Wx")',
    snippet: 'W_box := gost_box("100x5", "Wx")',
    description: "Профильная квадратная труба ГОСТ 30245",
  },
  {
    name: "gost_steel",
    category: "ГОСТ / Сортамент",
    signature: 'gost_steel("С245", "Ry")',
    snippet: 'R_y := gost_steel("С245", "Ry")',
    description: "Сталь строительная ГОСТ 27772 (Ry, Ru, E)",
  },
  {
    name: "gost_bolt",
    category: "ГОСТ / Сортамент",
    signature: 'gost_bolt("M20", "Abn")',
    snippet: 'A_bn := gost_bolt("M20", "Abn")',
    description: "Площадь сечения болта нетто/брутто",
  },
  {
    name: "gost_bolt_class",
    category: "ГОСТ / Сортамент",
    signature: 'gost_bolt_class("8.8", "Rbt")',
    snippet: 'R_bt := gost_bolt_class("8.8", "Rbt")',
    description: "Расчетные сопротивления болтов по классу прочности",
  },
  // Нормы СП
  {
    name: "sp_concrete",
    category: "Нормы СП",
    signature: 'sp_concrete("B25", "Rb")',
    snippet: 'R_b := sp_concrete("B25", "Rb")',
    description: "Бетон по СП 63.13330 (Rb, Rbt, Eb)",
  },
  {
    name: "sp_rebar",
    category: "Нормы СП",
    signature: 'sp_rebar("A500", "Rs")',
    snippet: 'R_s := sp_rebar("A500", "Rs")',
    description: "Арматура по СП 63.13330 (Rs, Rsc, Es)",
  },
  {
    name: "sp_snow",
    category: "Нормы СП",
    signature: 'sp_snow("III")',
    snippet: 'S_g := sp_snow("III")',
    description: "Снеговая нагрузка по СП 20.13330 (районы I–VIII)",
  },
  {
    name: "sp_wind",
    category: "Нормы СП",
    signature: 'sp_wind("II")',
    snippet: 'w_0 := sp_wind("II")',
    description: "Нормативное ветровое давление по СП 20.13330",
  },
  {
    name: "sp_phi",
    category: "Нормы СП",
    signature: 'sp_phi(2.5, "b")',
    snippet: 'phi_b := sp_phi(2.5, "b")',
    description: "Коэффициент устойчивости сжатых стержней СП 16.13330",
  },
  // ОДУ и решатели
  {
    name: "Odesolve",
    category: "ОДУ и решатели",
    signature: "Odesolve(ode_rhs, t_end, y0)",
    snippet: "y_ode := Odesolve(t, 5, 1)",
    description: "Численное решение ОДУ (RK45 / BDF)",
  },
  {
    name: "Find",
    category: "ОДУ и решатели",
    signature: "Solve Block (Given / Find)",
    snippet: "",
    description: "Вставить блок решения системы уравнений Find",
    regionKind: "solve",
  },
  {
    name: "root",
    category: "ОДУ и решатели",
    signature: "root(f(x), x, a, b)",
    snippet: "x_r := root(x^3 - 2*x - 5, x, 1, 3)",
    description: "Поиск корня нелинейного уравнения",
  },
  {
    name: "lsolve",
    category: "ОДУ и решатели",
    signature: "lsolve(M, b)",
    snippet: "x_sol := lsolve(matrix([[2, 1], [1, 3]]), vector(5, 10))",
    description: "Решение СЛАУ M·x = b",
  },
  // Аппроксимация и ЦОС
  {
    name: "linfit",
    category: "Аппроксимация и ЦОС",
    signature: "linfit(vx, vy, F)",
    snippet: "c_lin := linfit(vector(0, 1, 2, 3), vector(1, 2.9, 5.1, 7.0))",
    description: "Линейная МНК-регрессия по базисным функциям",
  },
  {
    name: "polyfit",
    category: "Аппроксимация и ЦОС",
    signature: "polyfit(vx, vy, deg)",
    snippet: "c_poly := polyfit(vector(0, 1, 2, 3), vector(1, 2, 5, 10), 2)",
    description: "Полиномиальная аппроксимация степени deg",
  },
  {
    name: "fft",
    category: "Аппроксимация и ЦОС",
    signature: "fft(v)",
    snippet: "S_f := fft(vector(0, 1, 0, -1, 0, 1, 0, -1))",
    description: "Быстрое преобразование Фурье (БПФ / FFT)",
  },
  {
    name: "ifft",
    category: "Аппроксимация и ЦОС",
    signature: "ifft(V)",
    snippet: "s_t := ifft(S_f)",
    description: "Обратное быстрое преобразование Фурье",
  },
  // Excel / CSV
  {
    name: "READEXCEL",
    category: "Excel / CSV",
    signature: 'READEXCEL("data.xlsx", "Sheet1", "A1:C5")',
    snippet: 'D_xl := READEXCEL("data.xlsx", "Sheet1", "A1:C5")',
    description: "Чтение диапазона из файла Excel (.xlsx)",
  },
  {
    name: "READCSV",
    category: "Excel / CSV",
    signature: 'READCSV("data.csv")',
    snippet: 'D_csv := READCSV("data.csv")',
    description: "Чтение числовой матрицы из CSV-файла",
  },
];

interface FunctionCatalogDropdownProps {
  onPick: (entry: FunctionEntry) => void;
}

export const FunctionCatalogDropdown: React.FC<FunctionCatalogDropdownProps> = ({ onPick }) => {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [activeCat, setActiveCat] = useState<string>("Все");
  const rootRef = useRef<HTMLDivElement | null>(null);
  const inputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    if (!open) return;
    const onDocDown = (e: MouseEvent) => {
      if (rootRef.current && !rootRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    };
    window.addEventListener("mousedown", onDocDown);
    return () => window.removeEventListener("mousedown", onDocDown);
  }, [open]);

  useEffect(() => {
    if (open) {
      window.setTimeout(() => inputRef.current?.focus(), 30);
    }
  }, [open]);

  const categories = ["Все", "ГОСТ / Сортамент", "Нормы СП", "ОДУ и решатели", "Аппроксимация и ЦОС", "Excel / CSV"];

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    return ENGINEERING_FUNCTIONS.filter((fn) => {
      if (activeCat !== "Все" && fn.category !== activeCat) return false;
      if (!q) return true;
      return (
        fn.name.toLowerCase().includes(q) ||
        fn.signature.toLowerCase().includes(q) ||
        fn.description.toLowerCase().includes(q) ||
        fn.category.toLowerCase().includes(q)
      );
    });
  }, [query, activeCat]);

  const { t } = useI18n();
  return (
    <div className="om-fn-dropdown" ref={rootRef}>
      <button
        type="button"
        className={`om-tool ${open ? "om-tool-active" : ""}`}
        aria-expanded={open}
        aria-label="Справочник инженерных и ГОСТ/СП функций"
        onClick={() => setOpen((v) => !v)}
      >
        {t("math.fnCatalog")}
      </button>
      {open && (
        <div className="om-fn-popover" role="dialog" aria-label="Каталог функций">
          <div className="om-fn-search-row">
            <input
              ref={inputRef}
              type="text"
              className="om-fn-search-input"
              placeholder="Фильтр: gost_, sp_, Odesolve, linfit, fft..."
              value={query}
              onChange={(e) => setQuery(e.target.value)}
            />
          </div>
          <div className="om-fn-cats">
            {categories.map((cat) => (
              <button
                key={cat}
                type="button"
                className={`om-fn-cat-btn ${activeCat === cat ? "om-fn-cat-active" : ""}`}
                onClick={() => setActiveCat(cat)}
              >
                {cat}
              </button>
            ))}
          </div>
          <div className="om-fn-list">
            {filtered.length === 0 ? (
              <div className="om-fn-empty">Функции не найдены</div>
            ) : (
              filtered.map((fn) => (
                <button
                  key={fn.name}
                  type="button"
                  className="om-fn-item"
                  onClick={() => {
                    onPick(fn);
                    setOpen(false);
                  }}
                >
                  <div className="om-fn-item-top">
                    <code className="om-fn-sig">{fn.signature}</code>
                    <span className="om-fn-badge">{fn.category}</span>
                  </div>
                  <div className="om-fn-desc">{fn.description}</div>
                </button>
              ))
            )}
          </div>
        </div>
      )}
    </div>
  );
};
