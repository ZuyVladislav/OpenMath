import React, { useCallback, useEffect, useRef, useState } from "react";
import type { MathfieldElement } from "mathlive";
import {
  downloadExport,
  evaluateWorksheet,
  importMcdxFile,
  listExamples,
  loadExample,
} from "./api";
import { BatchModal } from "./components/BatchModal";
import { MathCanvas } from "./components/MathCanvas";
import { UnitsPalette } from "./components/UnitsPalette";
import type { ExampleMeta, Region, RegionKind, Worksheet } from "./types";

function makeBlankRegion(kind: RegionKind, y: number, page: number): Region {
  const id = `r_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 6)}`;
  const base: Region = {
    id,
    kind,
    page,
    x: 20,
    y,
    width: kind === "plot" || kind === "table" ? 165 : 140,
    expression: "",
    latex: "",
    operator: "define_eval",
    result_unit: "",
    alias: null,
    alias_role: null,
    show_substitution: true,
    text: "",
    text_style: "body",
    table_name: "Таблица данных",
    headers: ["Параметр", "Значение", "Ед. изм."],
    rows: [["a", "10", "мм"]],
    column_units: [],
    plot_title: "График f(x)",
    plot_exprs: ["sin(x)"],
    plot_var: "x",
    x_min: "0",
    x_max: "6.28",
    x_unit: "",
    y_unit: "",
    x_label: "x",
    y_label: "y",
    samples: 100,
    solve_mode: "find",
    guesses: { x: "1" },
    constraints: ["x^2 = 9"],
    objective: "",
    targets: ["x"],
    target_units: {},
    program_lang: "mathcad",
    program_target: "res",
    program_code: "if 10 > 5\n    return 42\nelse\n    return 0",
    program_result_unit: "",
  };
  if (kind === "math") {
    base.expression = "x := 10 mm";
  } else if (kind === "text") {
    base.text = "Пояснительный текст расчета";
  }
  return base;
}

const FALLBACK_WORKSHEET: Worksheet = {
  schema_version: "1.0",
  title: "Новый инженерный расчет",
  author: "",
  description: "",
  page_settings: {
    paper_size: "A4",
    orientation: "portrait",
    width_mm: 210,
    height_mm: 297,
    margin_top_mm: 15,
    margin_bottom_mm: 15,
    margin_left_mm: 20,
    margin_right_mm: 10,
    show_grid: true,
    grid_step_mm: 5,
    gost_frame: false,
    gost_stamp: {
      document_code: "ОМ-001",
      title: "Инженерный расчет",
      organization: "",
      author: "",
      checker: "",
      sheet_number: 1,
      sheets_total: 1,
    },
    precision: 4,
  },
  regions: [
    makeBlankRegion("math", 25, 1),
  ],
  metadata: {},
};

export const App: React.FC = () => {
  const [worksheet, setWorksheet] = useState<Worksheet>(FALLBACK_WORKSHEET);
  const [examples, setExamples] = useState<ExampleMeta[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [status, setStatus] = useState<string>("Готов");
  const [showBatch, setShowBatch] = useState(false);

  const activeMathFieldRef = useRef<MathfieldElement | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const evalTimerRef = useRef<number | null>(null);

  const triggerEvaluate = useCallback((ws: Worksheet) => {
    if (evalTimerRef.current) {
      window.clearTimeout(evalTimerRef.current);
    }
    setStatus("Пересчёт...");
    evalTimerRef.current = window.setTimeout(async () => {
      try {
        const evaluated = await evaluateWorksheet(ws);
        setWorksheet(evaluated);
        setStatus("Пересчитано");
      } catch (err) {
        setStatus(`Ошибка API: ${err instanceof Error ? err.message : String(err)}`);
      }
    }, 220);
  }, []);

  // Load example list and default engineering calculation on startup
  useEffect(() => {
    (async () => {
      try {
        const list = await listExamples();
        setExamples(list);
        if (list.length > 0) {
          const first = await loadExample(list[0].id);
          setWorksheet(first);
          setStatus("Загружен пример");
        }
      } catch {
        setStatus("Ожидание бэкенда API...");
      }
    })();
  }, []);

  const handleUpdateRegion = useCallback(
    (updated: Region) => {
      setWorksheet((prev) => {
        const next: Worksheet = {
          ...prev,
          regions: prev.regions.map((r) => (r.id === updated.id ? updated : r)),
        };
        triggerEvaluate(next);
        return next;
      });
    },
    [triggerEvaluate]
  );

  const handleDeleteRegion = useCallback(
    (id: string) => {
      setWorksheet((prev) => {
        const next: Worksheet = {
          ...prev,
          regions: prev.regions.filter((r) => r.id !== id),
        };
        triggerEvaluate(next);
        return next;
      });
      setSelectedId((cur) => (cur === id ? null : cur));
    },
    [triggerEvaluate]
  );

  const addRegion = (kind: RegionKind) => {
    const maxPage = Math.max(1, ...worksheet.regions.map((r) => r.page || 1));
    const onLast = worksheet.regions.filter((r) => (r.page || 1) === maxPage);
    const maxY = onLast.reduce((acc, r) => Math.max(acc, r.y), 10);
    const targetPage = maxY > 240 ? maxPage + 1 : maxPage;
    const nextY = maxY > 240 ? 20 : Math.min(250, maxY + 20);
    const reg = makeBlankRegion(kind, nextY, targetPage);
    const next: Worksheet = { ...worksheet, regions: [...worksheet.regions, reg] };
    setWorksheet(next);
    setSelectedId(reg.id);
    triggerEvaluate(next);
  };

  const handleInsertLatex = (snippet: string) => {
    const mf = activeMathFieldRef.current;
    if (mf) {
      mf.focus();
      mf.executeCommand(["insert", snippet]);
    }
  };

  const handleFileOpen = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setStatus(`Импорт ${file.name}...`);
    try {
      if (file.name.toLowerCase().endsWith(".mcdx")) {
        const ws = await importMcdxFile(file);
        setWorksheet(ws);
        setStatus(`Импортирован ${file.name} (${ws.regions.length} блоков)`);
      } else {
        const txt = await file.text();
        const parsed = JSON.parse(txt) as Worksheet;
        const evaluated = await evaluateWorksheet(parsed);
        setWorksheet(evaluated);
        setStatus(`Открыт ${file.name}`);
      }
    } catch (err) {
      setStatus(`Ошибка импорта: ${err instanceof Error ? err.message : String(err)}`);
    } finally {
      e.target.value = "";
    }
  };

  const handleExportOmath = () => {
    const blob = new Blob([JSON.stringify(worksheet, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `${(worksheet.title || "OpenMath").slice(0, 26)}.omath.json`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const handleExportFormat = async (fmt: "mcdx" | "pdf" | "docx") => {
    setStatus(`Экспорт .${fmt}...`);
    try {
      await downloadExport(worksheet, fmt);
      setStatus(`Экспортирован .${fmt}`);
    } catch (err) {
      setStatus(`Ошибка экспорта: ${err instanceof Error ? err.message : String(err)}`);
    }
  };

  const togglePageSetting = (key: "show_grid" | "gost_frame") => {
    setWorksheet((prev) => ({
      ...prev,
      page_settings: {
        ...prev.page_settings,
        [key]: !prev.page_settings[key],
      },
    }));
  };

  return (
    <div className="om-app">
      <header className="om-ribbon">
        <div className="om-ribbon-top">
          <div className="om-brand">
            <span className="om-logo">∑</span>
            <strong>OpenMath</strong>
            <input
              className="om-title-input"
              value={worksheet.title}
              onChange={(e) => setWorksheet({ ...worksheet, title: e.target.value })}
              aria-label="Название расчета"
            />
          </div>

          <div className="om-top-actions">
            <select
              className="om-select"
              defaultValue=""
              onChange={async (e) => {
                if (!e.target.value) return;
                setStatus("Загрузка примера...");
                const ws = await loadExample(e.target.value);
                setWorksheet(ws);
                setSelectedId(null);
                setStatus("Готов");
              }}
            >
              <option value="" disabled>
                Инженерные примеры...
              </option>
              {examples.map((ex) => (
                <option key={ex.id} value={ex.id}>
                  {ex.title}
                </option>
              ))}
            </select>

            <input
              ref={fileInputRef}
              type="file"
              accept=".mcdx,.json,.omath.json"
              style={{ display: "none" }}
              onChange={handleFileOpen}
            />
            <button
              type="button"
              className="om-btn"
              onClick={() => fileInputRef.current?.click()}
            >
              Импорт .mcdx / .json
            </button>
            <button type="button" className="om-btn" onClick={handleExportOmath}>
              .omath.json
            </button>
            <button type="button" className="om-btn" onClick={() => handleExportFormat("mcdx")}>
              Экспорт .mcdx
            </button>
            <button type="button" className="om-btn" onClick={() => handleExportFormat("pdf")}>
              PDF
            </button>
            <button type="button" className="om-btn" onClick={() => handleExportFormat("docx")}>
              DOCX (OMML)
            </button>
            <button
              type="button"
              className="om-btn om-btn-primary"
              onClick={() => setShowBatch(true)}
            >
              Пакет вариантов
            </button>
          </div>
        </div>

        <div className="om-ribbon-bar">
          <div className="om-tool-group">
            <button type="button" className="om-tool" onClick={() => addRegion("math")}>
              + Формула
            </button>
            <button type="button" className="om-tool" onClick={() => addRegion("text")}>
              + Текст
            </button>
            <button type="button" className="om-tool" onClick={() => addRegion("table")}>
              + Таблица
            </button>
            <button type="button" className="om-tool" onClick={() => addRegion("plot")}>
              + 2D График
            </button>
            <button type="button" className="om-tool" onClick={() => addRegion("solve")}>
              + Solve Block
            </button>
            <button type="button" className="om-tool" onClick={() => addRegion("program")}>
              + Программа
            </button>
          </div>

          <div className="om-tool-group">
            <button
              type="button"
              className={`om-tool ${worksheet.page_settings.show_grid ? "om-tool-active" : ""}`}
              onClick={() => togglePageSetting("show_grid")}
            >
              Сетка A4
            </button>
            <button
              type="button"
              className={`om-tool ${worksheet.page_settings.gost_frame ? "om-tool-active" : ""}`}
              onClick={() => togglePageSetting("gost_frame")}
            >
              ГОСТ-рамка
            </button>
            <button
              type="button"
              className="om-tool"
              onClick={() => triggerEvaluate(worksheet)}
            >
              ↻ Пересчитать
            </button>
            <span className="om-status">{status}</span>
          </div>
        </div>
      </header>

      <div className="om-workspace">
        <UnitsPalette onInsertLatex={handleInsertLatex} />
        <MathCanvas
          worksheet={worksheet}
          selectedId={selectedId}
          onSelect={setSelectedId}
          onUpdateRegion={handleUpdateRegion}
          onDeleteRegion={handleDeleteRegion}
          onFocusMathField={(mf) => {
            activeMathFieldRef.current = mf;
          }}
        />
      </div>

      {showBatch && (
        <BatchModal worksheet={worksheet} onClose={() => setShowBatch(false)} />
      )}
    </div>
  );
};
