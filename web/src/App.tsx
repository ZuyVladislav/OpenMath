import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { MathfieldElement } from "mathlive";
import {
  Activity,
  MoveHorizontal,
  MoveVertical,
  Scaling,
  ArrowLeftRight,
  BarChart2,
  BookOpen,
  Box,
  BoxSelect,
  Boxes,
  Calculator,
  Check,
  CheckCircle2,
  CheckSquare,
  ChevronDown,
  ChevronUp,
  Circle,
  CircleDot,
  ClipboardCheck,
  Code2,
  Cog,
  Columns2,
  Command,
  Copy,
  Disc,
  FileDown,
  FilePlus2,
  FileSpreadsheet,
  FileStack,
  FileText,
  FolderOpen,
  Frame,
  GitCompare,
  Grid3X3,
  HelpCircle,
  History,
  Layers,
  LayoutGrid,
  Library,
  LineChart,
  ListTree,
  Lock,
  Minus,
  Moon,
  Network,
  Orbit,
  ChartColumn,
  ChartNoAxesCombined,
  MoveUpRight,
  Triangle,
  Filter,
  Spline,
  Printer,
  Redo2,
  RefreshCw,
  Ruler,
  Save,
  Scan,
  Search,
  ShieldCheck,
  Sigma,
  SlidersHorizontal,
  SquareDashedBottom,
  Stethoscope,
  Sun,
  Table2,
  Target,
  Type,
  Undo2,
  Unlock,
  Waves,
  Wrench,
  X,
} from "lucide-react";
import {
  downloadBomDocx,
  downloadExport,
  downloadGalleryHtml,
  downloadIpynb,
  downloadLatexTemplate,
  downloadSignedPdf,
  evaluateWorksheet,
  fetchInitialFile,
  fetchServerVersion,
  getLiveSessionSseUrl,
  getLiveSessionWsUrl,
  importCsvFile,
  importIpynbFile,
  importMatlabFile,
  importMcdxFile,
  importXmcdFile,
  importSmathFile,
  importXlsxFile,
  lintWorksheetApi,
  listExamples,
  loadExample,
  lockWorksheetArea,
  pushLiveSessionWorksheet,
  triggerWorksheetControl,
  unlockWorksheetArea,
  type ExportFormat,
} from "./api";
import { AuditModal } from "./components/AuditModal";
import { BatchVariantsModal } from "./components/BatchVariantsModal";
import { BeamWizardModal } from "./components/BeamWizardModal";
import { CadSyncModal } from "./components/CadSyncModal";
import { CalculatorFormModal } from "./components/CalculatorFormModal";
import { ChecksDrawer } from "./components/ChecksDrawer";
import { CommandPalette, type CommandActionItem } from "./components/CommandPalette";
import {
  ContextMenu,
  type ContextInsertKind,
  type ContextMenuState,
} from "./components/ContextMenu";
import { DependencyGraphModal } from "./components/DependencyGraphModal";
import { getDependencyChain } from "./dependencies";
import { DiffModal } from "./components/DiffModal";
import { DoctorModal } from "./components/DoctorModal";
import {
  EXAMPLE_GROUP_I18N,
  EXAMPLE_GROUP_ORDER,
  ExamplesGalleryModal,
  classifyExampleGroup,
} from "./components/ExamplesGalleryModal";
import { FitsCalculatorModal } from "./components/FitsCalculatorModal";
import { FunctionCatalogDropdown, ENGINEERING_FUNCTIONS, type FunctionEntry } from "./components/FunctionCatalogDropdown";
import { GostHandbookDropdown } from "./components/GostHandbookDropdown";
import { GearWizardModal } from "./components/GearWizardModal";
import { SpringWizardModal } from "./components/SpringWizardModal";
import { PipeFlowWizardModal } from "./components/PipeFlowWizardModal";
import { BearingWizardModal } from "./components/BearingWizardModal";
import { QuickStartModal, type QuickStartActionId } from "./components/QuickStartModal";
import { HandbookModal } from "./components/HandbookModal";
import { HotkeysModal } from "./components/HotkeysModal";
import { JointWizardModal } from "./components/JointWizardModal";
import { MathCanvas, type CanvasCursor } from "./components/MathCanvas";
import { MathSymbolsPalette, type SymbolInsertItem } from "./components/MathSymbolsPalette";
import { MatrixEditorModal } from "./components/MatrixEditorModal";
import { MohrCircleModal } from "./components/MohrCircleModal";
import { NewSheetModal } from "./components/NewSheetModal";
import { OptimizeModal } from "./components/OptimizeModal";
import { OutlineDrawer } from "./components/OutlineDrawer";
import { PdfSplitPane } from "./components/PdfSplitPane";
import { PortfolioModal } from "./components/PortfolioModal";
import { QuickUnitsPopover, type QuickUnitMode } from "./components/QuickUnitsPopover";
import { ReportSettingsModal } from "./components/ReportSettingsModal";
import { SearchReplaceBar } from "./components/SearchReplaceBar";
import { SectionCalculatorModal } from "./components/SectionCalculatorModal";
import { SensitivityModal, type TornadoItem } from "./components/SensitivityModal";
import { SheetTabsBar } from "./components/SheetTabsBar";
import { SheetTestModal } from "./components/SheetTestModal";
import { SignoffModal } from "./components/SignoffModal";
import { UnitConverterModal } from "./components/UnitConverterModal";
import { UnitsPalette, type SnippetItem } from "./components/UnitsPalette";
import { VariablesDrawer, extractWorksheetVariables } from "./components/VariablesDrawer";
import { I18nContext, useI18n, loadSavedLang, saveLang, translate, type Lang } from "./i18n";
import {
  estimateRegionHeightMm,
  getPageSafeBottomMm,
  hasGostStampOverflow,
  paginateRegionsGost,
} from "./gostLayout";
import type { ExampleMeta, LintReport, Region, RegionKind, Worksheet } from "./types";

type RibbonTab = "file" | "document" | "math" | "matrices" | "plots" | "format" | "export";

const russianPlurals = new Intl.PluralRules("ru");

function enforceGostLayout(ws: Worksheet): Worksheet {
  if (!ws.page_settings.gost_frame) return ws;
  if (!hasGostStampOverflow(ws.regions, ws.page_settings)) return ws;
  return {
    ...ws,
    regions: paginateRegionsGost(ws.regions, ws.page_settings),
  };
}

function InsertLabel({ children }: { children: string }) {
  return <span><span className="om-sr-only">+ </span>{children}</span>;
}

interface SheetTabState {
  id: string;
  worksheet: Worksheet;
  past: Worksheet[];
  future: Worksheet[];
  zoom: number;
  minPages: number;
  currentPage: number;
  dirty: boolean;
}

function reflowNoOverlap(regions: Region[], anchorId: string, gridStep: number): Region[] {
  const anchor = regions.find((r) => r.id === anchorId);
  if (!anchor) return regions;

  const samePage = regions
    .filter((r) => r.page === anchor.page)
    .sort((a, b) => a.y - b.y || a.x - b.x);
  const shifted = new Map<string, Region>();
  for (const r of samePage) shifted.set(r.id, { ...r });

  for (let i = 0; i < samePage.length; i++) {
    const upper = shifted.get(samePage[i].id)!;
    const upperBottom = upper.y + estimateRegionHeightMm(upper);
    for (let j = i + 1; j < samePage.length; j++) {
      const lower = shifted.get(samePage[j].id)!;
      const horizOverlap =
        upper.x < lower.x + lower.width - 2 && upper.x + upper.width - 2 > lower.x;
      if (horizOverlap && lower.y < upperBottom) {
        const nextY = Math.ceil(upperBottom / gridStep) * gridStep;
        shifted.set(lower.id, { ...lower, y: Math.min(265, nextY) });
      }
    }
  }
  return regions.map((r) => shifted.get(r.id) ?? r);
}

function paginateRegions(regions: Region[], ps: Worksheet["page_settings"]): Region[] {
  return paginateRegionsGost(regions, ps);
}

function makeBlankRegion(kind: RegionKind, y: number, page: number, presetExpr?: string): Region {
  const id = `r_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 6)}`;
  const base: Region = {
    id,
    kind,
    page,
    x: 20,
    y,
    width: kind === "plot" || kind === "table" || kind === "area" ? 165 : 145,
    expression: presetExpr || "",
    latex: "",
    operator: "define_eval",
    result_unit: "",
    alias: null,
    alias_role: null,
    show_substitution: true,
    text: "",
    text_style: "body",
    table_name: "Таблица данных",
    headers: ["Параметр", "Значение", "Коэф."],
    rows: [["1", "10", "1.0"]],
    column_units: ["", "mm", ""],
    plot_type: "xy",
    plot_title: "График f(x)",
    plot_exprs: ["sin(x)"],
    plot_secondary_exprs: [],
    plot_markers: [],
    plot_var: "x",
    plot_var_y: "y",
    x_min: "0",
    x_max: "6.28",
    y_min: "-3",
    y_max: "3",
    x_unit: "",
    y_unit: "",
    y2_unit: "",
    z_unit: "",
    x_label: "x",
    y_label: "y",
    y2_label: "",
    z_label: "z",
    samples: 100,
    azimuth: 40,
    elevation: 28,
    area_title: "Вспомогательные выкладки (ГОСТ / расчёт)",
    area_collapsed: false,
    area_height_mm: 65,
    control_type: "slider",
    control_var: "F_ctrl",
    control_label: "Нагрузка F",
    control_value: 25,
    control_unit: "kN",
    control_min: 0,
    control_max: 100,
    control_step: 5,
    control_options: ["С245", "С255", "С345"],
    control_script: "",
    solve_mode: "find",
    solve_target: "",
    solve_func_name: "",
    solve_func_params: [],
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
  if (kind === "math" && !presetExpr) {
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
    origin: 0,
    header_text: "",
    footer_text: "",
    header_date: "",
    show_page_numbers: true,
  },
  regions: [makeBlankRegion("math", 25, 1)],
  metadata: {},
};

export const App: React.FC = () => {
  const [worksheet, setWorksheet] = useState<Worksheet>(FALLBACK_WORKSHEET);
  const [past, setPast] = useState<Worksheet[]>([]);
  const [future, setFuture] = useState<Worksheet[]>([]);
  const [sheetTabs, setSheetTabs] = useState<SheetTabState[]>(() => [
    {
      id: "tab_1",
      worksheet: FALLBACK_WORKSHEET,
      past: [],
      future: [],
      zoom: 1.0,
      minPages: 1,
      currentPage: 1,
      dirty: false,
    },
  ]);
  const [activeSheetTabId, setActiveSheetTabId] = useState<string>("tab_1");
  const tabSeqRef = useRef<number>(2);
  const [examples, setExamples] = useState<ExampleMeta[]>([]);
  const [appVersion, setAppVersion] = useState<string>("0.9.7");
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const selectedId = selectedIds[0] ?? null;
  const [autoFocusId, setAutoFocusId] = useState<string | null>(null);
  const [cursor, setCursor] = useState<CanvasCursor | null>(null);
  const [activeTab, setActiveTab] = useState<RibbonTab>("math");
  const [autoReflow, setAutoReflow] = useState<boolean>(true);
  const [zoom, setZoom] = useState<number>(1.0);
  const [minPages, setMinPages] = useState<number>(1);
  const [status, setStatus] = useState<string>("Готов");
  const [showBatch, setShowBatch] = useState(false);
  const [showCad, setShowCad] = useState(false);
  const [showHotkeys, setShowHotkeys] = useState(false);
  const [showDiff, setShowDiff] = useState(false);
  const [showSignoff, setShowSignoff] = useState(false);
  const [showNewSheet, setShowNewSheet] = useState(false);
  const [showSensitivity, setShowSensitivity] = useState(false);
  const [showCommandPalette, setShowCommandPalette] = useState(false);
  const [showUnitConverter, setShowUnitConverter] = useState(false);
  const [showPortfolio, setShowPortfolio] = useState(false);
  const [showReportSettings, setShowReportSettings] = useState(false);
  const [showOptimize, setShowOptimize] = useState(false);
  const [showDepGraph, setShowDepGraph] = useState(false);
  const [showDoctor, setShowDoctor] = useState(false);
  const [doctorAutoVerify, setDoctorAutoVerify] = useState(false);
  const [showAudit, setShowAudit] = useState(false);
  const [showCalculator, setShowCalculator] = useState(false);
  const [showHandbook, setShowHandbook] = useState(false);
  const [showMatrixEditor, setShowMatrixEditor] = useState(false);
  const [showSymbolsPalette, setShowSymbolsPalette] = useState(false);
  const [showFitsCalc, setShowFitsCalc] = useState(false);
  const [showMohrCircle, setShowMohrCircle] = useState(false);
  const [showSectionCalc, setShowSectionCalc] = useState(false);
  const [showBeamWizard, setShowBeamWizard] = useState(false);
  const [showJointWizard, setShowJointWizard] = useState(false);
  const [showGearWizard, setShowGearWizard] = useState(false);
  const [showSpringWizard, setShowSpringWizard] = useState(false);
  const [showPipeWizard, setShowPipeWizard] = useState(false);
  const [showBearingWizard, setShowBearingWizard] = useState(false);
  const [showQuickStart, setShowQuickStart] = useState(false);
  const [showSheetTests, setShowSheetTests] = useState(false);
  const [showQuickUnits, setShowQuickUnits] = useState(false);
  const [showExamplesGallery, setShowExamplesGallery] = useState(false);
  const [showWizardsMenu, setShowWizardsMenu] = useState(false);
  const wizardsMenuRef = useRef<HTMLDivElement | null>(null);
  const [evaluation, setEvaluation] = useState<"ready" | "running" | "failed">("ready");
  const [lastEvalMs, setLastEvalMs] = useState<number | null>(null);
  const [diffTabBaseline, setDiffTabBaseline] = useState<{
    worksheet: Worksheet;
    label: string;
  } | null>(null);
  const [toastMessage, setToastMessage] = useState<string | null>(null);
  const toastTimerRef = useRef<number | null>(null);
  const showToast = useCallback((msg: string) => {
    setToastMessage(msg);
    if (toastTimerRef.current) window.clearTimeout(toastTimerRef.current);
    toastTimerRef.current = window.setTimeout(() => {
      setToastMessage(null);
    }, 2600);
  }, []);
  const [snapshotBaseline, setSnapshotBaseline] = useState<{
    worksheet: Worksheet;
    savedAt: string;
  } | null>(null);
  const [diffUsesSnapshot, setDiffUsesSnapshot] = useState(false);
  const [currentPage, setCurrentPage] = useState<number>(1);
  const [contextMenu, setContextMenu] = useState<ContextMenuState | null>(null);
  const [sliderRegionIds, setSliderRegionIds] = useState<Set<string>>(() => new Set());
  const [reportMode, setReportMode] = useState(false);
  const [showVariables, setShowVariables] = useState(false);
  const [showChecks, setShowChecks] = useState(false);
  const [showOutline, setShowOutline] = useState(false);
  const [showHistory, setShowHistory] = useState(false);
  const [splitPdf, setSplitPdf] = useState(false);
  const [showRulers, setShowRulers] = useState(true);
  const [lockLayout, setLockLayout] = useState(false);
  const [a4OverlapInfo, setA4OverlapInfo] = useState<{ count: number; regionIds: string[] } | null>(
    null
  );
  const [lang, setLangState] = useState<Lang>(() => loadSavedLang());
  const [darkTheme, setDarkTheme] = useState<boolean>(() => {
    try {
      return window.localStorage.getItem("openmath_theme_v1") === "dark";
    } catch {
      return false;
    }
  });
  const [fileDragActive, setFileDragActive] = useState(false);
  const dragDepthRef = useRef<number>(0);

  const setLang = useCallback((next: Lang) => {
    setLangState(next);
    saveLang(next);
  }, []);

  const toggleTheme = useCallback(() => {
    setDarkTheme((prev) => {
      const next = !prev;
      try {
        window.localStorage.setItem("openmath_theme_v1", next ? "dark" : "light");
      } catch {
        // ignore
      }
      return next;
    });
  }, []);

  const t = useCallback((key: string) => translate(lang, key), [lang]);
  const displayStatus = useMemo(() => {
    if (status === "Готов") return t("status.ready");
    if (status === "Вычисление..." || status === "Пересчёт...") return t("status.evaluating");
    if (status === "Пересчитано") return t("status.evaluated");
    if (status === "Загрузка примера...") return t("status.loadingExample");
    return status;
  }, [status, t]);
  const [showErrorsPanel, setShowErrorsPanel] = useState(false);
  const [activeErrorIdx, setActiveErrorIdx] = useState(0);
  const [lintReport, setLintReport] = useState<LintReport | null>(null);
  const [showLintPanel, setShowLintPanel] = useState(false);
  const [lintBusy, setLintBusy] = useState(false);
  const [lintFilter, setLintFilter] = useState<"all" | "error" | "warning">("all");
  const [searchOpen, setSearchOpen] = useState(false);
  const [searchQuery, setSearchQuery] = useState("");
  const [searchIdx, setSearchIdx] = useState(0);
  const [searchReplaceOpen, setSearchReplaceOpen] = useState(false);
  const [searchReplaceValue, setSearchReplaceValue] = useState("");
  const [searchMatchCase, setSearchMatchCase] = useState(false);
  const [searchWholeWord, setSearchWholeWord] = useState(false);
  const [searchReplaceNote, setSearchReplaceNote] = useState<string | null>(null);
  const searchInputRef = useRef<HTMLInputElement | null>(null);
  const [recoveryBanner, setRecoveryBanner] = useState<{
    title: string;
    savedAt: string;
    worksheet: Worksheet;
  } | null>(null);
  const isDirtyRef = useRef<boolean>(false);

  const activeMathFieldRef = useRef<MathfieldElement | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const evalTimerRef = useRef<number | null>(null);
  const evalAbortRef = useRef<AbortController | null>(null);
  const docRevisionRef = useRef<number>(0);
  const activeSheetTabIdRef = useRef<string>(activeSheetTabId);
  const controlRequestSeqRef = useRef<Record<string, number>>({});
  const controlAbortMapRef = useRef<Record<string, AbortController>>({});
  const liveSessionIdRef = useRef<string | null>(
    typeof window !== "undefined" ? new URLSearchParams(window.location.search).get("session")?.trim() || null : null
  );
  const liveSessionVersionRef = useRef<number>(0);
  const applyingRemoteRef = useRef<boolean>(false);

  useEffect(() => {
    activeSheetTabIdRef.current = activeSheetTabId;
    docRevisionRef.current += 1;
    // Never reset controlRequestSeqRef: increment monotonic tab epoch & abort in-flight requests
    // so returning A -> B -> A can never recycle sequence IDs from an earlier epoch.
    controlRequestSeqRef.current.__tabEpoch = (controlRequestSeqRef.current.__tabEpoch ?? 0) + 1;
    Object.values(controlAbortMapRef.current).forEach((ac) => ac.abort());
    controlAbortMapRef.current = {};
  }, [activeSheetTabId]);

  const cancelPendingEval = useCallback(() => {
    setEvaluation("ready");
    if (evalTimerRef.current) {
      window.clearTimeout(evalTimerRef.current);
      evalTimerRef.current = null;
    }
    if (evalAbortRef.current) {
      evalAbortRef.current.abort();
      evalAbortRef.current = null;
    }
  }, []);

  const triggerEvaluate = useCallback((ws: Worksheet, immediate = false) => {
    if (evalTimerRef.current) {
      window.clearTimeout(evalTimerRef.current);
    }
    if (evalAbortRef.current) {
      evalAbortRef.current.abort();
    }
    const reqTabId = activeSheetTabIdRef.current;
    const reqRev = docRevisionRef.current;
    setStatus("Пересчёт...");
    setEvaluation("running");
    const runNow = async () => {
      const ctrl = new AbortController();
      evalAbortRef.current = ctrl;
      const t0 = performance.now();
      try {
        const evaluated = await evaluateWorksheet(ws, ctrl.signal);
        if (activeSheetTabIdRef.current !== reqTabId || docRevisionRef.current !== reqRev) {
          return;
        }
        setEvaluation("ready");
        setLastEvalMs(Math.max(1, Math.round(performance.now() - t0)));
        setWorksheet(evaluated);
        setStatus("Пересчитано");
      } catch (err) {
        if (err instanceof DOMException && err.name === "AbortError") return;
        if (activeSheetTabIdRef.current !== reqTabId) return;
        setEvaluation("failed");
        setStatus(`Ошибка API: ${err instanceof Error ? err.message : String(err)}`);
      }
    };
    if (immediate) {
      void runNow();
      return;
    }
    const delayMs = ws.regions.length > 80 ? 450 : 220;
    evalTimerRef.current = window.setTimeout(() => void runNow(), delayMs);
  }, []);

  const commitWorksheet = useCallback(
    (updater: (prev: Worksheet) => Worksheet, pushHistory = true) => {
      isDirtyRef.current = true;
      docRevisionRef.current += 1;
      let nextSnapshot: Worksheet | null = null;
      setWorksheet((prev) => {
        if (pushHistory) {
          setPast((h) => [...h.slice(-49), prev]);
          setFuture([]);
        }
        const next = updater(prev);
        nextSnapshot = next;
        triggerEvaluate(next);
        return next;
      });
      const sid = liveSessionIdRef.current;
      if (sid && !applyingRemoteRef.current && nextSnapshot) {
        const toPush = nextSnapshot;
        const expectedVer = liveSessionVersionRef.current > 0 ? liveSessionVersionRef.current : undefined;
        void pushLiveSessionWorksheet(sid, toPush, expectedVer, true).then((res) => {
          if (res.ok && typeof res.version === "number" && res.version >= liveSessionVersionRef.current) {
            liveSessionVersionRef.current = res.version;
          } else if (res.conflict) {
            setStatus(`Live-сессия: обнаружен конфликт версий (${sid}), синхронизация...`);
          }
        });
      }
    },
    [triggerEvaluate]
  );

  const handleUndo = useCallback(() => {
    setPast((h) => {
      if (h.length === 0) return h;
      const previous = h[h.length - 1];
      setWorksheet((cur) => {
        setFuture((f) => [cur, ...f.slice(0, 49)]);
        triggerEvaluate(previous);
        return previous;
      });
      return h.slice(0, -1);
    });
  }, [triggerEvaluate]);

  const handleRedo = useCallback(() => {
    setFuture((f) => {
      if (f.length === 0) return f;
      const nxt = f[0];
      setWorksheet((cur) => {
        setPast((h) => [...h.slice(-49), cur]);
        triggerEvaluate(nxt);
        return nxt;
      });
      return f.slice(1);
    });
  }, [triggerEvaluate]);

  const historyTimeline = useMemo(() => {
    const all = [...past, worksheet, ...future];
    const currentIdx = past.length;
    const startIdx = Math.max(0, all.length - 15);
    return {
      all,
      currentIdx,
      entries: all.slice(startIdx).map((ws, offset) => ({
        index: startIdx + offset,
        ws,
        isCurrent: startIdx + offset === currentIdx,
      })),
    };
  }, [past, worksheet, future]);

  const jumpToHistoryIndex = useCallback(
    (targetIdx: number) => {
      const all = [...past, worksheet, ...future];
      if (targetIdx < 0 || targetIdx >= all.length || targetIdx === past.length) {
        setShowHistory(false);
        return;
      }
      const picked = all[targetIdx];
      setPast(all.slice(0, targetIdx));
      setWorksheet(picked);
      setFuture(all.slice(targetIdx + 1));
      triggerEvaluate(picked);
      setShowHistory(false);
      setStatus(`Откат к ревизии #${targetIdx + 1}`);
    },
    [past, worksheet, future, triggerEvaluate]
  );

  // Autosave dirty session to localStorage for crash recovery (1s debounce)
  useEffect(() => {
    if (!isDirtyRef.current) return;
    const t = window.setTimeout(() => {
      try {
        const payload = JSON.stringify({
          dirty: true,
          savedAt: new Date().toLocaleTimeString(),
          title: worksheet.title,
          worksheet,
        });
        window.localStorage.setItem("openmath.autosave.v1", payload);
        window.localStorage.setItem("openmath_autosave_v1", payload);
      } catch {
        // ignore storage quota errors
      }
    }, 1000);
    return () => window.clearTimeout(t);
  }, [worksheet]);

  // Load initial double-clicked .mcdx file OR check crash recovery OR load first engineering example
  useEffect(() => {
    fetchServerVersion()
      .then((v) => {
        if (v) setAppVersion(v);
      })
      .catch(() => {});
    (async () => {
      try {
        const list = await listExamples();
        setExamples(list);
        try {
          const init = await fetchInitialFile();
          if (init.has_file && init.worksheet) {
            setWorksheet(enforceGostLayout(init.worksheet));
            setStatus(`Открыт файл: ${init.filename || "sheet"}`);
            return;
          }
        } catch {
          // ignore if initial-file endpoint unavailable
        }
        try {
          const raw =
            window.localStorage.getItem("openmath.autosave.v1") ||
            window.localStorage.getItem("openmath_autosave_v1");
          if (raw) {
            const parsed = JSON.parse(raw) as {
              dirty?: boolean;
              savedAt?: string;
              title?: string;
              worksheet?: Worksheet;
            };
            if (parsed.dirty && parsed.worksheet && Array.isArray(parsed.worksheet.regions)) {
              setRecoveryBanner({
                title: parsed.title || parsed.worksheet.title || "Черновик",
                savedAt: parsed.savedAt || "",
                worksheet: parsed.worksheet,
              });
            }
          }
        } catch {
          // ignore corrupted autosave
        }
        if (list.length > 0 && !new URLSearchParams(window.location.search).get("session")) {
          const first = await loadExample(list[0].id);
          setWorksheet(enforceGostLayout(first));
          setStatus("Готов");
        }
      } catch {
        setStatus("Ожидание бэкенда API...");
      }
    })();
  }, []);

  // Optional live bidirectional session sync when opened with `?session=<session_id>`
  useEffect(() => {
    const sid = liveSessionIdRef.current;
    if (!sid) return;
    let closed = false;
    let ws: WebSocket | null = null;
    let es: EventSource | null = null;

    const applyRemote = (payload: { type?: string; worksheet?: Worksheet; version?: number; stale?: boolean }) => {
      if (closed) return;
      if (payload?.type === "conflict") {
        setStatus(`Live-сессия: конфликт версий (${sid})`);
        if (ws && ws.readyState === WebSocket.OPEN) {
          ws.send(JSON.stringify({ action: "sync" }));
        }
        return;
      }
      if (!payload?.worksheet) return;
      const incomingVer = typeof payload.version === "number" ? payload.version : 0;
      if (incomingVer > 0 && incomingVer < liveSessionVersionRef.current) {
        return;
      }
      cancelPendingEval();
      applyingRemoteRef.current = true;
      try {
        if (incomingVer > 0) {
          liveSessionVersionRef.current = incomingVer;
        }
        docRevisionRef.current += 1;
        setWorksheet(enforceGostLayout(payload.worksheet));
        const staleTag = payload.stale ? " · устарело" : "";
        setStatus(`Live-сессия: ${sid} (v${incomingVer || 1}${staleTag})`);
      } finally {
        applyingRemoteRef.current = false;
      }
    };

    const startSseFallback = () => {
      if (closed || es) return;
      try {
        es = new EventSource(getLiveSessionSseUrl(sid));
        const onEv = (ev: MessageEvent) => {
          try {
            applyRemote(JSON.parse(ev.data));
          } catch {
            // ignore malformed SSE frame
          }
        };
        for (const t of [
          "snapshot",
          "worksheet_replaced",
          "region_upserted",
          "region_deleted",
          "evaluated",
          "control_triggered",
          "undo",
          "redo",
        ]) {
          es.addEventListener(t, onEv as EventListener);
        }
      } catch {
        // ignore if EventSource unavailable
      }
    };

    try {
      ws = new WebSocket(getLiveSessionWsUrl(sid));
      ws.onmessage = (ev) => {
        try {
          applyRemote(JSON.parse(String(ev.data)));
        } catch {
          // ignore malformed WS frame
        }
      };
      ws.onerror = () => {
        if (!closed) startSseFallback();
      };
    } catch {
      startSseFallback();
    }

    return () => {
      closed = true;
      try {
        ws?.close();
      } catch {
        // ignore
      }
      try {
        es?.close();
      } catch {
        // ignore
      }
    };
  }, [cancelPendingEval]);

  const handleUpdateRegion = useCallback(
    (updated: Region, pushHistory = true) => {
      commitWorksheet((prev) => {
        let nextRegions = prev.regions.map((r) => (r.id === updated.id ? updated : r));
        // Сворачивание и параметры области меняют видимость, координаты формул остаются прежними.
        const needsReflow = updated.kind !== "area" || prev.regions.some((r) =>
          r.id === updated.id && (r.x !== updated.x || r.y !== updated.y || r.page !== updated.page)
        );
        if (autoReflow && pushHistory && needsReflow) {
          nextRegions = reflowNoOverlap(nextRegions, updated.id, prev.page_settings.grid_step_mm || 5);
          return enforceGostLayout({ ...prev, regions: nextRegions });
        }
        return { ...prev, regions: nextRegions };
      }, pushHistory);
    },
    [autoReflow, commitWorksheet]
  );

  const handleSelect = useCallback((id: string | null, additive = false) => {
    if (!id) {
      setSelectedIds([]);
      setAutoFocusId(null);
      return;
    }
    setCursor(null);
    setAutoFocusId((cur) => (cur === id ? cur : null));
    if (additive) {
      setSelectedIds((prev) =>
        prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]
      );
    } else {
      setSelectedIds([id]);
    }
  }, []);

  const handleSetCursor = useCallback((pos: CanvasCursor | null) => {
    setCursor(pos);
    if (pos) {
      setAutoFocusId(null);
    }
  }, []);

  const handleFocusMathField = useCallback((mf: MathfieldElement | null) => {
    activeMathFieldRef.current = mf;
  }, []);

  const handleMoveRegions = useCallback(
    (updates: Array<{ id: string; x: number; y: number }>, pushHistory = true) => {
      const map = new Map(updates.map((u) => [u.id, u]));
      commitWorksheet(
        (prev) => ({
          ...prev,
          regions: prev.regions.map((r) => {
            const u = map.get(r.id);
            return u ? { ...r, x: u.x, y: u.y } : r;
          }),
        }),
        pushHistory
      );
    },
    [commitWorksheet]
  );

  const handleDeleteRegion = useCallback(
    (id: string) => {
      commitWorksheet((prev) => ({
        ...prev,
        regions: prev.regions.filter((r) => r.id !== id),
      }));
      setSelectedIds((cur) => cur.filter((x) => x !== id));
    },
    [commitWorksheet]
  );

  const handleDeleteSelected = useCallback(() => {
    if (selectedIds.length === 0) return;
    const delSet = new Set(selectedIds);
    commitWorksheet((prev) => ({
      ...prev,
      regions: prev.regions.filter((r) => !delSet.has(r.id)),
    }));
    setSelectedIds([]);
  }, [selectedIds, commitWorksheet]);

  const handleCopySelected = useCallback(
    (cut = false) => {
      if (selectedIds.length === 0) return;
      const selSet = new Set(selectedIds);
      const picked = worksheet.regions.filter((r) => selSet.has(r.id));
      if (picked.length === 0) return;
      try {
        window.localStorage.setItem("openmath_clipboard_v1", JSON.stringify(picked));
      } catch {
        // ignore storage quota errors
      }
      setStatus(`${cut ? "Вырезано" : "Скопировано"} блоков: ${picked.length}`);
      if (cut) {
        commitWorksheet((prev) => ({
          ...prev,
          regions: prev.regions.filter((r) => !selSet.has(r.id)),
        }));
        setSelectedIds([]);
      }
    },
    [selectedIds, worksheet.regions, commitWorksheet]
  );

  const handlePasteBlocks = useCallback(() => {
    let raw = "";
    try {
      raw = window.localStorage.getItem("openmath_clipboard_v1") || "";
    } catch {
      return;
    }
    if (!raw) return;
    try {
      const items = JSON.parse(raw) as Region[];
      if (!Array.isArray(items) || items.length === 0) return;
      const minX = Math.min(...items.map((r) => r.x));
      const minY = Math.min(...items.map((r) => r.y));
      const maxExistingPage = Math.max(
        minPages,
        1,
        ...worksheet.regions.map((r) => r.page || 1)
      );
      const basePage = cursor?.page ?? Math.min(items[0].page ?? 1, maxExistingPage);
      const dx = cursor ? cursor.x - minX : 10;
      const dy = cursor ? cursor.y - minY : 15;
      const clones = items.map((r, idx) => ({
        ...r,
        id: `r_${Date.now().toString(36)}_${idx}_${Math.random().toString(36).slice(2, 5)}`,
        page: basePage,
        x: Math.max(10, Math.min(175, Math.round(r.x + dx))),
        y: Math.max(10, Math.min(260, Math.round(r.y + dy))),
        alias: null,
      }));
      commitWorksheet((prev) => ({
        ...prev,
        regions: [...prev.regions, ...clones],
      }));
      setSelectedIds(clones.map((c) => c.id));
      setCursor(null);
      setStatus(`Вставлено блоков: ${clones.length}`);
    } catch {
      // ignore invalid clipboard JSON
    }
  }, [cursor, minPages, worksheet.regions, commitWorksheet]);

  const handleAlignSelected = useCallback(
    (axis: "left" | "top") => {
      if (selectedIds.length < 2) return;
      const selSet = new Set(selectedIds);
      const picked = worksheet.regions.filter((r) => selSet.has(r.id));
      if (picked.length < 2) return;
      const targetVal =
        axis === "left"
          ? Math.min(...picked.map((r) => r.x))
          : Math.min(...picked.map((r) => r.y));
      commitWorksheet((prev) => ({
        ...prev,
        regions: prev.regions.map((r) =>
          selSet.has(r.id) ? (axis === "left" ? { ...r, x: targetVal } : { ...r, y: targetVal }) : r
        ),
      }));
    },
    [selectedIds, worksheet.regions, commitWorksheet]
  );

  const handleDistributeSelectedY = useCallback(() => {
    if (selectedIds.length < 3) return;
    const selSet = new Set(selectedIds);
    const picked = worksheet.regions
      .filter((r) => selSet.has(r.id))
      .sort((a, b) => a.y - b.y || a.x - b.x);
    if (picked.length < 3) return;
    const minY = picked[0].y;
    const maxY = picked[picked.length - 1].y;
    const step = (maxY - minY) / (picked.length - 1);
    const yById = new Map<string, number>();
    picked.forEach((r, idx) => {
      yById.set(r.id, Math.round(minY + step * idx));
    });
    commitWorksheet((prev) => ({
      ...prev,
      regions: prev.regions.map((r) => (yById.has(r.id) ? { ...r, y: yById.get(r.id)! } : r)),
    }));
    setStatus(`Выровнено по Y: ${picked.length} блоков`);
  }, [selectedIds, worksheet.regions, commitWorksheet]);

  const handleSnapSelectedToGrid = useCallback(() => {
    if (selectedIds.length === 0) return;
    const selSet = new Set(selectedIds);
    const step = Math.max(1, worksheet.page_settings.grid_step_mm || 5);
    commitWorksheet((prev) => ({
      ...prev,
      regions: prev.regions.map((r) =>
        selSet.has(r.id)
          ? {
              ...r,
              x: Math.max(5, Math.min(195, Math.round(r.x / step) * step)),
              y: Math.max(5, Math.min(280, Math.round(r.y / step) * step)),
            }
          : r
      ),
    }));
    setStatus(`Привязано к сетке (${step} мм): ${selectedIds.length} блоков`);
  }, [selectedIds, worksheet.page_settings.grid_step_mm, commitWorksheet]);

  const handleNudgeSelected = useCallback(
    (dxMm: number, dyMm: number) => {
      if (selectedIds.length === 0) return;
      const selSet = new Set(selectedIds);
      commitWorksheet((prev) => ({
        ...prev,
        regions: prev.regions.map((r) =>
          selSet.has(r.id)
            ? {
                ...r,
                x: Math.max(5, Math.min(195, Math.round(r.x + dxMm))),
                y: Math.max(5, Math.min(280, Math.round(r.y + dyMm))),
              }
            : r
        ),
      }));
    },
    [selectedIds, commitWorksheet]
  );

  const handleAutoPaginate = useCallback(() => {
    isDirtyRef.current = true;
    setWorksheet((prev) => {
      setPast((h) => [...h.slice(-49), prev]);
      setFuture([]);
      return {
        ...prev,
        regions: paginateRegions(prev.regions, prev.page_settings),
      };
    });
    setStatus("Выполнена авторазбивка по страницам A4");
  }, []);

  const handleDuplicateRegion = useCallback(
    (id: string) => {
      commitWorksheet((prev) => {
        const src = prev.regions.find((r) => r.id === id);
        if (!src) return prev;
        const copy: Region = {
          ...src,
          id: `r_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 5)}`,
          x: Math.min(185, src.x + 7),
          y: Math.min(260, src.y + 7),
          alias: null,
        };
        let nextRegions = [...prev.regions, copy];
        if (autoReflow) {
          nextRegions = reflowNoOverlap(nextRegions, copy.id, prev.page_settings.grid_step_mm || 5);
        }
        setSelectedIds([copy.id]);
        return { ...prev, regions: nextRegions };
      });
    },
    [autoReflow, commitWorksheet]
  );

  const handleDuplicateSelected = useCallback(() => {
    if (selectedIds.length === 0) return;
    if (selectedIds.length === 1) {
      handleDuplicateRegion(selectedIds[0]);
      setStatus("Блок продублирован (Ctrl+D)");
      return;
    }
    const selSet = new Set(selectedIds);
    const now = Date.now().toString(36);
    const createdIds: string[] = [];
    commitWorksheet((prev) => {
      const clones: Region[] = prev.regions
        .filter((r) => selSet.has(r.id))
        .map((src, idx) => {
          const nid = `r_${now}_${idx}_${Math.random().toString(36).slice(2, 5)}`;
          createdIds.push(nid);
          return {
            ...src,
            id: nid,
            x: Math.min(185, src.x + 7),
            y: Math.min(260, src.y + 7),
            alias: null,
          };
        });
      if (clones.length === 0) return prev;
      return { ...prev, regions: [...prev.regions, ...clones] };
    });
    if (createdIds.length > 0) setSelectedIds(createdIds);
    setStatus(`Дублировано блоков: ${createdIds.length} (Ctrl+D)`);
  }, [selectedIds, handleDuplicateRegion, commitWorksheet]);

  const handleCreateAt = useCallback(
    (page: number, x: number, y: number, kind: "math" | "text" = "math", initialExpr = "") => {
      const reg = makeBlankRegion(kind, y, page, initialExpr);
      reg.x = x;
      if (kind === "math") {
        reg.expression = initialExpr;
        reg.latex = initialExpr;
      } else {
        reg.text = initialExpr;
      }
      commitWorksheet((prev) => ({ ...prev, regions: [...prev.regions, reg] }));
      setSelectedIds([reg.id]);
      setAutoFocusId(reg.id);
      setCursor(null);
    },
    [commitWorksheet]
  );

  const addRegion = useCallback(
    (kind: RegionKind, presetExpr?: string) => {
      const maxPage = Math.max(minPages, 1, ...worksheet.regions.map((r) => r.page || 1));
      const onLast = worksheet.regions.filter((r) => (r.page || 1) === maxPage);
      const maxY = onLast.reduce((acc, r) => Math.max(acc, r.y + estimateRegionHeightMm(r)), 15);
      const probeReg = makeBlankRegion(kind, 20, maxPage, presetExpr);
      const estH = estimateRegionHeightMm(probeReg);
      const safeBot = getPageSafeBottomMm(worksheet.page_settings, maxPage);
      const candY = Math.ceil(maxY / 5) * 5 + 5;
      const overflows = candY + estH > safeBot;
      const targetPage = cursor?.page ?? (overflows ? maxPage + 1 : maxPage);
      const nextY = cursor?.y ?? (overflows ? 18 : candY);
      const reg = makeBlankRegion(kind, nextY, targetPage, presetExpr);
      if (cursor) reg.x = cursor.x;
      commitWorksheet((prev) => ({ ...prev, regions: [...prev.regions, reg] }));
      setSelectedIds([reg.id]);
      setCursor(null);
    },
    [minPages, worksheet.regions, worksheet.page_settings, cursor, commitWorksheet]
  );

  const addMathRegionBatch = useCallback(
    (expressions: string[]) => {
      const cleaned = expressions.map((e) => e.trim()).filter(Boolean);
      if (cleaned.length === 0) return;
      const added: Region[] = [];
      let curPage = cursor?.page ?? Math.max(minPages, 1, ...worksheet.regions.map((r) => r.page || 1));
      const onPage = worksheet.regions.filter((r) => (r.page || 1) === curPage);
      const maxY = onPage.reduce((acc, r) => Math.max(acc, r.y + estimateRegionHeightMm(r)), 15);
      let curY = cursor?.y ?? (Math.ceil(maxY / 5) * 5 + 5);
      const baseX = cursor?.x ?? 20;

      for (const expr of cleaned) {
        const probe = makeBlankRegion("math", 20, curPage, expr);
        const estH = estimateRegionHeightMm(probe);
        const safeBot = getPageSafeBottomMm(worksheet.page_settings, curPage);
        if (curY + estH > safeBot) {
          curPage += 1;
          curY = 18;
        }
        const reg = makeBlankRegion("math", curY, curPage, expr);
        reg.x = baseX;
        added.push(reg);
        curY += Math.max(12, Math.ceil((estH + 3) / 5) * 5);
      }

      commitWorksheet((prev) => ({ ...prev, regions: [...prev.regions, ...added] }));
      setSelectedIds([added[added.length - 1].id]);
      setCursor(null);
      window.requestAnimationFrame(() => {
        const el = document.querySelector(`[data-region-id="${added[0].id}"]`);
        if (el instanceof HTMLElement) {
          el.scrollIntoView({ behavior: "smooth", block: "center" });
        }
      });
    },
    [minPages, worksheet.regions, worksheet.page_settings, cursor, commitWorksheet]
  );

  const focusAndScrollToRegion = useCallback((region: Region) => {
    setSelectedIds([region.id]);
    setCursor(null);
    if (region.kind === "math") {
      setAutoFocusId(region.id);
    } else {
      setAutoFocusId(null);
    }
    window.requestAnimationFrame(() => {
      const el = document.querySelector(`[data-region-id="${region.id}"]`);
      if (el instanceof HTMLElement) {
        el.scrollIntoView({ behavior: "smooth", block: "center" });
      }
    });
  }, []);

  const errorRegions = useMemo(() => {
    return [...worksheet.regions]
      .filter((r) => r.result && !r.result.ok)
      .sort((a, b) => (a.page || 1) - (b.page || 1) || a.y - b.y || a.x - b.x);
  }, [worksheet.regions]);

  const searchMatches = useMemo(() => {
    const rawQ = searchQuery.trim();
    if (!rawQ) return [];
    const needle = searchMatchCase ? rawQ : rawQ.toLowerCase();
    const sorted = [...worksheet.regions].sort(
      (a, b) => (a.page || 1) - (b.page || 1) || a.y - b.y || a.x - b.x
    );
    return sorted.filter((r) => {
      const hayParts: string[] = [
        r.expression || "",
        r.alias || "",
        r.text || "",
        r.table_name || "",
        (r.headers || []).join(" "),
        (r.rows || []).flat().map(String).join(" "),
        r.plot_title || "",
        (r.plot_exprs || []).join(" "),
        (r.plot_secondary_exprs || []).join(" "),
        (r.plot_markers || []).join(" "),
        r.program_target || "",
        r.program_code || "",
        (r.constraints || []).join(" "),
        r.area_title || "",
        r.result?.display_value || "",
        r.result?.unit || "",
        r.result?.error || "",
      ];
      const hay = hayParts.join(" ");
      return (searchMatchCase ? hay : hay.toLowerCase()).includes(needle);
    });
  }, [worksheet.regions, searchQuery, searchMatchCase]);

  const dependencyChain = useMemo(() => {
    const focusId = selectedIds.length === 1 ? selectedIds[0] : null;
    return getDependencyChain(worksheet.regions, focusId);
  }, [worksheet.regions, selectedIds]);

  const replaceTextInString = useCallback(
    (src: string, needle: string, repl: string): { next: string; count: number } => {
      if (!src || !needle) return { next: src, count: 0 };
      const escaped = needle.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
      const pattern = searchWholeWord
        ? `(?<![A-Za-zА-Яа-яЁёΑ-Ωα-ω0-9_])${escaped}(?![A-Za-zА-Яа-яЁёΑ-Ωα-ω0-9_])`
        : escaped;
      const re = new RegExp(pattern, searchMatchCase ? "g" : "gi");
      let count = 0;
      const next = src.replace(re, () => {
        count += 1;
        return repl;
      });
      return { next, count };
    },
    [searchMatchCase, searchWholeWord]
  );

  const applyReplaceOnRegion = useCallback(
    (r: Region, needle: string, repl: string): { updated: Region; replaced: number } => {
      let total = 0;
      let nextRegion: Region = r;
      const patchStr = (val: string) => {
        const { next, count } = replaceTextInString(val, needle, repl);
        total += count;
        return next;
      };
      if (r.kind === "math" && r.expression) {
        const nextExpr = patchStr(r.expression);
        if (nextExpr !== r.expression) {
          nextRegion = { ...nextRegion, expression: nextExpr, latex: "" };
        }
      }
      if (r.kind === "text" && r.text) {
        const nextText = patchStr(r.text);
        if (nextText !== r.text) nextRegion = { ...nextRegion, text: nextText };
      }
      if (r.kind === "area" && r.area_title) {
        const nextTitle = patchStr(r.area_title);
        if (nextTitle !== r.area_title) nextRegion = { ...nextRegion, area_title: nextTitle };
      }
      if (r.kind === "plot") {
        const nextTitle = r.plot_title ? patchStr(r.plot_title) : r.plot_title;
        const nextExprs = (r.plot_exprs || []).map((ex) => patchStr(ex));
        if (nextTitle !== r.plot_title || nextExprs.some((ex, i) => ex !== r.plot_exprs[i])) {
          nextRegion = { ...nextRegion, plot_title: nextTitle, plot_exprs: nextExprs };
        }
      }
      if (r.kind === "program" && r.program_code) {
        const nextCode = patchStr(r.program_code);
        if (nextCode !== r.program_code) nextRegion = { ...nextRegion, program_code: nextCode };
      }
      return { updated: nextRegion, replaced: total };
    },
    [replaceTextInString]
  );

  const handleReplaceOne = useCallback(() => {
    const needle = searchQuery.trim();
    if (!needle || searchMatches.length === 0) return;
    const target = searchMatches[Math.min(searchIdx, searchMatches.length - 1)];
    if (!target) return;
    const { updated, replaced } = applyReplaceOnRegion(target, needle, searchReplaceValue);
    if (replaced === 0) {
      setSearchReplaceNote("Нет замен в текущем блоке");
      return;
    }
    commitWorksheet((prev) => ({
      ...prev,
      regions: prev.regions.map((r) => (r.id === target.id ? updated : r)),
    }));
    setSearchReplaceNote(`Заменено: ${replaced}`);
    setStatus(`Заменено вхождений: ${replaced}`);
  }, [searchQuery, searchMatches, searchIdx, applyReplaceOnRegion, searchReplaceValue, commitWorksheet]);

  const handleReplaceAll = useCallback(() => {
    const needle = searchQuery.trim();
    if (!needle || searchMatches.length === 0) return;
    let totalReplaced = 0;
    let touchedRegions = 0;
    const nextRegions = worksheet.regions.map((r) => {
      const { updated, replaced } = applyReplaceOnRegion(r, needle, searchReplaceValue);
      if (replaced > 0) {
        totalReplaced += replaced;
        touchedRegions += 1;
        return updated;
      }
      return r;
    });
    if (totalReplaced === 0) {
      setSearchReplaceNote("Совпадений для замены не найдено");
      return;
    }
    commitWorksheet((prev) => ({ ...prev, regions: nextRegions }));
    setSearchReplaceNote(`Заменено: ${totalReplaced} (в ${touchedRegions} бл.)`);
    setStatus(`Заменено ${totalReplaced} вхождений`);
  }, [searchQuery, searchMatches, worksheet.regions, applyReplaceOnRegion, searchReplaceValue, commitWorksheet]);

  const handleSetAllAreasCollapsed = useCallback(
    (collapsed: boolean) => {
      commitWorksheet((prev) => ({
        ...prev,
        regions: prev.regions.map((r) =>
          r.kind === "area" ? { ...r, area_collapsed: collapsed } : r
        ),
      }));
      setStatus(collapsed ? "Все области свёрнуты" : "Все области развёрнуты");
    },
    [commitWorksheet]
  );

  const handleToggleAreaCollapsed = useCallback(
    (areaRegion: Region) => {
      handleUpdateRegion({ ...areaRegion, area_collapsed: !areaRegion.area_collapsed }, true);
    },
    [handleUpdateRegion]
  );

  const measureDomA4Overlaps = useCallback(() => {
    const pxPerMm = (96 / 25.4) * Math.max(0.25, zoom);
    const heightsMmById = new Map<string, number>();
    const widthsMmById = new Map<string, number>();
    const overlappingIds = new Set<string>();
    let pairCount = 0;
    const tol = 2;
    const pageEls = Array.from(document.querySelectorAll<HTMLElement>(".om-page[data-page-num]"));
    for (const pageEl of pageEls) {
      const cards = Array.from(
        pageEl.querySelectorAll<HTMLElement>(".om-region[data-region-id]:not(.om-region-area)")
      );
      const boxes = cards
        .map((el) => {
          const id = el.dataset.regionId || "";
          const rect = el.getBoundingClientRect();
          if (id && rect.height > 0) {
            heightsMmById.set(id, rect.height / pxPerMm);
          }
          if (id && rect.width > 0) {
            widthsMmById.set(id, rect.width / pxPerMm);
          }
          return { id, rect };
        })
        .filter((b) => b.id && b.rect.width > 1 && b.rect.height > 1);
      for (let i = 0; i < boxes.length; i++) {
        const a = boxes[i].rect;
        for (let j = i + 1; j < boxes.length; j++) {
          const b = boxes[j].rect;
          if (
            a.left + tol < b.right &&
            b.left + tol < a.right &&
            a.top + tol < b.bottom &&
            b.top + tol < a.bottom
          ) {
            pairCount += 1;
            overlappingIds.add(boxes[i].id);
            overlappingIds.add(boxes[j].id);
          }
        }
      }
    }
    return {
      count: pairCount,
      regionIds: Array.from(overlappingIds),
      heightsMmById,
      widthsMmById,
    };
  }, [zoom]);

  const handleCheckA4Layout = useCallback(() => {
    const { count, regionIds } = measureDomA4Overlaps();
    if (count === 0) {
      setA4OverlapInfo(null);
      setStatus(t("a4.cleanToast"));
      showToast(t("a4.cleanToast"));
    } else {
      setA4OverlapInfo({ count, regionIds });
      const msg = `${t("a4.foundPrefix")} ${count}`;
      setStatus(msg);
      showToast(msg);
    }
  }, [measureDomA4Overlaps, t, showToast]);

  const pendingImportReflowRef = useRef(0);

  const runReflowA4Overlaps = useCallback(
    (silent: boolean): number => {
      const { count, heightsMmById, widthsMmById } = measureDomA4Overlaps();
      if (silent && count === 0) return 0;
      const psCur = worksheet.page_settings;
      const topStart = psCur.gost_frame ? 14 : Math.max(15, psCur.margin_top_mm || 15);
      const gapMm = silent ? 1.5 : 3;
      const roundMm = (v: number) =>
        silent ? Math.ceil(v * 2) / 2 : Math.ceil(v / (psCur.grid_step_mm || 5)) * (psCur.grid_step_mm || 5);

      const updatedMap = new Map<string, Region>();
      for (const r of worksheet.regions) updatedMap.set(r.id, { ...r });

      let maxPageAfter = Math.max(minPages, ...worksheet.regions.map((r) => r.page || 1), 1);
      let changed = false;

      // Track original vertical layout so section headers (e.g. "Решение:") that originally
      // sat below ALL preceding blocks across columns stay below them after single-column reflow.
      const origYById = new Map<string, number>();
      for (const r of worksheet.regions) origYById.set(r.id, r.y);

      // Process pages dynamically (including newly created overflow pages) until stable
      for (let pNum = 1; pNum <= maxPageAfter + 2; pNum++) {
        const bottomLimit = getPageSafeBottomMm(psCur, pNum);
        const items = Array.from(updatedMap.values())
          .filter((r) => (r.page || 1) === pNum && r.kind !== "area")
          .sort((a, b) => a.y - b.y || a.x - b.x);
        if (items.length === 0) continue;

        // Identify full-row section barriers on this page: blocks that originally sat strictly below
        // the bottom edge of every preceding block on the same page (across all columns).
        const barrierIds = new Set<string>();
        for (let i = 1; i < items.length; i++) {
          const cand = items[i];
          if (cand.kind !== "text") continue;
          const candOrigY = origYById.get(cand.id) ?? cand.y;
          let satBelowAll = true;
          let hasDifferentCol = false;
          for (let k = 0; k < i; k++) {
            const prev = items[k];
            const prevOrigY = origYById.get(prev.id) ?? prev.y;
            const prevH = Math.max(heightsMmById.get(prev.id) ?? 0, silent ? 0 : estimateRegionHeightMm(prev));
            if (prevOrigY + prevH > candOrigY + 0.5) {
              satBelowAll = false;
              break;
            }
            const prevW = widthsMmById.get(prev.id) ?? prev.width;
            const candW = widthsMmById.get(cand.id) ?? cand.width;
            const horizOverlap = prev.x < cand.x + candW - 0.8 && prev.x + prevW - 0.8 > cand.x;
            if (!horizOverlap) hasDifferentCol = true;
          }
          if (satBelowAll && hasDifferentCol) barrierIds.add(cand.id);
        }

        for (let i = 0; i < items.length; i++) {
          const upper = updatedMap.get(items[i].id)!;
          if ((upper.page || 1) !== pNum) continue;
          const hUpper = Math.max(heightsMmById.get(upper.id) ?? 0, silent ? 0 : estimateRegionHeightMm(upper));
          const wUpper = widthsMmById.get(upper.id) ?? upper.width;
          const upperBottom = upper.y + hUpper + gapMm;
          for (let j = i + 1; j < items.length; j++) {
            const lower = updatedMap.get(items[j].id)!;
            if ((lower.page || 1) !== pNum) continue;
            const wLower = widthsMmById.get(lower.id) ?? lower.width;
            const horizOverlap =
              upper.x < lower.x + wLower - 0.8 && upper.x + wUpper - 0.8 > lower.x;
            const isSectionBarrier =
              barrierIds.has(lower.id) && (origYById.get(upper.id) ?? upper.y) < (origYById.get(lower.id) ?? lower.y) - 0.5;
            if ((horizOverlap || isSectionBarrier) && lower.y < upperBottom - 0.2) {
              const hLower = Math.max(heightsMmById.get(lower.id) ?? 0, silent ? 0 : estimateRegionHeightMm(lower));
              const nextY = roundMm(upperBottom);
              if (nextY + hLower > bottomLimit) {
                const targetPage = pNum + 1;
                maxPageAfter = Math.max(maxPageAfter, targetPage);
                // Place at the top of the next page; next loop iteration resolves collisions there
                updatedMap.set(lower.id, { ...lower, page: targetPage, y: topStart });
                changed = true;
              } else if (nextY > lower.y + 0.1) {
                updatedMap.set(lower.id, { ...lower, y: nextY });
                changed = true;
              }
            }
          }
        }
      }

      if (maxPageAfter > minPages) setMinPages(maxPageAfter);
      if (silent) {
        if (changed) {
          setWorksheet((prev) => ({
            ...prev,
            regions: paginateRegionsGost(
              prev.regions.map((r) => updatedMap.get(r.id) ?? r),
              prev.page_settings
            ),
          }));
        }
        setA4OverlapInfo(null);
      } else {
        commitWorksheet((prev) => ({
          ...prev,
          regions: paginateRegionsGost(
            prev.regions.map((r) => updatedMap.get(r.id) ?? r),
            prev.page_settings
          ),
        }));
        setA4OverlapInfo(null);
        setStatus(t("a4.fixedToast"));
        showToast(t("a4.fixedToast"));
      }
      return count;
    },
    [measureDomA4Overlaps, worksheet, minPages, commitWorksheet, t, showToast]
  );

  const handleFixA4Overlaps = useCallback(() => {
    runReflowA4Overlaps(false);
  }, [runReflowA4Overlaps]);

  useEffect(() => {
    if (pendingImportReflowRef.current <= 0) return;
    pendingImportReflowRef.current -= 1;
    const timer = window.setTimeout(() => {
      window.requestAnimationFrame(() => {
        const remaining = runReflowA4Overlaps(true);
        if (remaining > 0 && pendingImportReflowRef.current <= 0) {
          // Allow one follow-up pass after newly paginated DOM boxes settle
          pendingImportReflowRef.current = 0;
        }
      });
    }, 320);
    return () => window.clearTimeout(timer);
  }, [worksheet, runReflowA4Overlaps]);

  const searchMatchIds = useMemo(() => searchMatches.map((r) => r.id), [searchMatches]);

  const jumpToSearchMatch = useCallback(
    (idx: number) => {
      if (searchMatches.length === 0) return;
      const wrapped = ((idx % searchMatches.length) + searchMatches.length) % searchMatches.length;
      setSearchIdx(wrapped);
      focusAndScrollToRegion(searchMatches[wrapped]);
    },
    [searchMatches, focusAndScrollToRegion]
  );

  const jumpToError = useCallback(
    (idx: number) => {
      if (errorRegions.length === 0) return;
      const wrapped = ((idx % errorRegions.length) + errorRegions.length) % errorRegions.length;
      setActiveErrorIdx(wrapped);
      focusAndScrollToRegion(errorRegions[wrapped]);
    },
    [errorRegions, focusAndScrollToRegion]
  );

  const handleRunLint = useCallback(async () => {
    setLintBusy(true);
    setStatus("Проверка листа (Lint)...");
    try {
      const report = await lintWorksheetApi(worksheet, false);
      setLintReport(report);
      setShowLintPanel(true);
      setStatus(
        report.error_count === 0 && report.warning_count === 0
          ? "Lint: 0 ошибок, 0 предупреждений"
          : `Lint: ошибок ${report.error_count}, предупреждений ${report.warning_count}`
      );
    } catch (err) {
      setStatus(`Ошибка Lint: ${err instanceof Error ? err.message : String(err)}`);
    } finally {
      setLintBusy(false);
    }
  }, [worksheet]);

  const jumpToRegionById = useCallback(
    (regionId: string) => {
      if (!regionId) return;
      const target = worksheet.regions.find((r) => r.id === regionId);
      if (target) {
        focusAndScrollToRegion(target);
      }
    },
    [worksheet.regions, focusAndScrollToRegion]
  );

  const handlePickCatalogFunction = useCallback(
    (entry: FunctionEntry) => {
      if (entry.regionKind === "solve") {
        addRegion("solve");
        return;
      }
      addRegion("math", entry.snippet);
    },
    [addRegion]
  );

  // Mathcad Prime 1-to-1 keyboard shortcuts + Ctrl+F sheet search + multi-select clipboard + click-and-type
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement | null;
      const inEditable =
        target &&
        ((target.tagName === "INPUT" &&
          (target as HTMLInputElement).type !== "checkbox" &&
          (target as HTMLInputElement).type !== "radio") ||
          target.tagName === "TEXTAREA" ||
          target.tagName === "SELECT" ||
          target.tagName === "MATH-FIELD" ||
          target.isContentEditable);
      const ctrl = e.ctrlKey || e.metaKey;
      const key = e.key.toLowerCase();

      if (ctrl && !e.shiftKey && !e.altKey && key === "k") {
        e.preventDefault();
        setShowCommandPalette((v) => !v);
        return;
      }

      if (ctrl && !e.shiftKey && !e.altKey && key === "s") {
        e.preventDefault();
        const blob = new Blob([JSON.stringify(worksheet, null, 2)], { type: "application/json" });
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        a.download = `${(worksheet.title || "OpenMath").slice(0, 26)}.omath.json`;
        a.click();
        URL.revokeObjectURL(url);
        isDirtyRef.current = false;
        setRecoveryBanner(null);
        setStatus("Сохранено (.omath.json)");
        showToast("Расчёт сохранён (.omath.json)");
        return;
      }

      if (ctrl && !e.altKey && e.key === "0") {
        e.preventDefault();
        setZoom(1.0);
        showToast("Масштаб: 100%");
        return;
      }

      if (ctrl && !e.altKey && (e.key === "=" || e.key === "+")) {
        e.preventDefault();
        setZoom((z) => {
          const next = Math.min(1.6, Math.round((z + 0.1) * 100) / 100);
          return next;
        });
        return;
      }

      if (ctrl && !e.altKey && (e.key === "-" || e.key === "_")) {
        e.preventDefault();
        setZoom((z) => {
          const next = Math.max(0.5, Math.round((z - 0.1) * 100) / 100);
          return next;
        });
        return;
      }

      if (ctrl && !e.shiftKey && !e.altKey && key === "f") {
        e.preventDefault();
        setSearchOpen(true);
        setSearchReplaceNote(null);
        window.setTimeout(() => {
          searchInputRef.current?.focus();
          searchInputRef.current?.select();
        }, 20);
        return;
      }

      if (ctrl && !e.shiftKey && !e.altKey && key === "h") {
        e.preventDefault();
        setSearchOpen(true);
        setSearchReplaceOpen(true);
        setSearchReplaceNote(null);
        window.setTimeout(() => {
          searchInputRef.current?.focus();
          searchInputRef.current?.select();
        }, 20);
        return;
      }

      if (e.key === "F1") {
        e.preventDefault();
        setShowHotkeys((v) => !v);
        return;
      }

      if (e.key === "F9") {
        e.preventDefault();
        triggerEvaluate(worksheet, true);
        return;
      }
      if (e.key === "Escape") {
        if (showCommandPalette) {
          setShowCommandPalette(false);
          return;
        }
        if (showUnitConverter) {
          setShowUnitConverter(false);
          return;
        }
        if (showDiff) {
          setShowDiff(false);
          setDiffUsesSnapshot(false);
          setDiffTabBaseline(null);
          return;
        }
        if (showDoctor) {
          setShowDoctor(false);
          setDoctorAutoVerify(false);
          return;
        }
        if (showAudit) {
          setShowAudit(false);
          return;
        }
        if (showCalculator) {
          setShowCalculator(false);
          return;
        }
        if (showHandbook) {
          setShowHandbook(false);
          return;
        }
        if (showMatrixEditor) {
          setShowMatrixEditor(false);
          return;
        }
        if (showSymbolsPalette) {
          setShowSymbolsPalette(false);
          return;
        }
        if (showFitsCalc) {
          setShowFitsCalc(false);
          return;
        }
        if (showMohrCircle) {
          setShowMohrCircle(false);
          return;
        }
        if (showSectionCalc) {
          setShowSectionCalc(false);
          return;
        }
        if (showBeamWizard) {
          setShowBeamWizard(false);
          return;
        }
        if (showJointWizard) {
          setShowJointWizard(false);
          return;
        }
        if (showGearWizard) {
          setShowGearWizard(false);
          return;
        }
        if (showSpringWizard) {
          setShowSpringWizard(false);
          return;
        }
        if (showPipeWizard) {
          setShowPipeWizard(false);
          return;
        }
        if (showBearingWizard) {
          setShowBearingWizard(false);
          return;
        }
        if (showQuickStart) {
          setShowQuickStart(false);
          return;
        }
        if (showSheetTests) {
          setShowSheetTests(false);
          return;
        }
        if (showQuickUnits) {
          setShowQuickUnits(false);
          return;
        }
        if (showBatch) {
          setShowBatch(false);
          return;
        }
        if (showHotkeys) {
          setShowHotkeys(false);
          return;
        }
        if (searchOpen) {
          setSearchOpen(false);
          setSearchQuery("");
          return;
        }
        if (showErrorsPanel) {
          setShowErrorsPanel(false);
          return;
        }
        if (showHistory) {
          setShowHistory(false);
          return;
        }
        if (showWizardsMenu) {
          setShowWizardsMenu(false);
          return;
        }
        setSelectedIds([]);
        setCursor(null);
        return;
      }
      if (ctrl && e.shiftKey && key === "t") {
        e.preventDefault();
        addRegion("text");
        return;
      }
      if (ctrl && !e.shiftKey && key === "m" && !inEditable) {
        e.preventDefault();
        setShowMatrixEditor(true);
        return;
      }
      if (ctrl && e.shiftKey && key === "m") {
        e.preventDefault();
        addRegion("math", "M := matrix([[1, 0], [0, 1]])");
        return;
      }
      if (ctrl && e.shiftKey && key === "p") {
        e.preventDefault();
        addRegion("program");
        return;
      }
      if (ctrl && e.shiftKey && key === "a") {
        e.preventDefault();
        addRegion("area");
        return;
      }
      if (ctrl && !e.shiftKey && key === "2" && !inEditable) {
        e.preventDefault();
        addRegion("plot");
        return;
      }

      if (!inEditable) {
        if (ctrl && key === "z") {
          e.preventDefault();
          if (e.shiftKey) handleRedo();
          else handleUndo();
        } else if (ctrl && key === "y") {
          e.preventDefault();
          handleRedo();
        } else if (ctrl && key === "c" && selectedIds.length > 0) {
          e.preventDefault();
          handleCopySelected(false);
        } else if (ctrl && key === "x" && selectedIds.length > 0) {
          e.preventDefault();
          handleCopySelected(true);
        } else if (ctrl && key === "v") {
          e.preventDefault();
          handlePasteBlocks();
        } else if (ctrl && key === "d" && selectedIds.length > 0) {
          e.preventDefault();
          handleDuplicateSelected();
        } else if ((e.key === "Delete" || e.key === "Backspace") && selectedIds.length > 0) {
          e.preventDefault();
          handleDeleteSelected();
        } else if (
          !ctrl &&
          !e.altKey &&
          !lockLayout &&
          selectedIds.length > 0 &&
          (e.key === "ArrowUp" ||
            e.key === "ArrowDown" ||
            e.key === "ArrowLeft" ||
            e.key === "ArrowRight")
        ) {
          e.preventDefault();
          const stepMm = e.shiftKey ? 1 : worksheet.page_settings.grid_step_mm || 5;
          if (e.key === "ArrowUp") handleNudgeSelected(0, -stepMm);
          else if (e.key === "ArrowDown") handleNudgeSelected(0, stepMm);
          else if (e.key === "ArrowLeft") handleNudgeSelected(-stepMm, 0);
          else if (e.key === "ArrowRight") handleNudgeSelected(stepMm, 0);
        } else if (!ctrl && !e.altKey && cursor) {
          if (e.key === '"') {
            e.preventDefault();
            handleCreateAt(cursor.page, cursor.x, cursor.y, "text", "");
          } else if (e.key.length === 1 && /[A-Za-zА-Яа-яЁё0-9_(]/.test(e.key)) {
            e.preventDefault();
            handleCreateAt(cursor.page, cursor.x, cursor.y, "math", e.key);
          }
        }
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [
    handleUndo,
    handleRedo,
    handleDuplicateRegion,
    handleDuplicateSelected,
    handleCopySelected,
    handlePasteBlocks,
    handleDeleteSelected,
    handleNudgeSelected,
    handleCreateAt,
    addRegion,
    triggerEvaluate,
    worksheet,
    selectedId,
    selectedIds,
    lockLayout,
    cursor,
    searchOpen,
    showErrorsPanel,
    showHotkeys,
    showHistory,
    showCommandPalette,
    showUnitConverter,
    showDiff,
    showDoctor,
    showAudit,
    showCalculator,
    showHandbook,
    showMatrixEditor,
    showSymbolsPalette,
    showFitsCalc,
    showMohrCircle,
    showSectionCalc,
    showBeamWizard,
    showJointWizard,
    showGearWizard,
    showSpringWizard,
    showPipeWizard,
    showBearingWizard,
    showQuickStart,
    showSheetTests,
    showQuickUnits,
    showBatch,
  ]);

  const handleInsertLatex = (snippet: string) => {
    const mf = activeMathFieldRef.current;
    if (mf) {
      mf.focus();
      mf.executeCommand(["insert", snippet]);
    }
  };

  const handleInsertMathSymbol = useCallback(
    (item: SymbolInsertItem) => {
      const mf = activeMathFieldRef.current;
      const focusedInsideMath =
        mf &&
        typeof document !== "undefined" &&
        (document.activeElement === mf || mf.contains(document.activeElement));

      if (focusedInsideMath && !item.isConst && mf) {
        mf.focus();
        mf.executeCommand(["insert", item.latex]);
        showToast(`Вставлено: ${item.label}`);
        return;
      }

      if (selectedId && !item.isConst) {
        const target = worksheet.regions.find((r) => r.id === selectedId);
        if (target && target.kind === "math") {
          const nextExpr = `${target.expression || ""}${item.expr}`;
          commitWorksheet((prev) => ({
            ...prev,
            regions: prev.regions.map((r) =>
              r.id === target.id ? { ...r, expression: nextExpr, latex: "" } : r
            ),
          }));
          showToast(`Вставлено: ${item.label}`);
          return;
        }
      }

      addRegion("math", item.isConst ? item.expr : item.label);
      showToast(`Вставлено: ${item.label}`);
    },
    [selectedId, worksheet.regions, commitWorksheet, addRegion, showToast]
  );

  const handleInsertQuickUnit = useCallback(
    (unit: string, mode: QuickUnitMode) => {
      if (mode === "output" && selectedId) {
        const target = worksheet.regions.find((r) => r.id === selectedId);
        if (target && target.kind === "math") {
          commitWorksheet((prev) => ({
            ...prev,
            regions: prev.regions.map((r) =>
              r.id === target.id ? { ...r, result_unit: unit } : r
            ),
          }));
          showToast(`Единица вывода: ${unit}`);
          return;
        }
      }

      const mf = activeMathFieldRef.current;
      const focusedInsideMath =
        mf &&
        typeof document !== "undefined" &&
        (document.activeElement === mf || mf.contains(document.activeElement));
      if (focusedInsideMath && mf) {
        mf.focus();
        mf.executeCommand(["insert", `\\,${unit}`]);
        showToast(`Вставлена единица: ${unit}`);
        return;
      }

      if (selectedId) {
        const target = worksheet.regions.find((r) => r.id === selectedId);
        if (target && target.kind === "math") {
          const nextExpr = `${(target.expression || "").trim()} ${unit}`.trim();
          commitWorksheet((prev) => ({
            ...prev,
            regions: prev.regions.map((r) =>
              r.id === target.id ? { ...r, expression: nextExpr, latex: "" } : r
            ),
          }));
          showToast(`Добавлена единица: ${unit}`);
          return;
        }
      }

      addRegion("math", `x := 1 ${unit}`);
      showToast(`Вставлена единица: ${unit}`);
    },
    [selectedId, worksheet.regions, commitWorksheet, addRegion, showToast]
  );

  const handleDownloadGallery = useCallback(async () => {
    setStatus("Генерация HTML-галереи расчётов...");
    try {
      await downloadGalleryHtml();
      setStatus("HTML-галерея расчётов скачана");
      showToast("Скачана галерея расчётов (HTML)");
    } catch (err) {
      setStatus(`Ошибка галереи: ${err instanceof Error ? err.message : String(err)}`);
    }
  }, [showToast]);

  const openWorksheetFile = useCallback(
    async (file: File) => {
      cancelPendingEval();
      setStatus(`Импорт ${file.name}...`);
      try {
        const lower = file.name.toLowerCase();
        if (lower.endsWith(".mcdx")) {
          const ws = await importMcdxFile(file);
          setPast((h) => [...h.slice(-49), worksheet]);
          setFuture([]);
          pendingImportReflowRef.current = 3;
          setWorksheet(ws);
          setSelectedIds([]);
          setStatus(`Импортирован ${file.name} (${ws.regions.length} блоков)`);
        } else if (lower.endsWith(".xmcd")) {
          const ws = await importXmcdFile(file);
          setPast((h) => [...h.slice(-49), worksheet]);
          setFuture([]);
          pendingImportReflowRef.current = 3;
          setWorksheet(ws);
          setSelectedIds([]);
          setStatus(`Импортирован Mathcad 15 ${file.name} (${ws.regions.length} блоков)`);
        } else if (lower.endsWith(".ipynb")) {
          const ws = await importIpynbFile(file);
          setPast((h) => [...h.slice(-49), worksheet]);
          setFuture([]);
          setWorksheet(ws);
          setSelectedIds([]);
          setStatus(`Импортирован Jupyter ${file.name} (${ws.regions.length} блоков)`);
        } else if (lower.endsWith(".sm")) {
          const ws = await importSmathFile(file);
          setPast((h) => [...h.slice(-49), worksheet]);
          setFuture([]);
          setWorksheet(ws);
          setSelectedIds([]);
          setStatus(`Импортирован SMath ${file.name} (${ws.regions.length} блоков)`);
        } else if (lower.endsWith(".m")) {
          const ws = await importMatlabFile(file);
          setPast((h) => [...h.slice(-49), worksheet]);
          setFuture([]);
          setWorksheet(ws);
          setSelectedIds([]);
          setStatus(`Импортирован MATLAB ${file.name} (${ws.regions.length} блоков)`);
        } else if (lower.endsWith(".xlsx")) {
          const ws = await importXlsxFile(file);
          setPast((h) => [...h.slice(-49), worksheet]);
          setFuture([]);
          setWorksheet(ws);
          setSelectedIds([]);
          setStatus(`Импортирован Excel ${file.name} (${ws.regions.length} блоков)`);
        } else if (lower.endsWith(".csv") || lower.endsWith(".tsv")) {
          const ws = await importCsvFile(file);
          setPast((h) => [...h.slice(-49), worksheet]);
          setFuture([]);
          setWorksheet(ws);
          setSelectedIds([]);
          setStatus(`Импортирован CSV ${file.name} (${ws.regions.length} блоков)`);
        } else {
          const txt = await file.text();
          const parsed = JSON.parse(txt) as Worksheet;
          const evaluated = await evaluateWorksheet(parsed);
          setPast((h) => [...h.slice(-49), worksheet]);
          setFuture([]);
          setWorksheet(evaluated);
          setSelectedIds([]);
          setStatus(`Открыт ${file.name} (${evaluated.regions.length} блоков)`);
        }
      } catch (err) {
        setStatus(`Ошибка импорта: ${err instanceof Error ? err.message : String(err)}`);
      }
    },
    [worksheet]
  );

  const handleFileOpen = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    await openWorksheetFile(file);
    e.target.value = "";
  };

  const handleAppDragEnter = (e: React.DragEvent<HTMLDivElement>) => {
    if (!Array.from(e.dataTransfer.types || []).includes("Files")) return;
    dragDepthRef.current += 1;
    setFileDragActive(true);
  };

  const handleAppDragOver = (e: React.DragEvent<HTMLDivElement>) => {
    if (!Array.from(e.dataTransfer.types || []).includes("Files")) return;
    e.preventDefault();
  };

  const handleAppDragLeave = (e: React.DragEvent<HTMLDivElement>) => {
    if (!Array.from(e.dataTransfer.types || []).includes("Files")) return;
    dragDepthRef.current = Math.max(0, dragDepthRef.current - 1);
    if (dragDepthRef.current === 0) {
      setFileDragActive(false);
    }
  };

  const handleAppDrop = async (e: React.DragEvent<HTMLDivElement>) => {
    dragDepthRef.current = 0;
    setFileDragActive(false);
    const file = e.dataTransfer.files?.[0];
    if (!file || e.defaultPrevented) return;
    const lower = file.name.toLowerCase();
    // Intercept worksheet & data files (.mcdx / .omath.json / .json / .ipynb / .sm / .m / .csv / .tsv)
    if (
      lower.endsWith(".mcdx") ||
      lower.endsWith(".xmcd") ||
      lower.endsWith(".omath.json") ||
      lower.endsWith(".json") ||
      lower.endsWith(".ipynb") ||
      lower.endsWith(".sm") ||
      lower.endsWith(".m") ||
      lower.endsWith(".csv") ||
      lower.endsWith(".tsv")
    ) {
      e.preventDefault();
      await openWorksheetFile(file);
    }
  };

  const clearAutosave = () => {
    isDirtyRef.current = false;
    setRecoveryBanner(null);
    try {
      window.localStorage.removeItem("openmath.autosave.v1");
      window.localStorage.removeItem("openmath_autosave_v1");
    } catch {
      // ignore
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
    clearAutosave();
  };

  const handleExportFormat = async (fmt: ExportFormat) => {
    setStatus(`Экспорт .${fmt}...`);
    try {
      await downloadExport(worksheet, fmt);
      if (fmt === "mcdx") clearAutosave();
      setStatus(`Экспортирован .${fmt}`);
    } catch (err) {
      setStatus(`Ошибка экспорта: ${err instanceof Error ? err.message : String(err)}`);
    }
  };

  const handleExportIpynb = useCallback(async () => {
    setStatus("Экспорт .ipynb...");
    try {
      await downloadIpynb(worksheet);
      setStatus("Экспортирован .ipynb");
      showToast("Скачан Jupyter Notebook (.ipynb)");
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      setStatus(`Экспорт .ipynb: ${msg}`);
      showToast(msg);
    }
  }, [worksheet, showToast]);

  const handleExportLatexProfile = useCallback(
    async (tpl: "gost" | "ieee") => {
      setStatus(`Экспорт LaTeX (${tpl.toUpperCase()})...`);
      try {
        await downloadLatexTemplate(worksheet, tpl);
        setStatus(`Экспортирован LaTeX (${tpl.toUpperCase()})`);
        showToast(`Скачан LaTeX (${tpl.toUpperCase()})`);
      } catch (err) {
        setStatus(`Ошибка экспорта LaTeX: ${err instanceof Error ? err.message : String(err)}`);
      }
    },
    [worksheet, showToast]
  );

  const handleExportBomDocx = useCallback(async () => {
    setStatus("Экспорт BOM (.docx)...");
    try {
      await downloadBomDocx(worksheet);
      setStatus("Экспортирована спецификация BOM (.docx)");
      showToast("Скачана спецификация BOM (Word .docx)");
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      setStatus(`Экспорт BOM (.docx): ${msg}`);
      showToast(msg);
    }
  }, [worksheet, showToast]);

  const handleExportSignedPdf = useCallback(async () => {
    setStatus("Экспорт PDF со штампом SHA-256...");
    try {
      await downloadSignedPdf(worksheet);
      setStatus("Экспортирован PDF со штампом SHA-256");
      showToast("Скачан PDF со штампом подлинности SHA-256");
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      setStatus(`Экспорт PDF SHA-256: ${msg}`);
      showToast(msg);
    }
  }, [worksheet, showToast]);

  const updatePageSettings = (patch: Partial<Worksheet["page_settings"]>, recalc = false) => {
    setWorksheet((prev) => {
      const rawNext: Worksheet = {
        ...prev,
        page_settings: { ...prev.page_settings, ...patch },
      };
      const next = patch.gost_frame === true ? enforceGostLayout(rawNext) : rawNext;
      if (recalc) triggerEvaluate(next);
      return next;
    });
  };

  const updateGostStamp = (patch: Partial<Worksheet["page_settings"]["gost_stamp"]>) => {
    setWorksheet((prev) => ({
      ...prev,
      page_settings: {
        ...prev.page_settings,
        gost_stamp: { ...prev.page_settings.gost_stamp, ...patch },
      },
    }));
  };

  const handleToggleSlider = useCallback((id: string) => {
    setSliderRegionIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }, []);

  const handleContextInsertAt = useCallback(
    (page: number, xMm: number, yMm: number, kind: ContextInsertKind) => {
      const baseKind: RegionKind = kind === "polar" ? "plot" : kind;
      let reg: Region = {
        ...makeBlankRegion(baseKind, yMm, page),
        x: xMm,
        y: yMm,
        page,
      };
      if (kind === "polar") {
        reg = {
          ...reg,
          plot_type: "polar",
          plot_title: "Полярная диаграмма r(θ)",
          plot_exprs: ["1 + 0.5 * cos(3 * theta)"],
          plot_var: "theta",
          x_min: "0",
          x_max: "2*pi",
          y_label: "r",
          samples: 180,
        };
      }
      commitWorksheet((prev) => ({
        ...prev,
        regions: [...prev.regions, reg],
      }));
      setSelectedIds([reg.id]);
      setCursor(null);
      if (kind === "math") {
        setAutoFocusId(reg.id);
      }
    },
    [commitWorksheet]
  );

  const copyTextReliable = useCallback((text: string) => {
    if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
      void navigator.clipboard.writeText(text).catch(() => {});
      return;
    }
    try {
      const ta = document.createElement("textarea");
      ta.value = text;
      ta.style.position = "fixed";
      ta.style.opacity = "0";
      document.body.appendChild(ta);
      ta.select();
      document.execCommand("copy");
      document.body.removeChild(ta);
    } catch {
      // ignore clipboard restriction in headless context
    }
  }, []);

  const handleCopyLatex = useCallback(
    (region: Region) => {
      const tex = region.latex || region.expression || "";
      if (!tex) return;
      copyTextReliable(tex);
      setStatus("Скопировано как LaTeX");
      showToast(`Скопировано как LaTeX: ${tex.slice(0, 48)}`);
    },
    [copyTextReliable, showToast]
  );

  const handleCopyValue = useCallback(
    (region: Region) => {
      const valText = region.result?.display_value
        ? `${region.result.display_value}${region.result.unit ? ` ${region.result.unit}` : ""}`
        : region.expression || "";
      if (!valText) return;
      copyTextReliable(valText);
      setStatus(`Скопировано значение: ${valText}`);
      showToast(`Скопировано значение: ${valText.slice(0, 48)}`);
    },
    [copyTextReliable, showToast]
  );

  const handleToggleSubstitution = useCallback(
    (region: Region) => {
      handleUpdateRegion({ ...region, show_substitution: !region.show_substitution }, true);
    },
    [handleUpdateRegion]
  );

  const selectedRegions = useMemo(
    () => worksheet.regions.filter((r) => selectedIds.includes(r.id)),
    [worksheet.regions, selectedIds]
  );

  const handleInsertSnippet = useCallback(
    (snippet: SnippetItem) => {
      const targetPage = Math.max(1, ...worksheet.regions.map((r) => r.page || 1));
      const samePage = worksheet.regions.filter((r) => (r.page || 1) === targetPage);
      const maxBottom = samePage.length
        ? Math.max(...samePage.map((r) => r.y + estimateRegionHeightMm(r)))
        : 18;
      const baseX = worksheet.page_settings.gost_frame ? 25 : 20;
      const snippetH =
        Math.max(...snippet.blocks.map((b) => b.dy), 0) + 25;
      const needsNextPage = maxBottom + snippetH > 260;
      const insPage = needsNextPage ? targetPage + 1 : targetPage;
      const baseY = needsNextPage ? 20 : Math.ceil((maxBottom + 6) / 5) * 5;
      const now = Date.now().toString(36);
      const created: Region[] = snippet.blocks.map((b, idx) => ({
        ...makeBlankRegion(b.region.kind, baseY + b.dy, insPage),
        ...b.region,
        id: `sn_${now}_${idx}_${Math.random().toString(36).slice(2, 5)}`,
        page: insPage,
        x: Math.min(175, Math.max(10, baseX + b.dx)),
        y: Math.min(265, Math.max(10, baseY + b.dy)),
        result: null,
      }));
      if (insPage > minPages) setMinPages(insPage);
      commitWorksheet((prev) => ({
        ...prev,
        regions: [...prev.regions, ...created],
      }));
      setSelectedIds(created.map((c) => c.id));
      setStatus(`Вставлен сниппет: ${snippet.name}`);
    },
    [worksheet.regions, worksheet.page_settings.gost_frame, minPages, commitWorksheet]
  );

  const hasSignoff = Boolean(worksheet.metadata && worksheet.metadata.signoff);

  const ps = worksheet.page_settings;
  const groupedExamples = useMemo(() => {
    const map = new Map<string, { id: string; label: string; items: ExampleMeta[] }>();
    for (const gid of EXAMPLE_GROUP_ORDER) {
      map.set(gid, { id: gid, label: t(EXAMPLE_GROUP_I18N[gid]), items: [] });
    }
    for (const ex of examples) {
      const gid = classifyExampleGroup(ex);
      map.get(gid)!.items.push(ex);
    }
    return EXAMPLE_GROUP_ORDER.map((gid) => map.get(gid)!).filter((g) => g.items.length > 0);
  }, [examples, t]);
  const totalVarsCount = useMemo(
    () => extractWorksheetVariables(worksheet.regions).length,
    [worksheet.regions]
  );

  const totalPages = useMemo(
    () => Math.max(minPages, 1, ...worksheet.regions.map((r) => r.page || 1)),
    [minPages, worksheet.regions]
  );

  useEffect(() => {
    setCurrentPage((p) => Math.min(Math.max(1, p), totalPages));
  }, [totalPages]);

  const scrollToPage = useCallback(
    (pageNum: number) => {
      const clamped = Math.min(Math.max(1, pageNum), totalPages);
      setCurrentPage(clamped);
      const el = document.querySelector(`.om-page[data-page-num="${clamped}"]`);
      if (el) {
        el.scrollIntoView({ behavior: "smooth", block: "start" });
      }
    },
    [totalPages]
  );

  const handleInsertTornadoPlot = useCallback(
    (payload: { targetName: string; unit: string; deltaPct: number; items: TornadoItem[] }) => {
      const targetPage = Math.max(1, ...worksheet.regions.map((r) => r.page || 1));
      const samePage = worksheet.regions.filter((r) => (r.page || 1) === targetPage);
      const maxBottom = samePage.length
        ? Math.max(...samePage.map((r) => r.y + estimateRegionHeightMm(r)))
        : 18;
      const needsNextPage = maxBottom + 86 > 265;
      const insPage = needsNextPage ? targetPage + 1 : targetPage;
      const baseY = needsNextPage ? 20 : Math.ceil((maxBottom + 6) / 5) * 5;
      const matrixLiteral = JSON.stringify(
        payload.items.map((it) => [
          it.label,
          Number(it.low.toPrecision(5)),
          Number(it.high.toPrecision(5)),
          Number(it.swing.toPrecision(5)),
          Number(it.impactPct.toFixed(1)),
        ])
      );
      const reg: Region = {
        ...makeBlankRegion("plot", baseY, insPage),
        plot_type: "tornado",
        plot_title: `Торнадо чувствительности: ${payload.targetName} (±${payload.deltaPct}%)`,
        plot_exprs: [matrixLiteral],
        x_label: payload.unit ? `${payload.targetName} [${payload.unit}]` : payload.targetName,
        y_label: "",
      };
      if (insPage > minPages) setMinPages(insPage);
      commitWorksheet((prev) => ({
        ...prev,
        regions: [...prev.regions, reg],
      }));
      setSelectedIds([reg.id]);
      setCurrentPage(insPage);
      setStatus(`Вставлен график Торнадо (${payload.targetName})`);
    },
    [worksheet.regions, minPages, commitWorksheet]
  );

  const handleInsertConvertedUnit = useCallback(
    (expr: string, resultUnit: string) => {
      const targetPage = Math.max(1, ...worksheet.regions.map((r) => r.page || 1));
      const samePage = worksheet.regions.filter((r) => (r.page || 1) === targetPage);
      const maxBottom = samePage.length
        ? Math.max(...samePage.map((r) => r.y + estimateRegionHeightMm(r)))
        : 18;
      const needsNextPage = maxBottom + 20 > 265;
      const insPage = needsNextPage ? targetPage + 1 : targetPage;
      const baseY = needsNextPage ? 20 : Math.ceil((maxBottom + 6) / 5) * 5;
      const reg: Region = {
        ...makeBlankRegion("math", baseY, insPage, expr),
        operator: "define_eval",
        result_unit: resultUnit,
      };
      if (insPage > minPages) setMinPages(insPage);
      commitWorksheet((prev) => ({
        ...prev,
        regions: [...prev.regions, reg],
      }));
      setSelectedIds([reg.id]);
      setCurrentPage(insPage);
      setStatus(`Вставлен перевод единиц (${resultUnit})`);
    },
    [worksheet.regions, minPages, commitWorksheet]
  );

  const handleLoadExampleById = useCallback(
    async (exampleId: string) => {
      if (!exampleId) return;
      cancelPendingEval();
      setStatus("Загрузка примера...");
      const ws = enforceGostLayout(await loadExample(exampleId));
      cancelPendingEval();
      setPast((h) => [...h.slice(-49), worksheet]);
      setWorksheet(ws);
      setSelectedIds([]);
      setCurrentPage(1);
      setStatus("Готов");
    },
    [worksheet, cancelPendingEval]
  );

  const handleOpenExampleInNewTab = useCallback(
    async (exampleId: string) => {
      if (!exampleId) return;
      cancelPendingEval();
      setStatus("Загрузка примера...");
      const ws = enforceGostLayout(await loadExample(exampleId));
      cancelPendingEval();
      const num = tabSeqRef.current++;
      const newId = `tab_${num}`;
      const newTab: SheetTabState = {
        id: newId,
        worksheet: ws,
        past: [],
        future: [],
        zoom: 1.0,
        minPages: 1,
        currentPage: 1,
        dirty: false,
      };
      setSheetTabs((prev) => {
        const snap = prev.map((tab) =>
          tab.id === activeSheetTabId
            ? {
                ...tab,
                worksheet,
                past,
                future,
                zoom,
                minPages,
                currentPage,
                dirty: past.length > 0,
              }
            : tab
        );
        return [...snap, newTab];
      });
      setActiveSheetTabId(newId);
      setWorksheet(ws);
      setPast([]);
      setFuture([]);
      setZoom(1.0);
      setMinPages(1);
      setCurrentPage(1);
      setSelectedIds([]);
      setCursor(null);
      setStatus("Готов");
      showToast(`Открыто в новой вкладке: ${ws.title}`);
    },
    [
      cancelPendingEval,
      activeSheetTabId,
      worksheet,
      past,
      future,
      zoom,
      minPages,
      currentPage,
      showToast,
    ]
  );

  const handleTakeSnapshot = useCallback(() => {
    const clone = JSON.parse(JSON.stringify(worksheet)) as Worksheet;
    const savedAt = new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
    setSnapshotBaseline({ worksheet: clone, savedAt });
    setStatus(`Снимок зафиксирован (${savedAt})`);
  }, [worksheet]);

  const handleOpenSnapshotDiff = useCallback(() => {
    if (!snapshotBaseline) return;
    setDiffUsesSnapshot(true);
    setShowDiff(true);
  }, [snapshotBaseline]);

  const snapshotCurrentTab = useCallback(
    (tabs: SheetTabState[]): SheetTabState[] =>
      tabs.map((tab) =>
        tab.id === activeSheetTabId
          ? {
              ...tab,
              worksheet,
              past,
              future,
              zoom,
              minPages,
              currentPage,
              dirty: past.length > 0,
            }
          : tab
      ),
    [activeSheetTabId, worksheet, past, future, zoom, minPages, currentPage]
  );

  const handleSelectSheetTab = useCallback(
    (targetId: string) => {
      if (targetId === activeSheetTabId) return;
      cancelPendingEval();
      const updated = snapshotCurrentTab(sheetTabs);
      const target = updated.find((tab) => tab.id === targetId);
      if (!target) return;
      setSheetTabs(updated);
      setActiveSheetTabId(targetId);
      setWorksheet(target.worksheet);
      setPast(target.past);
      setFuture(target.future);
      setZoom(target.zoom);
      setMinPages(target.minPages);
      setCurrentPage(target.currentPage);
      setSelectedIds([]);
      setCursor(null);
      setStatus("Готов");
    },
    [activeSheetTabId, cancelPendingEval, snapshotCurrentTab, sheetTabs]
  );

  const handleNewSheetTab = useCallback(() => {
    cancelPendingEval();
    const num = tabSeqRef.current++;
    const newId = `tab_${num}`;
    const starter = makeBlankRegion("math", 25, 1);
    starter.result = {
      ok: true,
      value: 10,
      display_value: "10",
      unit: "mm",
      latex: "10\\,\\mathrm{mm}",
      substitution_latex: "",
      symbolic_latex: "",
    };
    const newWs: Worksheet = {
      ...FALLBACK_WORKSHEET,
      title: `Новый расчёт #${num}`,
      page_settings: {
        ...FALLBACK_WORKSHEET.page_settings,
        gost_stamp: { ...FALLBACK_WORKSHEET.page_settings.gost_stamp },
      },
      regions: [starter],
      metadata: {},
    };
    const newTab: SheetTabState = {
      id: newId,
      worksheet: newWs,
      past: [],
      future: [],
      zoom: 1.0,
      minPages: 1,
      currentPage: 1,
      dirty: false,
    };
    const updated = [...snapshotCurrentTab(sheetTabs), newTab];
    setSheetTabs(updated);
    setActiveSheetTabId(newId);
    setWorksheet(newWs);
    setPast([]);
    setFuture([]);
    setZoom(1.0);
    setMinPages(1);
    setCurrentPage(1);
    setSelectedIds([]);
    setCursor(null);
    setStatus("Готов");
  }, [cancelPendingEval, snapshotCurrentTab, sheetTabs]);

  const handleDuplicateSheetTab = useCallback(
    (srcId: string) => {
      cancelPendingEval();
      const updated = snapshotCurrentTab(sheetTabs);
      const src = updated.find((tab) => tab.id === srcId);
      if (!src) return;
      const num = tabSeqRef.current++;
      const newId = `tab_${num}`;
      const clonedWs = JSON.parse(JSON.stringify(src.worksheet)) as Worksheet;
      clonedWs.title = `${clonedWs.title || "Расчёт"} (копия)`;
      const newTab: SheetTabState = {
        id: newId,
        worksheet: clonedWs,
        past: [],
        future: [],
        zoom: src.zoom,
        minPages: src.minPages,
        currentPage: src.currentPage,
        dirty: false,
      };
      setSheetTabs([...updated, newTab]);
      setActiveSheetTabId(newId);
      setWorksheet(clonedWs);
      setPast([]);
      setFuture([]);
      setZoom(newTab.zoom);
      setMinPages(newTab.minPages);
      setCurrentPage(newTab.currentPage);
      setSelectedIds([]);
      setCursor(null);
      setStatus(`Вкладка продублирована`);
    },
    [cancelPendingEval, snapshotCurrentTab, sheetTabs]
  );

  const handleCloseSheetTab = useCallback(
    (closeId: string) => {
      if (sheetTabs.length <= 1) return;
      const updated = snapshotCurrentTab(sheetTabs);
      const idx = updated.findIndex((tab) => tab.id === closeId);
      if (idx < 0) return;
      const remaining = updated.filter((tab) => tab.id !== closeId);
      if (closeId !== activeSheetTabId) {
        setSheetTabs(remaining);
        return;
      }
      cancelPendingEval();
      const nextTab = remaining[Math.max(0, idx - 1)];
      setSheetTabs(remaining);
      setActiveSheetTabId(nextTab.id);
      setWorksheet(nextTab.worksheet);
      setPast(nextTab.past);
      setFuture(nextTab.future);
      setZoom(nextTab.zoom);
      setMinPages(nextTab.minPages);
      setCurrentPage(nextTab.currentPage);
      setSelectedIds([]);
      setCursor(null);
    },
    [sheetTabs, snapshotCurrentTab, activeSheetTabId, cancelPendingEval]
  );

  const sheetTabMetas = useMemo(
    () =>
      sheetTabs.map((tab) =>
        tab.id === activeSheetTabId
          ? { id: tab.id, title: worksheet.title || t("tabs.untitled"), dirty: past.length > 0 }
          : { id: tab.id, title: tab.worksheet.title || t("tabs.untitled"), dirty: tab.dirty }
      ),
    [sheetTabs, activeSheetTabId, worksheet.title, past.length, t]
  );

  const otherOpenTabs = useMemo(
    () =>
      sheetTabs
        .filter((tab) => tab.id !== activeSheetTabId)
        .map((tab) => ({
          id: tab.id,
          title: tab.worksheet.title || t("tabs.untitled"),
          worksheet: tab.worksheet,
        })),
    [sheetTabs, activeSheetTabId, t]
  );

  const handleCompareOpenTabs = useCallback(() => {
    if (otherOpenTabs.length === 0) return;
    const base = otherOpenTabs[0];
    setDiffUsesSnapshot(false);
    setDiffTabBaseline({
      worksheet: base.worksheet,
      label: `Вкладка: ${base.title}`,
    });
    setShowDiff(true);
  }, [otherOpenTabs]);

  const commandActions = useMemo<CommandActionItem[]>(
    () => [
      {
        id: "new_sheet",
        labelRu: "Новый расчёт (мастер ГОСТ-шаблонов)",
        labelEn: "New Sheet Wizard (GOST Templates)",
        keywords: "new sheet template wizard новый шаблон",
        run: () => setShowNewSheet(true),
      },
      {
        id: "new_tab",
        labelRu: "Новая вкладка расчёта (Multi-Tab)",
        labelEn: "New Calculation Tab (Multi-Tab)",
        keywords: "new tab sheet workspace новая вкладка мультитаб",
        run: handleNewSheetTab,
      },
      {
        id: "compare_tabs",
        labelRu: "Сравнить две открытые вкладки (Semantic Diff)",
        labelEn: "Compare Two Open Tabs (Semantic Diff)",
        keywords: "compare tabs diff multi-tab сравнить вкладки ревизии",
        run: () => {
          if (otherOpenTabs.length > 0) handleCompareOpenTabs();
          else setShowDiff(true);
        },
      },
      {
        id: "handbook_modal",
        labelRu: "Инженерный справочник функций (ГОСТ / СП / МКЭ / ОДУ)...",
        labelEn: "Engineering Function Handbook...",
        keywords: "handbook functions reference gost fem ode справочник функции каталог",
        run: () => setShowHandbook(true),
      },
      {
        id: "insert_matrix",
        labelRu: "Вставить матрицу / вектор (визуальный конструктор M × N)...",
        labelEn: "Insert Matrix / Vector (Visual Builder M × N)...",
        keywords: "matrix vector insert grid tsv матрица вектор вставить конструктор",
        run: () => setShowMatrixEditor(true),
      },
      {
        id: "symbols_palette",
        labelRu: "Палитра греческих букв, операторов и констант (Символы)",
        labelEn: "Greek Letters, Operators & Constants Palette",
        keywords: "symbols greek sigma alpha operators constants символы греческие операторы константы",
        run: () => setShowSymbolsPalette((v) => !v),
      },
      {
        id: "quick_units",
        labelRu: "Быстрая палитра вставки единиц измерения (Вставить ед.)",
        labelEn: "Quick Engineering Units Picker",
        keywords: "units insert mpa kpa mm kn единицы вставить палитра",
        run: () => setShowQuickUnits((v) => !v),
      },
      {
        id: "iso286_fits",
        labelRu: "Посадки и допуски ГОСТ 25346 / ISO 286 (схема полей)...",
        labelEn: "ISO 286 / GOST 25346 Limits & Fits Calculator...",
        keywords: "iso286 gost 25346 fits tolerance h7 g6 посадки допуски зазор натяг",
        run: () => setShowFitsCalc(true),
      },
      {
        id: "mohr_circle",
        labelRu: "Круг Мора (2D напряжённое состояние, σ₁/σ₂/τ_max/Мизес)...",
        labelEn: "Mohr's Circle (2D Plane Stress, σ₁/σ₂/τ_max/von Mises)...",
        keywords: "mohr circle stress tensor principal von mises круг мора напряжения мизес",
        run: () => setShowMohrCircle(true),
      },
      {
        id: "section_calc",
        labelRu: "Калькулятор геометрических характеристик сечений (Сечения)...",
        labelEn: "Cross-Section Properties Calculator (I-Beam / Channel / Pipe / RHS)...",
        keywords: "section ibeam channel pipe box rhs ix wx сечение двутавр швеллер труба гсп момент инерции",
        run: () => setShowSectionCalc(true),
      },
      {
        id: "beam_wizard",
        labelRu: "Калькулятор балки и эпюр Q / M / w (Балка)...",
        labelEn: "Beam Calculator & Q / M / w Diagrams Wizard...",
        keywords: "beam q m w bending moment shear deflection cantilever балка эпюра момент прогиб консоль",
        run: () => setShowBeamWizard(true),
      },
      {
        id: "joint_wizard",
        labelRu: "Калькулятор болтовых и сварных соединений СП 16 (Узлы)...",
        labelEn: "Bolted & Welded Steel Joints Calculator (SP 16)...",
        keywords: "joint bolts weld fillet sp16 узлы болты стык сварной шов катет сп16",
        run: () => setShowJointWizard(true),
      },
      {
        id: "gear_wizard",
        labelRu: "Калькулятор зубчатой передачи ГОСТ 21354 (Передача)...",
        labelEn: "Gear Pair Calculator (GOST 21354)...",
        keywords: "gear pinion wheel gost 21354 module teeth передача шестерня колесо модуль зубья редуктор",
        run: () => setShowGearWizard(true),
      },
      {
        id: "spring_wizard",
        labelRu: "Калькулятор пружины сжатия ГОСТ 13765 (Пружина)...",
        labelEn: "Compression Spring Calculator (GOST 13765)...",
        keywords: "spring coil helical gost 13765 stiffness wahl пружина витки сжатие жесткость валь",
        run: () => setShowSpringWizard(true),
      },
      {
        id: "pipe_wizard",
        labelRu: "Калькулятор трубопровода (Дарси–Вейсбах, Труба)...",
        labelEn: "Pipe Flow Hydraulics Calculator (Darcy-Weisbach)...",
        keywords: "pipe flow darcy weisbach reynolds pressure drop head loss труба гидравлика дарси напор давление",
        run: () => setShowPipeWizard(true),
      },
      {
        id: "bearing_wizard",
        labelRu: "Калькулятор подшипников ГОСТ 8338 / ISO 281 (Подшипник)...",
        labelEn: "Rolling Bearing Life Calculator (GOST 8338 / ISO 281)...",
        keywords: "bearing iso 281 gost 8338 l10 life radial axial подшипник ресурс шариковый гост",
        run: () => setShowBearingWizard(true),
      },
      {
        id: "quick_start_hub",
        labelRu: "Центр инструментов и быстрого старта (Обзор)...",
        labelEn: "Quick Start & Engineering Tools Hub...",
        keywords: "quick start hub overview tools wizards обзор центр инструментов старт мастера",
        run: () => setShowQuickStart(true),
      },
      {
        id: "import_csv",
        labelRu: "Импорт экспериментальных данных CSV / TSV (.csv / .tsv)...",
        labelEn: "Import Experimental CSV / TSV Data (.csv / .tsv)...",
        keywords: "import csv tsv sensor data table plot импорт таблица датчики",
        run: () => fileInputRef.current?.click(),
      },
      {
        id: "examples_gallery",
        labelRu: "Галерея инженерных примеров (поиск и отрасли)...",
        labelEn: "Engineering Examples Gallery (Search & Domains)...",
        keywords: "examples gallery catalog templates примеры галерея каталог отрасли",
        run: () => setShowExamplesGallery(true),
      },
      {
        id: "gallery_html",
        labelRu: "Галерея расчётов (автономный HTML-каталог)...",
        labelEn: "Calculation Gallery (Offline HTML Portal)...",
        keywords: "gallery html portal catalog галерея каталог портал",
        run: () => void handleDownloadGallery(),
      },
      {
        id: "import_xlsx",
        labelRu: "Импорт расчёта из Excel (.xlsx) / .mcdx / .sm / .m...",
        labelEn: "Import Calculation from Excel (.xlsx) / .mcdx / .sm / .m...",
        keywords: "import excel xlsx mcdx smath matlab импорт эксель",
        run: () => fileInputRef.current?.click(),
      },
      {
        id: "unit_converter",
        labelRu: "Конвертер инженерных единиц (СИ / ГОСТ / USCS)",
        labelEn: "Engineering Unit Converter (SI / GOST / USCS)",
        keywords: "units convert mpa ksi degc единицы перевод конвертер",
        run: () => setShowUnitConverter(true),
      },
      {
        id: "design_checks",
        labelRu: "Открыть панель нормативных проверок (Checks)",
        labelEn: "Toggle Design Checks Drawer",
        keywords: "checks pass fail utilization проверки запас",
        run: () => {
          setShowChecks((v) => !v);
          setShowVariables(false);
          setShowOutline(false);
          setSplitPdf(false);
        },
      },
      {
        id: "document_outline",
        labelRu: "Открыть структуру и оглавление листа (Outline)",
        labelEn: "Toggle Document Outline Drawer",
        keywords: "outline toc structure sections areas структура оглавление дерево",
        run: () => {
          setShowOutline((v) => !v);
          setShowVariables(false);
          setShowChecks(false);
          setSplitPdf(false);
        },
      },
      {
        id: "search_replace",
        labelRu: "Поиск и замена по листу (Ctrl+H)",
        labelEn: "Search & Replace in Sheet (Ctrl+H)",
        keywords: "search replace find ctrl+h ctrl+f поиск замена",
        shortcut: "Ctrl+H",
        run: () => {
          setSearchOpen(true);
          setSearchReplaceOpen(true);
          setSearchReplaceNote(null);
          window.setTimeout(() => searchInputRef.current?.focus(), 20);
        },
      },
      {
        id: "sensitivity_tornado",
        labelRu: "Анализ чувствительности и допусков (Торнадо / Риск)",
        labelEn: "Sensitivity & Tolerance Explorer (Tornado / Risk)",
        keywords: "tornado risk sensitivity tolerance торнадо риск допуск",
        run: () => setShowSensitivity(true),
      },
      {
        id: "lint_sheet",
        labelRu: "Запустить инженерный линтер листа (Lint)",
        labelEn: "Run Engineering Sheet Linter",
        keywords: "lint check errors warnings линтер проверка",
        run: () => void handleRunLint(),
      },
      {
        id: "quality_audit",
        labelRu: "Экспертиза качества расчёта (Оценка A/B/C/D и 0–100)",
        labelEn: "Calculation Quality Audit (Grade A/B/C/D & Score 0–100)",
        keywords: "audit quality grade score экспертиза оценка аудит качество",
        run: () => setShowAudit(true),
      },
      {
        id: "sheet_tests",
        labelRu: "Автотесты расчёта (.omath.test.json / CI-регрессии)...",
        labelEn: "Sheet Regression Tests (.omath.test.json / CI)...",
        keywords: "test regression junit omath.test.json автотесты регрессия эталоны",
        run: () => setShowSheetTests(true),
      },
      {
        id: "export_pdf",
        labelRu: "Экспорт расчёта в PDF (A4 / ГОСТ)",
        labelEn: "Export Worksheet to PDF (A4 / GOST)",
        keywords: "export pdf print экспорт пдф",
        run: () => void handleExportFormat("pdf"),
      },
      {
        id: "export_docx",
        labelRu: "Экспорт расчёта в Word DOCX (нативный OMML)",
        labelEn: "Export Worksheet to Word DOCX (Native OMML)",
        keywords: "export docx word omml экспорт ворд",
        run: () => void handleExportFormat("docx"),
      },
      {
        id: "export_xlsx",
        labelRu: "Экспорт расчёта в Excel (.xlsx)",
        labelEn: "Export Worksheet to Excel (.xlsx)",
        keywords: "export xlsx excel spreadsheet экспорт эксель",
        run: () => void handleExportFormat("xlsx"),
      },
      {
        id: "export_html",
        labelRu: "Экспорт расчёта в HTML",
        labelEn: "Export Worksheet to HTML",
        keywords: "export html web экспорт",
        run: () => void handleExportFormat("html"),
      },
      {
        id: "export_latex",
        labelRu: "Экспорт расчёта в LaTeX (.tex)",
        labelEn: "Export Worksheet to LaTeX (.tex)",
        keywords: "export latex tex экспорт",
        run: () => void handleExportFormat("latex"),
      },
      {
        id: "export_latex_gost",
        labelRu: "Экспорт расчёта в LaTeX ГОСТ (.tex)",
        labelEn: "Export Worksheet to LaTeX GOST (.tex)",
        keywords: "export latex gost tex экспорт гост",
        run: () => void handleExportLatexProfile("gost"),
      },
      {
        id: "export_latex_ieee",
        labelRu: "Экспорт расчёта в LaTeX IEEE (.tex)",
        labelEn: "Export Worksheet to LaTeX IEEE (.tex)",
        keywords: "export latex ieee tex экспорт статья",
        run: () => void handleExportLatexProfile("ieee"),
      },
      {
        id: "export_python",
        labelRu: "Экспорт расчёта в Python-скрипт (.py)",
        labelEn: "Export Worksheet to Python Script (.py)",
        keywords: "export python py script код экспорт",
        run: () => void handleExportFormat("python"),
      },
      {
        id: "export_matlab",
        labelRu: "Экспорт расчёта в MATLAB / Octave (.m)",
        labelEn: "Export Worksheet to MATLAB / Octave (.m)",
        keywords: "export matlab octave m script код экспорт",
        run: () => void handleExportFormat("matlab"),
      },
      {
        id: "export_ipynb",
        labelRu: "Экспорт расчёта в Jupyter Notebook (.ipynb)",
        labelEn: "Export Worksheet to Jupyter Notebook (.ipynb)",
        keywords: "export jupyter notebook ipynb python код экспорт",
        run: () => void handleExportIpynb(),
      },
      {
        id: "export_bom",
        labelRu: "Экспорт спецификации материалов BOM (XLSX)",
        labelEn: "Export Bill of Materials / BOM (XLSX)",
        keywords: "bom specification xlsx спецификация ведомость материалов",
        run: () => void handleExportFormat("bom"),
      },
      {
        id: "export_bom_docx",
        labelRu: "Экспорт спецификации материалов BOM (Word .docx)",
        labelEn: "Export Bill of Materials / BOM (Word .docx)",
        keywords: "bom specification docx word спецификация ведомость материалов гост",
        run: () => void handleExportBomDocx(),
      },
      {
        id: "export_signed_pdf",
        labelRu: "Экспорт PDF со штампом SHA-256 (.pdf)",
        labelEn: "Export Signed PDF with SHA-256 Stamp (.pdf)",
        keywords: "pdf signed sha256 stamp verify audit штамп подлинности верификация",
        run: () => void handleExportSignedPdf(),
      },
      {
        id: "dep_graph",
        labelRu: "Граф зависимостей формул листа",
        labelEn: "Formula Dependency Graph",
        keywords: "dependency graph variables links chain граф связей зависимости",
        run: () => setShowDepGraph(true),
      },
      {
        id: "optimize_sheet",
        labelRu: "Оптимизация параметров конструкции...",
        labelEn: "Optimize Calculation Sheet Parameters...",
        keywords: "optimize minimize maximize slsqp constraint оптимизация минимум максимум",
        run: () => setShowOptimize(true),
      },
      {
        id: "portfolio_bundle",
        labelRu: "Собрать пакет проекта (ZIP: HTML + XLSX + PDF)",
        labelEn: "Build Project Portfolio Bundle (ZIP)",
        keywords: "portfolio bundle zip project пакет проекта реестр",
        run: () => setShowPortfolio(true),
      },
      {
        id: "report_settings",
        labelRu: "Настройки отчёта, титульного листа и ГОСТ-штампа",
        labelEn: "Report, Title Page & GOST Stamp Designer",
        keywords: "gost stamp header footer title page toc отчет штамп титульный",
        run: () => setShowReportSettings(true),
      },
      {
        id: "cad_3d",
        labelRu: "Открыть CAD 3D (STL, FreeCAD, SolidWorks, КОМПАС)",
        labelEn: "Open CAD 3D Bridge (STL, FreeCAD, SolidWorks)",
        keywords: "cad 3d stl freecad solidworks kompas сапр",
        run: () => setShowCad(true),
      },
      {
        id: "batch_variants",
        labelRu: "Пакет вариантов (Batch XLSX / ZIP)",
        labelEn: "Batch Variants Generator (XLSX / ZIP)",
        keywords: "batch variants excel zip пакет вариантов",
        run: () => setShowBatch(true),
      },
      {
        id: "diff_revisions",
        labelRu: "Сравнить ревизии расчёта (Semantic Diff)",
        labelEn: "Compare Worksheet Revisions (Semantic Diff)",
        keywords: "diff compare revision сравнить ревизии",
        run: () => {
          setDiffUsesSnapshot(false);
          setShowDiff(true);
        },
      },
      {
        id: "take_snapshot",
        labelRu: "Сделать снимок листа (Вариант А для быстрого Diff)",
        labelEn: "Take Sheet Snapshot (Baseline A for Instant Diff)",
        keywords: "snapshot baseline variant a снимок вариант эталон",
        run: handleTakeSnapshot,
      },
      {
        id: "diff_snapshot",
        labelRu: "Сравнить текущий лист со снимком (Вариант А vs Б)",
        labelEn: "Compare Current Sheet Against Snapshot",
        keywords: "diff snapshot compare сравнить снимок",
        run: () => {
          if (snapshotBaseline) {
            setDiffUsesSnapshot(true);
            setShowDiff(true);
          } else {
            handleTakeSnapshot();
          }
        },
      },
      {
        id: "system_doctor",
        labelRu: "Диагностика системы / О программе (Doctor)",
        labelEn: "System Doctor / About OpenMath",
        keywords: "doctor about health version packages диагностика о программе версия",
        run: () => {
          setDoctorAutoVerify(false);
          setShowDoctor(true);
        },
      },
      {
        id: "verify_benchmarks",
        labelRu: "Верификация расчётного ядра (аналитические эталоны)",
        labelEn: "Run Engine Verification Benchmarks",
        keywords: "verify benchmark analytical test верификация эталоны точность ядро",
        run: () => {
          setDoctorAutoVerify(true);
          setShowDoctor(true);
        },
      },
      {
        id: "calculator_mode",
        labelRu: "Режим калькулятора (Ввод → Итоги)...",
        labelEn: "Engineering Calculator Form Mode (Inputs → Outputs)...",
        keywords: "calculator form inputs outputs mode калькулятор форма ввод итоги",
        run: () => setShowCalculator(true),
      },
      {
        id: "signoff_sha256",
        labelRu: "Утвердить лист контрольным штампом SHA-256",
        labelEn: "Sign-off & Verify Sheet (SHA-256)",
        keywords: "signoff verify sha256 подпись штамп",
        run: () => setShowSignoff(true),
      },
      {
        id: "check_a4_layout",
        labelRu: "Проверить вёрстку A4 на наложения блоков (Проверить A4)",
        labelEn: "Check A4 Layout for Block Overlaps & Auto-Fix",
        keywords: "check a4 layout overlap fix проверить вёрстку наложения раздвинуть",
        run: handleCheckA4Layout,
      },
      {
        id: "lock_layout",
        labelRu: "Закрепить / разблокировать макет листа (Lock Layout)",
        labelEn: "Toggle Lock Sheet Layout (Protect A4 Positions)",
        keywords: "lock layout freeze position protect закрепить макет замок защита вёрстки",
        run: () => {
          setLockLayout((prev) => {
            const next = !prev;
            showToast(
              next
                ? "Макет закреплён — блоки защищены от случайного сдвига"
                : "Макет разблокирован — перемещение блоков включено"
            );
            return next;
          });
        },
      },
      {
        id: "report_mode",
        labelRu: "Переключить режим чистого отчёта / печати A4",
        labelEn: "Toggle Report / Clean A4 Print Mode",
        keywords: "report print a4 вид отчета печать",
        run: () => {
          setReportMode((v) => !v);
          setSelectedIds([]);
          setCursor(null);
        },
      },
      {
        id: "dark_theme",
        labelRu: "Переключить светлую / тёмную тему интерфейса",
        labelEn: "Toggle Light / Dark UI Chrome Theme",
        keywords: "theme dark light тема темная светлая",
        run: toggleTheme,
      },
      {
        id: "toggle_lang",
        labelRu: "Переключить язык интерфейса (RU / EN)",
        labelEn: "Switch Interface Language (RU / EN)",
        keywords: "language ru en язык русский английский",
        run: () => setLang(lang === "ru" ? "en" : "ru"),
      },
      {
        id: "hotkeys",
        labelRu: "Показать шпаргалку горячих клавиш",
        labelEn: "Show Keyboard Shortcuts Cheatsheet",
        keywords: "hotkeys shortcuts help клавиши справка",
        shortcut: "F1",
        run: () => setShowHotkeys(true),
      },
    ],
    [handleRunLint, toggleTheme, setLang, lang, handleTakeSnapshot, snapshotBaseline, handleNewSheetTab, otherOpenTabs.length, handleCompareOpenTabs, handleDownloadGallery, handleCheckA4Layout, handleExportIpynb, handleExportLatexProfile, handleExportBomDocx, handleExportSignedPdf]
  );

  // Close Wizards dropdown on outside click
  useEffect(() => {
    if (!showWizardsMenu) return;
    const onDown = (e: MouseEvent) => {
      if (wizardsMenuRef.current && !wizardsMenuRef.current.contains(e.target as Node)) {
        setShowWizardsMenu(false);
      }
    };
    window.addEventListener("mousedown", onDown);
    return () => window.removeEventListener("mousedown", onDown);
  }, [showWizardsMenu]);

  const addPlotRegion = useCallback(
    (patch: Partial<Region>) => {
      const p = Math.max(1, ...worksheet.regions.map((r) => r.page || 1));
      const samePage = worksheet.regions.filter((r) => (r.page || 1) === p);
      const maxBottom = samePage.reduce(
        (acc, r) => Math.max(acc, r.y + estimateRegionHeightMm(r)),
        15
      );
      const probe: Region = { ...makeBlankRegion("plot", 20, p), ...patch };
      const estH = estimateRegionHeightMm(probe);
      const safeBot = getPageSafeBottomMm(worksheet.page_settings, p);
      const candY = samePage.length ? Math.ceil(maxBottom / 5) * 5 + 5 : 20;
      const overflows = candY + estH > safeBot;
      const targetPage = overflows ? p + 1 : p;
      const nextY = overflows ? 18 : candY;
      const reg: Region = { ...makeBlankRegion("plot", nextY, targetPage), ...patch, page: targetPage, y: nextY };
      if (targetPage > minPages) setMinPages(targetPage);
      commitWorksheet((prev) => ({ ...prev, regions: [...prev.regions, reg] }));
      setSelectedIds([reg.id]);
    },
    [worksheet.regions, worksheet.page_settings, minPages, commitWorksheet]
  );

  const formulaCount = worksheet.regions.filter((r) => r.kind === "math").length;
  const plural = russianPlurals.select(formulaCount);
  const blockPlural = russianPlurals.select(worksheet.regions.length);

  return (
    <I18nContext.Provider value={{ lang, setLang, t }}>
    <div
      className={`om-app ${reportMode ? "om-report-mode" : ""} ${
        darkTheme ? "om-theme-dark" : ""
      }`}
      data-theme={darkTheme ? "dark" : "light"}
      onDragEnter={handleAppDragEnter}
      onDragOver={handleAppDragOver}
      onDragLeave={handleAppDragLeave}
      onDrop={handleAppDrop}
    >
      {fileDragActive && (
        <div className="om-drop-overlay" aria-label="Зона перетаскивания расчётного файла">
          <div className="om-drop-overlay-box">
            <strong>{t("dnd.title")}</strong>
            <span>{t("dnd.sub")}</span>
          </div>
        </div>
      )}
      <div className="om-titlebar">
        <div className="om-qat">
          <span className="om-logo" aria-hidden="true"><Sigma size={17} /></span>
          <strong>OpenMath Studio</strong>
          <span
            className="om-app-ver"
            data-testid="app-version-badge"
            title={`OpenMath Studio v${appVersion}`}
          >
            v{appVersion}
          </span>
          <span className="om-qat-sep" aria-hidden="true" />
          <button
            type="button"
            className="om-qat-btn"
            title="Сохранить (.omath.json, Ctrl+S)"
            aria-label="Сохранить расчет"
            onClick={handleExportOmath}
          >
            <Save size={13} />
          </button>
          <button
            type="button"
            className="om-qat-btn"
            disabled={past.length === 0}
            aria-label="Отменить"
            title="Отменить (Ctrl+Z)"
            onClick={handleUndo}
          >
            <Undo2 size={13} />
          </button>
          <button
            type="button"
            className="om-qat-btn"
            disabled={future.length === 0}
            aria-label="Повторить"
            title="Повторить (Ctrl+Y)"
            onClick={handleRedo}
          >
            <Redo2 size={13} />
          </button>
          <div className="om-history-wrap">
            <button
              type="button"
              className={`om-qat-btn ${showHistory ? "om-qat-btn-active" : ""}`}
              aria-label="История правок"
              aria-expanded={showHistory}
              title="История правок (последние 15 состояний Undo/Redo)"
              onClick={() => setShowHistory((v) => !v)}
            >
              <History size={13} />
            </button>
            {showHistory && (
              <div className="om-history-popover" role="dialog" aria-label="История правок">
                <div className="om-history-head">
                  <strong>{t("hist.title")}</strong>
                  <button
                    type="button"
                    className="om-mini-btn"
                    aria-label="Закрыть"
                    onClick={() => setShowHistory(false)}
                  >
                    <X size={13} />
                  </button>
                </div>
                {historyTimeline.all.length <= 1 ? (
                  <div className="om-fn-empty">{t("hist.empty")}</div>
                ) : (
                  <div className="om-history-list">
                    {[...historyTimeline.entries].reverse().map((item) => (
                      <button
                        key={item.index}
                        type="button"
                        className={`om-history-item ${
                          item.isCurrent ? "om-history-item-current" : ""
                        }`}
                        onClick={() => jumpToHistoryIndex(item.index)}
                      >
                        <span>
                          {item.isCurrent ? "● " : ""}
                          {t("hist.step")} #{item.index + 1}
                          {item.isCurrent ? ` (${t("hist.current")})` : ""}
                        </span>
                        <span className="om-history-meta">
                          {item.ws.regions.length} {lang === "en" ? "blk" : "бл."}
                        </span>
                      </button>
                    ))}
                  </div>
                )}
              </div>
            )}
          </div>
        </div>

        <input
          className="om-title-input"
          value={worksheet.title}
          title={worksheet.title}
          onChange={(e) => setWorksheet({ ...worksheet, title: e.target.value })}
          aria-label="Название расчета"
        />
        <div className="om-tabs-right">
          {reportMode && (
            <>
              <button
                type="button"
                className="om-rbtn-sm om-btn-primary"
                title="Распечатать или сохранить в PDF средствами браузера (Ctrl+P)"
                onClick={() => window.print()}
              >
                <Printer size={13} />
                <span>{t("ctrl.print")}</span>
              </button>
              <button
                type="button"
                className="om-rbtn-sm om-tool-active"
                aria-pressed={reportMode}
                title="Выйти из режима отчета"
                onClick={() => setReportMode(false)}
              >
                <span>{t("ctrl.reportMode")}</span>
              </button>
            </>
          )}
          {errorRegions.length > 0 ? (
            <button
              type="button"
              className="om-eval-state om-error-pill om-error-pill-bad"
              aria-expanded={showErrorsPanel}
              onClick={() => setShowErrorsPanel((v) => !v)}
            >
              {t("ctrl.errors")}: {errorRegions.length}
            </button>
          ) : (
            <span className="om-eval-state om-error-pill om-error-pill-ok" data-state={evaluation} role="status">
                <span className="om-sr-only">{t("ctrl.errors")}: {errorRegions.length}</span>
              {evaluation === "failed" ? t("calc.failed")
                : evaluation === "running" ? t("calc.running")
                : worksheet.regions.length ? t("calc.ready") : t("calc.empty")}
            </span>
          )}
          <span className="om-qat-sep" aria-hidden="true" />
          <button
            type="button"
            className={`om-qat-btn ${searchOpen ? "om-qat-btn-active" : ""}`}
            aria-label={t("ctrl.search")}
            title="Поиск по переменным и тексту листа (Ctrl+F)"
            onClick={() => {
              setSearchOpen((v) => !v);
              window.setTimeout(() => searchInputRef.current?.focus(), 20);
            }}
          >
            <Search size={13} />
          </button>
          <button
            type="button"
            className="om-qat-btn"
            aria-label="Командная палитра (Ctrl+K)"
            title="Командная палитра: быстрый поиск команд, примеров и функций (Ctrl+K)"
            onClick={() => setShowCommandPalette(true)}
          >
            <Command size={13} />
          </button>
          <button
            type="button"
            className="om-qat-btn"
            title="Центр инструментов и быстрого старта"
            aria-label="Центр инструментов и быстрого старта"
            onClick={() => setShowQuickStart(true)}
          >
            <LayoutGrid size={13} />
          </button>
          <button
            type="button"
            className="om-qat-lang"
            title={t("top.langToggle")}
            aria-label="Переключить язык интерфейса (RU / EN)"
            onClick={() => setLang(lang === "ru" ? "en" : "ru")}
          >
            {lang === "ru" ? "RU" : "EN"}
          </button>
          <button
            type="button"
            className={`om-qat-btn om-theme-switch ${darkTheme ? "om-qat-btn-active" : ""}`}
            title={t("top.themeToggle")}
            aria-label="Переключить тему интерфейса"
            aria-pressed={darkTheme}
            onClick={toggleTheme}
          >
            {darkTheme ? <Moon size={16} /> : <Sun size={16} />}
            {lang === "ru" ? (darkTheme ? "Темная" : "Светлая") : (darkTheme ? "Dark" : "Light")}
          </button>
          <button
            type="button"
            className="om-qat-btn"
            title={`${t("top.hotkeys")} (F1)`}
            aria-label="Шпаргалка горячих клавиш"
            onClick={() => setShowHotkeys(true)}
          >
            <HelpCircle size={13} />
          </button>
        </div>
      </div>
      <header className="om-ribbon">
        <input
          ref={fileInputRef}
          type="file"
          accept=".mcdx,.xmcd,.json,.omath.json,.ipynb,.sm,.m,.xlsx,.csv,.tsv"
          style={{ display: "none" }}
          onChange={handleFileOpen}
        />
        <div className="om-ribbon-tabs">
          <nav className="om-tab-strip" aria-label="Вкладки ленты">
            {(
              [
                ["file", t("tab.file")],
                ["document", t("tab.document")],
                ["math", t("tab.math")],
                ["matrices", t("tab.matrices")],
                ["plots", t("tab.plots")],
                ["format", t("tab.format")],
                ["export", t("tab.export")],
              ] as const
            ).map(([id, label]) => (
              <button
                key={id}
                type="button"
                aria-pressed={activeTab === id}
                className={`om-tab ${id === "file" ? "om-tab-file" : ""} ${
                  activeTab === id ? "om-tab-active" : ""
                }`}
                onClick={() => {
                  setActiveTab(id);
                  setShowWizardsMenu(false);
                }}
              >
                {label}
              </button>
            ))}
          </nav>
        </div>

        {/* Level 2 (~68px): Native Ribbon Working Bar with Named Groups, 24px Monochrome SVG & 2-3 Row Stacks */}
        {!reportMode && (
        <div className="om-ribbon-bar">
          {activeTab === "file" && (
            <>
              <div className="om-rgroup">
                <div className="om-rgroup-body">
                  <button
                    type="button"
                    className="om-rbtn-lg"
                    title="Создать новый расчёт из ГОСТ-шаблона или пустой лист"
                    onClick={() => setShowNewSheet(true)}
                  >
                    <FilePlus2 size={24} />
                    <span>{t("top.newSheet")}</span>
                  </button>
                  <button
                    type="button"
                    className="om-rbtn-lg"
                    title="Открыть или импортировать .mcdx, .xmcd, .omath.json, .xlsx, .csv, .ipynb, .sm, .m"
                    onClick={() => fileInputRef.current?.click()}
                  >
                    <FolderOpen size={24} />
                    <span>{t("file.open")}</span>
                  </button>
                  <button
                    type="button"
                    className="om-rbtn-lg"
                    title="Сохранить расчёт в формат .omath.json (Ctrl+S)"
                    onClick={handleExportOmath}
                  >
                    <Save size={24} />
                    <span>{t("file.save")}</span>
                  </button>
                </div>
                <div className="om-rgroup-label">{t("grp.fileCalc")}</div>
              </div>

              <span className="om-rgroup-sep" aria-hidden="true" />

              <div className="om-rgroup">
                <div className="om-rgroup-body">
                  <div className="om-rstack om-rstack-2">
                    <select
                      className="om-rselect"
                      defaultValue=""
                      aria-label="Инженерные примеры"
                      onChange={async (e) => {
                        if (!e.target.value) return;
                        await handleLoadExampleById(e.target.value);
                      }}
                    >
                      <option value="" disabled>
                        {t("top.examplesPlaceholder")}
                      </option>
                      {groupedExamples.map((grp) => (
                        <optgroup key={grp.id} label={grp.label}>
                          {grp.items.map((ex) => (
                            <option key={ex.id} value={ex.id}>
                              {ex.title}
                            </option>
                          ))}
                        </optgroup>
                      ))}
                    </select>
                    <button
                      type="button"
                      className="om-rbtn-sm"
                      aria-label="Галерея инженерных примеров"
                      title="Открыть интерактивную галерею официальных примеров"
                      onClick={() => setShowExamplesGallery(true)}
                    >
                      <Library size={13} />
                      <span>{t("top.examplesGallery")}</span>
                    </button>
                  </div>
                  <button
                    type="button"
                    className="om-rbtn-lg"
                    title="Открыть Центр инструментов и быстрого старта"
                    onClick={() => setShowQuickStart(true)}
                  >
                    <LayoutGrid size={24} />
                    <span>{t("top.quickStart")}</span>
                  </button>
                </div>
                <div className="om-rgroup-label">{t("grp.fileExamples")}</div>
              </div>

              <span className="om-rgroup-sep" aria-hidden="true" />

              <div className="om-rgroup">
                <div className="om-rgroup-body">
                  <div className="om-rstack om-rstack-2">
                    <button
                      type="button"
                      className="om-rbtn-sm"
                      onClick={() => handleExportFormat("mcdx")}
                    >
                      <FileDown size={13} />
                      <span>{t("top.exportMcdx")}</span>
                    </button>
                    <button
                      type="button"
                      className="om-rbtn-sm"
                      onClick={() => setShowPortfolio(true)}
                    >
                      <Layers size={13} />
                      <span>{t("file.portfolio")}</span>
                    </button>
                  </div>
                  <div className="om-rstack om-rstack-2">
                    <button
                      type="button"
                      className={`om-rbtn-sm ${snapshotBaseline ? "om-tool-active" : ""}`}
                      onClick={handleTakeSnapshot}
                    >
                      <Scan size={13} />
                      <span>
                        {snapshotBaseline
                          ? `${t("ctrl.snapshot")} (${snapshotBaseline.savedAt})`
                          : t("ctrl.snapshot")}
                      </span>
                    </button>
                    <button
                      type="button"
                      className="om-rbtn-sm"
                      onClick={() => {
                        if (snapshotBaseline) {
                          handleOpenSnapshotDiff();
                        } else {
                          setDiffUsesSnapshot(false);
                          setShowDiff(true);
                        }
                      }}
                    >
                      <GitCompare size={13} />
                      <span>{snapshotBaseline ? t("ctrl.diffSnapshot") : t("ctrl.diff")}</span>
                    </button>
                  </div>
                </div>
                <div className="om-rgroup-label">{t("grp.fileExchange")}</div>
              </div>

              <span className="om-rgroup-sep" aria-hidden="true" />

              <div className="om-rgroup">
                <div className="om-rgroup-body">
                  <button
                    type="button"
                    className="om-rbtn-lg"
                    onClick={() => setShowDoctor(true)}
                  >
                    <Stethoscope size={24} />
                    <span>{t("file.doctor")}</span>
                  </button>
                </div>
                <div className="om-rgroup-label">{t("grp.fileSystem")}</div>
              </div>
            </>
          )}

          {activeTab === "document" && (
            <>
              <div className="om-rgroup">
                <div className="om-rgroup-body">
                  <button
                    type="button"
                    className={`om-rbtn-lg ${reportMode ? "om-tool-active" : ""}`}
                    aria-pressed={reportMode}
                    title="Режим чистого отчёта / печати A4"
                    onClick={() => {
                      setReportMode((v) => !v);
                      setSelectedIds([]);
                      setCursor(null);
                    }}
                  >
                    <FileText size={24} />
                    <span>{t("ctrl.reportMode")}</span>
                  </button>
                  {reportMode && (
                    <button
                      type="button"
                      className="om-rbtn-lg om-btn-primary"
                      onClick={() => window.print()}
                    >
                      <Printer size={24} />
                      <span>{t("ctrl.print")}</span>
                    </button>
                  )}
                  <button
                    type="button"
                    className={`om-rbtn-lg ${splitPdf ? "om-tool-active" : ""}`}
                    aria-pressed={splitPdf}
                    title="Разделённый режим: холст слева, живой предпросмотр PDF A4 справа"
                    onClick={() => {
                      setSplitPdf((v) => {
                        const next = !v;
                        if (next) {
                          setShowVariables(false);
                          setShowChecks(false);
                          setShowOutline(false);
                        }
                        return next;
                      });
                    }}
                  >
                    <Columns2 size={24} />
                    <span>{t("ctrl.splitPdf")}</span>
                  </button>
                  <div className="om-rstack om-rstack-3">
                    <button
                      type="button"
                      className={`om-rbtn-sm ${ps.show_grid ? "om-tool-active" : ""}`}
                      onClick={() => updatePageSettings({ show_grid: !ps.show_grid })}
                    >
                      <Grid3X3 size={13} />
                      <span>{t("doc.grid")}</span>
                    </button>
                    <button
                      type="button"
                      className={`om-rbtn-sm ${showRulers ? "om-tool-active" : ""}`}
                      onClick={() => setShowRulers((v) => !v)}
                    >
                      <Ruler size={13} />
                      <span>{t("doc.rulers")}</span>
                    </button>
                    <button
                      type="button"
                      className={`om-rbtn-sm ${lockLayout ? "om-tool-active" : ""}`}
                      aria-pressed={lockLayout}
                      onClick={() => {
                        setLockLayout((prev) => {
                          const next = !prev;
                          showToast(
                            next
                              ? "Макет закреплён — блоки защищены от сдвига"
                              : "Макет разблокирован"
                          );
                          return next;
                        });
                      }}
                    >
                      {lockLayout ? <Lock size={13} /> : <Unlock size={13} />}
                      <span>{lockLayout ? t("doc.layoutLocked") : t("doc.lockLayout")}</span>
                    </button>
                  </div>
                </div>
                <div className="om-rgroup-label">{t("grp.docView")}</div>
              </div>

              <span className="om-rgroup-sep" aria-hidden="true" />

              <div className="om-rgroup">
                <div className="om-rgroup-body">
                  <button
                    type="button"
                    className="om-rbtn-lg"
                    title="Перенести выходящие за границы A4 и штампа ГОСТ блоки на следующую страницу"
                    onClick={handleAutoPaginate}
                  >
                    <FileStack size={24} />
                    <span>{t("doc.autoPaginate")}</span>
                  </button>
                  <div className="om-rstack om-rstack-3">
                    <button
                      type="button"
                      className={`om-rbtn-sm ${autoReflow ? "om-tool-active" : ""}`}
                      onClick={() => setAutoReflow((v) => !v)}
                    >
                      <span>{t("doc.autoReflow")}</span>
                    </button>
                    <button
                      type="button"
                      className={`om-rbtn-sm ${a4OverlapInfo ? "om-tool-active" : ""}`}
                      onClick={handleCheckA4Layout}
                    >
                      <Scan size={13} />
                      <span>{t("doc.checkA4")}</span>
                    </button>
                    <button
                      type="button"
                      className="om-rbtn-sm"
                      onClick={() =>
                        setMinPages((p) =>
                          Math.max(p, Math.max(1, ...worksheet.regions.map((r) => r.page || 1))) + 1
                        )
                      }
                    >
                      <span>{t("doc.addPage")}</span>
                    </button>
                  </div>
                  <div className="om-rstack om-rstack-2">
                    <select
                      className="om-rselect"
                      aria-label="Ориентация листа"
                      value={ps.orientation}
                      onChange={(e) =>
                        updatePageSettings({ orientation: e.target.value as "portrait" | "landscape" })
                      }
                    >
                      <option value="portrait">{t("doc.portrait")}</option>
                      <option value="landscape">{t("doc.landscape")}</option>
                    </select>
                    <label className="om-rfield">
                      <span>{t("doc.zoom")}</span>
                      <select
                        className="om-rselect om-rselect-sm"
                        aria-label="Масштаб листа"
                        value={zoom}
                        onChange={(e) => setZoom(Number(e.target.value))}
                      >
                        {[0.5, 0.6, 0.75, 0.85, 0.9, 1.0, 1.15, 1.3, 1.5].map((z) => (
                          <option key={z} value={z}>
                            {Math.round(z * 100)}%
                          </option>
                        ))}
                        {![0.5, 0.6, 0.75, 0.85, 0.9, 1.0, 1.15, 1.3, 1.5].includes(zoom) && (
                          <option value={zoom}>{Math.round(zoom * 100)}%</option>
                        )}
                      </select>
                    </label>
                  </div>
                </div>
                <div className="om-rgroup-label">{t("grp.docLayout")}</div>
              </div>

              <span className="om-rgroup-sep" aria-hidden="true" />

              <div className="om-rgroup">
                <div className="om-rgroup-body">
                  <div className="om-rstack om-rstack-3">
                    <button
                      type="button"
                      className={`om-rbtn-sm ${showOutline ? "om-tool-active" : ""}`}
                      onClick={() => {
                        setShowOutline((v) => {
                          const next = !v;
                          if (next) {
                            setShowVariables(false);
                            setShowChecks(false);
                            setSplitPdf(false);
                          }
                          return next;
                        });
                      }}
                    >
                      <ListTree size={13} />
                      <span>{t("ctrl.outline")}</span>
                    </button>
                    <button
                      type="button"
                      className={`om-rbtn-sm ${showVariables ? "om-tool-active" : ""}`}
                      onClick={() => {
                        setShowVariables((v) => {
                          const next = !v;
                          if (next) {
                            setSplitPdf(false);
                            setShowChecks(false);
                            setShowOutline(false);
                          }
                          return next;
                        });
                      }}
                    >
                      <Table2 size={13} />
                      <span>
                        {t("ctrl.variables")} ({totalVarsCount})
                      </span>
                    </button>
                    <button
                      type="button"
                      className={`om-rbtn-sm ${showChecks ? "om-tool-active" : ""}`}
                      onClick={() => {
                        setShowChecks((v) => {
                          const next = !v;
                          if (next) {
                            setShowVariables(false);
                            setShowOutline(false);
                            setSplitPdf(false);
                          }
                          return next;
                        });
                      }}
                    >
                      <CheckCircle2 size={13} />
                      <span>{t("ctrl.checks")}</span>
                    </button>
                  </div>
                  <div className="om-rstack om-rstack-3">
                    <button
                      type="button"
                      className="om-rbtn-sm"
                      onClick={() => setShowAudit(true)}
                    >
                      <ClipboardCheck size={13} />
                      <span>{t("doc.audit")}</span>
                    </button>
                    <button
                      type="button"
                      className="om-rbtn-sm"
                      onClick={() => setShowSheetTests(true)}
                    >
                      <CheckSquare size={13} />
                      <span>{t("doc.sheetTests")}</span>
                    </button>
                    <button
                      type="button"
                      className={`om-rbtn-sm ${showDiff ? "om-tool-active" : ""}`}
                      onClick={() => {
                        setDiffUsesSnapshot(false);
                        setShowDiff(true);
                      }}
                    >
                      <GitCompare size={13} />
                      <span>{t("ctrl.diff")}</span>
                    </button>
                  </div>
                  <div className="om-rstack om-rstack-3">
                    <button
                      type="button"
                      className={`om-rbtn-sm ${snapshotBaseline ? "om-tool-active" : ""}`}
                      onClick={handleTakeSnapshot}
                    >
                      <span>
                        {snapshotBaseline
                          ? `${t("ctrl.snapshot")} (${snapshotBaseline.savedAt})`
                          : t("ctrl.snapshot")}
                      </span>
                    </button>
                    <button
                      type="button"
                      className="om-rbtn-sm"
                      data-testid="ribbon-add-control"
                      title="Вставить интерактивный контрол на лист (Slider / Checkbox / ComboBox / Button / TextBox)"
                      onClick={() => {
                        addRegion("control");
                        showToast("Добавлен интерактивный контрол");
                      }}
                    >
                      <SlidersHorizontal size={13} />
                      <span>{lang === "ru" ? "Контрол" : "Control"}</span>
                    </button>
                    {snapshotBaseline && (
                      <button
                        type="button"
                        className="om-rbtn-sm"
                        onClick={handleOpenSnapshotDiff}
                      >
                        <span>{t("ctrl.diffSnapshot")}</span>
                      </button>
                    )}
                  </div>
                </div>
                <div className="om-rgroup-label">{t("grp.docPanels")}</div>
              </div>
            </>
          )}

          {activeTab === "math" && (
            <>
              <div className="om-rgroup">
                <div className="om-rgroup-body">
                  <button
                    type="button"
                    className="om-rbtn-lg"
                    title="Вставить новый блок формулы"
                    onClick={() => addRegion("math")}
                  >
                    <Sigma size={24} />
                    <InsertLabel>{t("math.addMath")}</InsertLabel>
                  </button>
                  <div className="om-rstack om-rstack-3">
                    <button type="button" className="om-rbtn-sm" onClick={() => addRegion("text")}>
                      <Type size={13} />
                      <InsertLabel>{t("math.addText")}</InsertLabel>
                    </button>
                    <button type="button" className="om-rbtn-sm" onClick={() => addRegion("solve")}>
                      <Target size={13} />
                      <InsertLabel>{t("math.addSolve")}</InsertLabel>
                    </button>
                    <button type="button" className="om-rbtn-sm" onClick={() => addRegion("program")}>
                      <Code2 size={13} />
                      <InsertLabel>{t("math.addProgram")}</InsertLabel>
                    </button>
                  </div>
                  <div className="om-rstack om-rstack-2">
                    <button
                      type="button"
                      className="om-rbtn-sm"
                      aria-label={t("math.addArea")}
                      title={t("math.addArea")}
                      onClick={() => addRegion("area")}
                    >
                      <SquareDashedBottom size={13} />
                      <span>{lang === "ru" ? "Область" : "Area"}</span>
                    </button>
                    <button
                      type="button"
                      className="om-rbtn-sm"
                      disabled={!selectedId}
                      onClick={() => selectedId && handleDuplicateRegion(selectedId)}
                    >
                      <Copy size={13} />
                      <span>{t("math.duplicate")}</span>
                    </button>
                  </div>
                </div>
                <div className="om-rgroup-label">{t("grp.mathRegions")}</div>
              </div>

              <span className="om-rgroup-sep" aria-hidden="true" />

              <div className="om-rgroup">
                <div className="om-rgroup-body">
                  <button
                    type="button"
                    className={`om-rbtn-lg ${showSymbolsPalette ? "om-tool-active" : ""}`}
                    title="Палитра греческих букв, математических операторов и констант"
                    onClick={() => {
                      setShowSymbolsPalette((v) => !v);
                      setShowQuickUnits(false);
                    }}
                  >
                    <Sigma size={24} />
                    <span>{t("math.symbolsPalette")}</span>
                  </button>
                  <button
                    type="button"
                    className={`om-rbtn-lg ${showQuickUnits ? "om-tool-active" : ""}`}
                    title="Быстрая палитра вставки инженерных единиц"
                    onClick={() => {
                      setShowQuickUnits((v) => !v);
                      setShowSymbolsPalette(false);
                    }}
                  >
                    <Ruler size={24} />
                    <span>{t("math.quickUnits")}</span>
                  </button>
                  <div className="om-rstack om-rstack-2">
                    <button
                      type="button"
                      className="om-rbtn-sm"
                      title="Инженерный конвертер единиц СИ / ГОСТ / USCS"
                      onClick={() => setShowUnitConverter(true)}
                    >
                      <ArrowLeftRight size={13} />
                      <span>{t("math.unitsConverter")}</span>
                    </button>
                    <button
                      type="button"
                      className="om-rbtn-sm"
                      title="Визуальный конструктор матриц и векторов M × N"
                      onClick={() => setShowMatrixEditor(true)}
                    >
                      <Grid3X3 size={13} />
                      <span>{t("math.matrixEditor")}</span>
                    </button>
                  </div>
                </div>
                <div className="om-rgroup-label">{t("grp.mathSymbols")}</div>
              </div>

              <span className="om-rgroup-sep" aria-hidden="true" />

              <div className="om-rgroup">
                <div className="om-rgroup-body">
                  <div className="om-rstack om-rstack-2">
                    <FunctionCatalogDropdown onPick={handlePickCatalogFunction} />
                    <GostHandbookDropdown
                      onPick={(expression) => addRegion("math", expression)}
                      onPickMany={(expressions) => addMathRegionBatch(expressions)}
                    />
                  </div>
                  <button
                    type="button"
                    className="om-rbtn-lg"
                    title="Полноразмерный инженерный справочник всех функций"
                    onClick={() => setShowHandbook(true)}
                  >
                    <BookOpen size={24} />
                    <span>{t("math.handbook")}</span>
                  </button>
                </div>
                <div className="om-rgroup-label">{t("grp.mathFuncs")}</div>
              </div>

              <span className="om-rgroup-sep" aria-hidden="true" />

              <div className="om-rgroup">
                <div className="om-rgroup-body">
                  <div className="om-wizards-wrap" ref={wizardsMenuRef}>
                    <button
                      type="button"
                      className={`om-rbtn-lg ${showWizardsMenu ? "om-tool-active" : ""}`}
                      aria-haspopup="menu"
                      aria-expanded={showWizardsMenu}
                      title="Инженерные калькуляторы и мастера ГОСТ / СП (10 модулей)"
                      onClick={() => setShowWizardsMenu((v) => !v)}
                    >
                      <Wrench size={24} />
                      <span className="om-rbtn-caret">
                        {t("math.wizardsMenu")} <ChevronDown size={10} />
                      </span>
                    </button>
                    {showWizardsMenu && (
                      <div
                        className="om-wizards-popover"
                        role="menu"
                        aria-label="Инженерные мастера расчётов"
                      >
                        <button
                          type="button"
                          className="om-wiz-item"
                          onClick={() => { setShowWizardsMenu(false); setShowBeamWizard(true); }}
                        >
                          <Minus size={14} />
                          <span>{t("math.beamWizard")}</span>
                        </button>
                        <button
                          type="button"
                          className="om-wiz-item"
                          onClick={() => { setShowWizardsMenu(false); setShowSectionCalc(true); }}
                        >
                          <BoxSelect size={14} />
                          <span>{t("math.sectionCalc")}</span>
                        </button>
                        <button
                          type="button"
                          className="om-wiz-item"
                          onClick={() => { setShowWizardsMenu(false); setShowJointWizard(true); }}
                        >
                          <Wrench size={14} />
                          <span>{t("math.jointWizard")}</span>
                        </button>
                        <button
                          type="button"
                          className="om-wiz-item"
                          onClick={() => { setShowWizardsMenu(false); setShowGearWizard(true); }}
                        >
                          <Cog size={14} />
                          <span>{t("math.gearWizard")}</span>
                        </button>
                        <button
                          type="button"
                          className="om-wiz-item"
                          onClick={() => { setShowWizardsMenu(false); setShowSpringWizard(true); }}
                        >
                          <Activity size={14} />
                          <span>{t("math.springWizard")}</span>
                        </button>
                        <button
                          type="button"
                          className="om-wiz-item"
                          onClick={() => { setShowWizardsMenu(false); setShowPipeWizard(true); }}
                        >
                          <Waves size={14} />
                          <span>{t("math.pipeWizard")}</span>
                        </button>
                        <button
                          type="button"
                          className="om-wiz-item"
                          onClick={() => { setShowWizardsMenu(false); setShowBearingWizard(true); }}
                        >
                          <Disc size={14} />
                          <span>{t("math.bearingWizard")}</span>
                        </button>
                        <button
                          type="button"
                          className="om-wiz-item"
                          onClick={() => { setShowWizardsMenu(false); setShowFitsCalc(true); }}
                        >
                          <CircleDot size={14} />
                          <span>{t("math.fitsCalc")}</span>
                        </button>
                        <button
                          type="button"
                          className="om-wiz-item"
                          onClick={() => { setShowWizardsMenu(false); setShowMohrCircle(true); }}
                        >
                          <Circle size={14} />
                          <span>{t("math.mohrCircle")}</span>
                        </button>
                        <button
                          type="button"
                          className="om-wiz-item"
                          onClick={() => { setShowWizardsMenu(false); setShowCalculator(true); }}
                        >
                          <Calculator size={14} />
                          <span>{t("math.calculator")}</span>
                        </button>
                      </div>
                    )}
                  </div>
                  <div className="om-rstack om-rstack-2">
                    <button
                      type="button"
                      className="om-rbtn-sm"
                      title="Оптимизация параметров расчётного листа"
                      onClick={() => setShowOptimize(true)}
                    >
                      <SlidersHorizontal size={13} />
                      <span>{t("math.optimize")}</span>
                    </button>
                    <button
                      type="button"
                      className="om-rbtn-sm"
                      title="Пакетный расчёт серии вариантов"
                      onClick={() => setShowBatch(true)}
                    >
                      <Table2 size={13} />
                      <span>{t("math.batchWizard")}</span>
                    </button>
                  </div>
                  <div className="om-rstack om-rstack-2">
                    <button
                      type="button"
                      className="om-rbtn-sm"
                      title="Анализ чувствительности и допусков (Торнадо / Риск)"
                      onClick={() => setShowSensitivity(true)}
                    >
                      <BarChart2 size={13} />
                      <span>{t("ctrl.tornado")}</span>
                    </button>
                    <button
                      type="button"
                      className="om-rbtn-sm"
                      title="Интерактивный граф зависимостей формул листа"
                      onClick={() => setShowDepGraph(true)}
                    >
                      <Network size={13} />
                      <span>{t("math.depGraph")}</span>
                    </button>
                  </div>
                </div>
                <div className="om-rgroup-label">{t("grp.mathWizards")}</div>
              </div>

              <span className="om-rgroup-sep" aria-hidden="true" />

              <div className="om-rgroup">
                <div className="om-rgroup-body">
                  <button
                    type="button"
                    className="om-rbtn-lg"
                    title="Пересчитать весь расчётный лист (F9)"
                    onClick={() => triggerEvaluate(worksheet, true)}
                  >
                    <RefreshCw size={24} />
                    <span>{t("math.recalc")}</span>
                  </button>
                  <div className="om-rstack om-rstack-3">
                    <button
                      type="button"
                      className={`om-rbtn-sm ${showVariables ? "om-tool-active" : ""}`}
                      onClick={() => {
                        setShowVariables((v) => {
                          const next = !v;
                          if (next) {
                            setSplitPdf(false);
                            setShowChecks(false);
                            setShowOutline(false);
                          }
                          return next;
                        });
                      }}
                    >
                      <ListTree size={13} />
                      <span>
                        {t("ctrl.variables")} ({totalVarsCount})
                      </span>
                    </button>
                    <button
                      type="button"
                      className={`om-rbtn-sm ${showChecks ? "om-tool-active" : ""}`}
                      onClick={() => {
                        setShowChecks((v) => {
                          const next = !v;
                          if (next) {
                            setShowVariables(false);
                            setShowOutline(false);
                            setSplitPdf(false);
                          }
                          return next;
                        });
                      }}
                    >
                      <CheckCircle2 size={13} />
                      <span>{t("ctrl.checks")}</span>
                    </button>
                    <button
                      type="button"
                      className={`om-rbtn-sm ${showLintPanel ? "om-tool-active" : ""}`}
                      aria-label={t("ctrl.lint")}
                      title={t("ctrl.lint")}
                      disabled={lintBusy}
                      onClick={handleRunLint}
                    >
                      <ShieldCheck size={13} />
                      <span>{lintBusy ? t("ctrl.lintBusy") : (lang === "ru" ? "Линтер" : "Lint")}</span>
                    </button>
                  </div>
                </div>
                <div className="om-rgroup-label">{t("grp.mathEval")}</div>
              </div>
            </>
          )}

          {activeTab === "matrices" && (
            <>
              <div className="om-rgroup">
                <div className="om-rgroup-body">
                  <button
                    type="button"
                    className="om-rbtn-lg"
                    onClick={() => addRegion("table")}
                  >
                    <Table2 size={24} />
                    <span>{t("mat.addTable")}</span>
                  </button>
                  <button
                    type="button"
                    className="om-rbtn-lg"
                    onClick={() => setShowMatrixEditor(true)}
                  >
                    <Grid3X3 size={24} />
                    <span>{t("math.matrixEditor")}</span>
                  </button>
                  <div className="om-rstack om-rstack-3">
                    <button
                      type="button"
                      className="om-rbtn-sm"
                      onClick={() => addRegion("math", "M := matrix([[2, 1], [1, 3]])")}
                    >
                      <span>{t("mat.addMatrix")}</span>
                    </button>
                    <button
                      type="button"
                      className="om-rbtn-sm"
                      onClick={() => addRegion("math", "v := 0, 1..5")}
                    >
                      <span>{t("mat.addRange")}</span>
                    </button>
                    <button
                      type="button"
                      className="om-rbtn-sm"
                      data-testid="ribbon-add-excel-component"
                      title="Вставить живой ExcelComponent с формулами и привязкой переменных листа"
                      onClick={() => {
                        const maxPage = Math.max(minPages, 1, ...worksheet.regions.map((r) => r.page || 1));
                        const onLast = worksheet.regions.filter((r) => (r.page || 1) === maxPage);
                        const maxY = onLast.reduce((acc, r) => Math.max(acc, r.y + estimateRegionHeightMm(r)), 15);
                        const candY = Math.ceil(maxY / 5) * 5 + 5;
                        const safeBot = getPageSafeBottomMm(worksheet.page_settings, maxPage);
                        const targetPage = cursor?.page ?? (candY + 55 > safeBot ? maxPage + 1 : maxPage);
                        const nextY = cursor?.y ?? (candY + 55 > safeBot ? 18 : candY);
                        const base = makeBlankRegion("table", nextY, targetPage);
                        if (cursor) base.x = cursor.x;
                        const reg: Region = {
                          ...base,
                          width: 155,
                          table_name: "ExcelComponent",
                          headers: ["Параметр", "Значение"],
                          column_units: ["", ""],
                          rows: [
                            ["Нагрузка", "10"],
                            ["Коэффициент", "1.25"],
                            ["Итого", "=B1*B2"],
                            ["Статус", '=IF(B3>=12,"OK","CHECK")'],
                          ],
                          excel_inputs: [],
                          excel_outputs: [{ name: "xl_total", cell_range: "B3", unit: "kN" }],
                        };
                        commitWorksheet((prev) => ({ ...prev, regions: [...prev.regions, reg] }), true);
                        setSelectedIds([reg.id]);
                        setCursor(null);
                        showToast("Добавлен живой ExcelComponent");
                      }}
                    >
                      <span>Excel-компонент</span>
                    </button>
                  </div>
                </div>
                <div className="om-rgroup-label">{t("grp.matCreate")}</div>
              </div>

              <span className="om-rgroup-sep" aria-hidden="true" />

              <div className="om-rgroup">
                <div className="om-rgroup-body">
                  <div className="om-rstack om-rstack-2">
                    <button
                      type="button"
                      className="om-rbtn-sm"
                      onClick={() => addRegion("math", "x_sol := lsolve(M, vector(5, 10))")}
                    >
                      <span>{t("mat.addLsolve")}</span>
                    </button>
                    <button
                      type="button"
                      className="om-rbtn-sm"
                      onClick={() => addRegion("math", 'D := READEXCEL("data.xlsx", "Sheet1", "A1:C5")')}
                    >
                      <FileSpreadsheet size={13} />
                      <span>+ READEXCEL</span>
                    </button>
                  </div>
                  <div className="om-rstack om-rstack-2">
                    <button
                      type="button"
                      className="om-rbtn-sm"
                      onClick={() => fileInputRef.current?.click()}
                    >
                      <FolderOpen size={13} />
                      <span>XLSX / CSV...</span>
                    </button>
                    <label className="om-rfield">
                      <span>ORIGIN:</span>
                      <select
                        className="om-rselect om-rselect-sm"
                        value={ps.origin ?? 0}
                        onChange={(e) => updatePageSettings({ origin: Number(e.target.value) }, true)}
                      >
                        <option value={0}>0</option>
                        <option value={1}>1</option>
                      </select>
                    </label>
                  </div>
                </div>
                <div className="om-rgroup-label">{t("grp.matAlgebra")}</div>
              </div>
            </>
          )}

          {activeTab === "plots" && (
            <>
              <div className="om-rgroup">
                <div className="om-rgroup-body">
                  <button
                    type="button"
                    className="om-rbtn-lg"
                    onClick={() => addRegion("plot")}
                  >
                    <LineChart size={24} />
                    <InsertLabel>{t("plot.addXy")}</InsertLabel>
                  </button>
                  <div className="om-rstack om-rstack-2">
                    <button
                      type="button"
                      className="om-rbtn-sm"
                      onClick={() =>
                        addPlotRegion({
                          plot_type: "polar",
                          plot_title: "Полярная диаграмма r(θ)",
                          plot_exprs: ["1 + 0.5 * cos(3 * theta)", "0.8 + 0.3 * sin(2 * theta)"],
                          plot_var: "theta",
                          x_min: "0",
                          x_max: "2*pi",
                          y_label: "r",
                          samples: 180,
                        })
                      }
                    >
                      <Orbit size={14} />
                      <InsertLabel>{t("plot.addPolar")}</InsertLabel>
                    </button>
                    <button
                      type="button"
                      className="om-rbtn-sm"
                      onClick={() =>
                        addPlotRegion({
                          plot_type: "histogram",
                          plot_title: "Гистограмма распределения",
                          plot_exprs: ["sin(x) + 0.35 * cos(3 * x)"],
                          x_min: "0",
                          x_max: "20",
                          x_label: "Значение",
                          y_label: "Частота",
                          samples: 0,
                        })
                      }
                    >
                      <ChartColumn size={14} />
                      <InsertLabel>{t("plot.addHistogram")}</InsertLabel>
                    </button>
                  </div>
                  <div className="om-rstack om-rstack-2">
                    <button
                      type="button"
                      className="om-rbtn-sm"
                      onClick={() =>
                        addPlotRegion({
                          plot_type: "boxplot",
                          plot_title: "Ящик с усами (Boxplot)",
                          plot_exprs: ["sin(x)", "0.7 * cos(2 * x) + 0.5"],
                          x_min: "0",
                          x_max: "12",
                          y_label: "Значение",
                          samples: 80,
                        })
                      }
                    >
                      <ChartColumn size={14} />
                      <InsertLabel>Boxplot</InsertLabel>
                    </button>
                    <button
                      type="button"
                      className="om-rbtn-sm"
                      onClick={() =>
                        addPlotRegion({
                          plot_type: "tornado",
                          plot_title: "Торнадо-диаграмма чувствительности",
                          plot_exprs: [],
                          x_label: "Отклик σ",
                          x_unit: "MPa",
                        })
                      }
                    >
                      <Filter size={14} />
                      <InsertLabel>{t("plot.addTornado")}</InsertLabel>
                    </button>
                  </div>
                </div>
                <div className="om-rgroup-label">{t("grp.plot2d")}</div>
              </div>

              <span className="om-rgroup-sep" aria-hidden="true" />

              <div className="om-rgroup">
                <div className="om-rgroup-body">
                  <button
                    type="button"
                    className="om-rbtn-lg"
                    onClick={() =>
                      addPlotRegion({
                        plot_type: "surface3d",
                        plot_title: "3D Поверхность z(x, y)",
                        plot_exprs: ["sin(sqrt(x^2 + y^2))"],
                        x_min: "-4",
                        x_max: "4",
                        y_min: "-4",
                        y_max: "4",
                        samples: 22,
                        azimuth: 40,
                        elevation: 28,
                      })
                    }
                  >
                    <Box size={24} />
                    <InsertLabel>{t("plot.addSurface")}</InsertLabel>
                  </button>
                  <div className="om-rstack om-rstack-3">
                    <button
                      type="button"
                      className="om-rbtn-sm"
                      onClick={() =>
                        addPlotRegion({
                          plot_type: "contour",
                          plot_title: "Контурная карта z(x, y)",
                          plot_exprs: ["sin(x) * cos(y)"],
                          x_min: "-3",
                          x_max: "3",
                          y_min: "-3",
                          y_max: "3",
                          samples: 22,
                        })
                      }
                    >
                      <Spline size={14} />
                      <InsertLabel>{t("plot.addContour")}</InsertLabel>
                    </button>
                    <button
                      type="button"
                      className="om-rbtn-sm"
                      onClick={() =>
                        addPlotRegion({
                          plot_type: "quiver",
                          plot_title: "Векторное поле V(x, y)",
                          plot_exprs: ["-y / (x^2 + y^2 + 0.6)", "x / (x^2 + y^2 + 0.6)"],
                          x_min: "-3",
                          x_max: "3",
                          y_min: "-3",
                          y_max: "3",
                          x_label: "x",
                          y_label: "y",
                          z_label: "|V|",
                          samples: 13,
                        })
                      }
                    >
                      <MoveUpRight size={14} />
                      <InsertLabel>{t("plot.addQuiver")}</InsertLabel>
                    </button>
                    <button
                      type="button"
                      className="om-rbtn-sm"
                      onClick={() =>
                        addPlotRegion({
                          plot_type: "truss2d",
                          plot_title: "2D МКЭ-ферма (деформации и осевые усилия)",
                          plot_exprs: [],
                          x_label: "x [m]",
                          y_label: "y [m]",
                        })
                      }
                    >
                      <Triangle size={14} />
                      <InsertLabel>{t("plot.addTruss2d")}</InsertLabel>
                    </button>
                  </div>
                </div>
                <div className="om-rgroup-label">{t("grp.plot3d")}</div>
              </div>

              <span className="om-rgroup-sep" aria-hidden="true" />

              <div className="om-rgroup">
                <div className="om-rgroup-body">
                  {(() => {
                    const selectedPlot = worksheet.regions.find(
                      (r) =>
                        r.id === selectedId && r.kind === "plot" && (r.plot_type || "xy") === "xy"
                    );
                    const fallbackPlot =
                      selectedPlot ??
                      [...worksheet.regions]
                        .reverse()
                        .find((r) => r.kind === "plot" && (r.plot_type || "xy") === "xy");
                    const toggleLogAxis = (axis: "log_x" | "log_y") => {
                      if (fallbackPlot) {
                        handleUpdateRegion({
                          ...fallbackPlot,
                          [axis]: !fallbackPlot[axis],
                          x_min:
                            axis === "log_x" &&
                            !fallbackPlot.log_x &&
                            Number(fallbackPlot.x_min) <= 0
                              ? "0.1"
                              : fallbackPlot.x_min,
                        });
                        setSelectedIds([fallbackPlot.id]);
                      } else {
                        addPlotRegion({
                          plot_type: "xy",
                          plot_title: "Логарифмическая АЧХ (график Боде)",
                          plot_exprs: ["1 / sqrt(1 + (x / 1000)^2)"],
                          x_min: "10",
                          x_max: "100000",
                          x_label: "f [Гц]",
                          y_label: "|H(f)|",
                          log_x: axis === "log_x",
                          log_y: axis === "log_y",
                          samples: 140,
                        });
                      }
                    };
                    return (
                      <div className="om-rstack om-rstack-2">
                        <button
                          type="button"
                          className={`om-rbtn-sm ${fallbackPlot?.log_x ? "om-tool-active" : ""}`}
                          title="Переключить логарифмическую шкалу оси X"
                          onClick={() => toggleLogAxis("log_x")}
                        >
                          <MoveHorizontal size={15} /><span>Log X</span>
                        </button>
                        <button
                          type="button"
                          className={`om-rbtn-sm ${fallbackPlot?.log_y ? "om-tool-active" : ""}`}
                          title="Переключить логарифмическую шкалу оси Y"
                          onClick={() => toggleLogAxis("log_y")}
                        >
                          <MoveVertical size={15} /><span>Log Y</span>
                        </button>
                      </div>
                    );
                  })()}
                </div>
                <div className="om-rgroup-label">{t("grp.plotAxes")}</div>
              </div>
            </>
          )}

          {activeTab === "format" && (
            <>
              <div className="om-rgroup">
                <div className="om-rgroup-body">
                  <div className="om-rstack om-rstack-2">
                    <label className="om-rfield">
                      <span>{t("doc.precision")}</span>
                      <select
                        className="om-rselect om-rselect-sm"
                        value={ps.precision}
                        onChange={(e) => updatePageSettings({ precision: Number(e.target.value) }, true)}
                      >
                        {[3, 4, 5, 6].map((n) => (
                          <option key={n} value={n}>
                            {n}
                          </option>
                        ))}
                      </select>
                    </label>
                    <label className="om-rfield">
                      <span>{t("doc.numFormat")}</span>
                      <select
                        className="om-rselect"
                        aria-label="Формат чисел"
                        value={ps.number_format || "general"}
                        onChange={(e) =>
                          updatePageSettings({
                            number_format: e.target.value as
                              | "general"
                              | "fixed"
                              | "scientific"
                              | "engineering",
                          })
                        }
                      >
                        <option value="general">{t("doc.fmtGeneral")}</option>
                        <option value="fixed">{t("doc.fmtFixed")}</option>
                        <option value="scientific">{t("doc.fmtScientific")}</option>
                        <option value="engineering">{t("doc.fmtEngineering")}</option>
                      </select>
                    </label>
                  </div>
                  <div className="om-rstack om-rstack-2">
                    <label className="om-rfield">
                      <span>ORIGIN:</span>
                      <select
                        className="om-rselect om-rselect-sm"
                        value={ps.origin ?? 0}
                        onChange={(e) => updatePageSettings({ origin: Number(e.target.value) }, true)}
                      >
                        <option value={0}>0</option>
                        <option value={1}>1</option>
                      </select>
                    </label>
                    <button
                      type="button"
                      className={`om-rbtn-sm ${ps.show_page_numbers !== false ? "om-tool-active" : ""}`}
                      onClick={() =>
                        updatePageSettings({ show_page_numbers: ps.show_page_numbers === false })
                      }
                    >
                      <span>{t("doc.pageNumbers")}</span>
                    </button>
                  </div>
                </div>
                <div className="om-rgroup-label">{t("grp.fmtNumbers")}</div>
              </div>

              <span className="om-rgroup-sep" aria-hidden="true" />

              <div className="om-rgroup">
                <div className="om-rgroup-body">
                  <div className="om-rstack om-rstack-2">
                    <input
                      className="om-rinput"
                      placeholder="Верх. колонтитул"
                      value={ps.header_text || ""}
                      onChange={(e) => updatePageSettings({ header_text: e.target.value })}
                    />
                    <input
                      className="om-rinput"
                      placeholder="Нижн. колонтитул"
                      value={ps.footer_text || ""}
                      onChange={(e) => updatePageSettings({ footer_text: e.target.value })}
                    />
                  </div>
                  <div className="om-rstack om-rstack-2">
                    <input
                      className="om-rinput"
                      placeholder="Организация"
                      value={ps.gost_stamp.organization || ""}
                      onChange={(e) => updateGostStamp({ organization: e.target.value })}
                    />
                    <input
                      className="om-rinput om-rinput-sm"
                      placeholder="Дата"
                      value={ps.header_date || ""}
                      onChange={(e) => updatePageSettings({ header_date: e.target.value })}
                    />
                  </div>
                </div>
                <div className="om-rgroup-label">{t("grp.fmtHeaders")}</div>
              </div>

              <span className="om-rgroup-sep" aria-hidden="true" />

              <div className="om-rgroup">
                <div className="om-rgroup-body">
                  <button
                    type="button"
                    className="om-rbtn-lg"
                    onClick={() => setShowReportSettings(true)}
                  >
                    <Cog size={24} />
                    <span>{t("doc.reportSettings")}</span>
                  </button>
                </div>
                <div className="om-rgroup-label">{t("grp.fmtStyle")}</div>
              </div>
            </>
          )}

          {activeTab === "export" && (
            <>
              <div className="om-rgroup">
                <div className="om-rgroup-body">
                  <button
                    type="button"
                    className={`om-rbtn-lg ${ps.gost_frame ? "om-tool-active" : ""}`}
                    onClick={() => updatePageSettings({ gost_frame: !ps.gost_frame })}
                  >
                    <Frame size={24} />
                    <span>{t("doc.gostFrame")}</span>
                  </button>
                  <div className="om-rstack om-rstack-2">
                    <button
                      type="button"
                      className={`om-rbtn-sm ${ps.include_title_page ? "om-tool-active" : ""}`}
                      onClick={() =>
                        updatePageSettings({ include_title_page: !ps.include_title_page })
                      }
                    >
                      <span>{t("doc.titlePage")}</span>
                    </button>
                    <button
                      type="button"
                      className="om-rbtn-sm"
                      onClick={() => setShowReportSettings(true)}
                    >
                      <Cog size={13} />
                      <span>{t("doc.reportSettings")}</span>
                    </button>
                  </div>
                  <div className="om-rstack om-rstack-3">
                    <input
                      className="om-rinput om-rinput-xs"
                      placeholder="Шифр ГОСТ"
                      value={ps.gost_stamp.document_code}
                      onChange={(e) => updateGostStamp({ document_code: e.target.value })}
                    />
                    <input
                      className="om-rinput om-rinput-xs"
                      placeholder="Разраб."
                      value={ps.gost_stamp.author}
                      onChange={(e) => updateGostStamp({ author: e.target.value })}
                    />
                    <input
                      className="om-rinput om-rinput-xs"
                      placeholder="Пров."
                      value={ps.gost_stamp.checker}
                      onChange={(e) => updateGostStamp({ checker: e.target.value })}
                    />
                  </div>
                </div>
                <div className="om-rgroup-label">{t("grp.expGost")}</div>
              </div>

              <span className="om-rgroup-sep" aria-hidden="true" />

              <div className="om-rgroup">
                <div className="om-rgroup-body">
                  <button
                    type="button"
                    className="om-rbtn-lg"
                    onClick={() => handleExportFormat("pdf")}
                  >
                    <FileDown size={24} />
                    <span>PDF 2D</span>
                  </button>
                  <button
                    type="button"
                    className="om-rbtn-lg"
                    onClick={() => handleExportFormat("docx")}
                  >
                    <FileText size={24} />
                    <span>DOCX (OMML)</span>
                  </button>
                  <div className="om-rstack om-rstack-2">
                    <button
                      type="button"
                      className="om-rbtn-sm"
                      onClick={() => handleExportFormat("mcdx")}
                    >
                      <span>{t("top.exportMcdx")}</span>
                    </button>
                    <select
                      className="om-rselect"
                      defaultValue=""
                      aria-label="Публикационный экспорт (LaTeX, Markdown, HTML)"
                      onChange={(e) => {
                        const val = e.target.value;
                        if (!val) return;
                        if (val === "__portfolio__") {
                          setShowPortfolio(true);
                        } else if (val === "__gallery__") {
                          void handleDownloadGallery();
                        } else if (val === "__ipynb__") {
                          void handleExportIpynb();
                        } else if (val === "__latex_gost__") {
                          void handleExportLatexProfile("gost");
                        } else if (val === "__latex_ieee__") {
                          void handleExportLatexProfile("ieee");
                        } else if (val === "__bom_docx__") {
                          void handleExportBomDocx();
                        } else if (val === "__signed_pdf__") {
                          void handleExportSignedPdf();
                        } else {
                          void handleExportFormat(val as ExportFormat);
                        }
                        e.target.value = "";
                      }}
                    >
                      <option value="" disabled>
                        {t("top.exportPub")}
                      </option>
                      <option value="xlsx">Excel (.xlsx)</option>
                      <option value="latex">LaTeX (.tex)</option>
                      <option value="__latex_gost__">LaTeX ГОСТ (.tex)</option>
                      <option value="__latex_ieee__">LaTeX IEEE (.tex)</option>
                      <option value="markdown">Markdown (.md)</option>
                      <option value="html">HTML (ГОСТ A4)</option>
                      <option value="python">Python (.py)</option>
                      <option value="matlab">MATLAB / Octave (.m)</option>
                      <option value="__ipynb__">Jupyter Notebook (.ipynb)</option>
                      <option value="bom">Спецификация BOM (XLSX)</option>
                      <option value="__bom_docx__">Спецификация BOM (Word .docx)</option>
                      <option value="__signed_pdf__">PDF со штампом SHA-256 (.pdf)</option>
                      <option value="__portfolio__">Пакет проекта (ZIP)...</option>
                      <option value="__gallery__">Галерея расчётов (HTML)...</option>
                    </select>
                  </div>
                </div>
                <div className="om-rgroup-label">{t("grp.expDocs")}</div>
              </div>

              <span className="om-rgroup-sep" aria-hidden="true" />

              <div className="om-rgroup">
                <div className="om-rgroup-body">
                  <button
                    type="button"
                    className={`om-rbtn-lg ${hasSignoff ? "om-tool-signed" : ""} ${
                      showSignoff ? "om-tool-active" : ""
                    }`}
                    onClick={() => setShowSignoff(true)}
                  >
                    {hasSignoff ? (
                      <Check size={24} />
                    ) : (
                      <ShieldCheck size={24} />
                    )}
                    <span>{t("ctrl.signoff")}</span>
                  </button>
                  <button
                    type="button"
                    className="om-rbtn-lg"
                    onClick={() => setShowCad(true)}
                  >
                    <Boxes size={24} />
                    <span>CAD 3D</span>
                  </button>
                  <button
                    type="button"
                    className="om-rbtn-lg"
                    onClick={() => setShowBatch(true)}
                  >
                    <Layers size={24} />
                    <span>{t("top.batch")}</span>
                  </button>
                </div>
                <div className="om-rgroup-label">{t("grp.expVerify")}</div>
              </div>
            </>
          )}
        </div>
        )}
      </header>

      {recoveryBanner && (
        <div className="om-recovery-banner" role="region" aria-label="Восстановление черновика">
          <span>
            Обнаружена автосохранённая сессия «{recoveryBanner.title}»
            {recoveryBanner.savedAt ? ` (${recoveryBanner.savedAt})` : ""}
          </span>
          <button
            type="button"
            className="om-mini-btn"
            onClick={() => {
              setWorksheet(recoveryBanner.worksheet);
              triggerEvaluate(recoveryBanner.worksheet);
              setRecoveryBanner(null);
              setStatus("Восстановлено из автосейва");
            }}
          >
            Восстановить последний черновик
          </button>
          <button type="button" className="om-mini-btn" onClick={clearAutosave}>
            Скрыть
          </button>
        </div>
      )}

      {searchOpen && (
        <SearchReplaceBar
          inputRef={searchInputRef}
          query={searchQuery}
          replaceValue={searchReplaceValue}
          showReplace={searchReplaceOpen}
          matchCase={searchMatchCase}
          wholeWord={searchWholeWord}
          matchCount={searchMatches.length}
          activeIdx={searchIdx}
          replaceNote={searchReplaceNote}
          onQueryChange={(q) => {
            setSearchQuery(q);
            setSearchIdx(0);
            setSearchReplaceNote(null);
          }}
          onReplaceChange={setSearchReplaceValue}
          onToggleReplace={() => setSearchReplaceOpen((v) => !v)}
          onToggleMatchCase={() => setSearchMatchCase((v) => !v)}
          onToggleWholeWord={() => setSearchWholeWord((v) => !v)}
          onPrev={() => jumpToSearchMatch(searchIdx - 1)}
          onNext={() => jumpToSearchMatch(searchIdx + 1)}
          onReplaceOne={handleReplaceOne}
          onReplaceAll={handleReplaceAll}
          onClose={() => {
            setSearchOpen(false);
            setSearchQuery("");
            setSearchReplaceNote(null);
          }}
        />
      )}

      {showErrorsPanel && errorRegions.length > 0 && (
        <div className="om-error-drawer" role="region" aria-label="Навигация по ошибкам расчёта">
          <div className="om-error-drawer-head">
            <strong>{t("errors.title")} ({errorRegions.length})</strong>
            <div className="om-error-drawer-nav">
              <button
                type="button"
                className="om-mini-btn"
                onClick={() => jumpToError(activeErrorIdx - 1)}
              >
                {t("errors.prev")}
              </button>
              <button
                type="button"
                className="om-mini-btn"
                onClick={() => jumpToError(activeErrorIdx + 1)}
              >
                {t("errors.next")}
              </button>
              <button
                type="button"
                className="om-mini-btn"
                onClick={() => setShowErrorsPanel(false)}
              >
                ✕
              </button>
            </div>
          </div>
          <div className="om-error-drawer-list">
            {errorRegions.map((errReg, idx) => {
              const title =
                errReg.expression ||
                errReg.plot_title ||
                errReg.program_target ||
                errReg.table_name ||
                errReg.id;
              return (
                <button
                  key={errReg.id}
                  type="button"
                  className={`om-error-row ${selectedId === errReg.id ? "om-error-row-active" : ""}`}
                  onClick={() => jumpToError(idx)}
                >
                  <span className="om-error-row-loc">Стр. {errReg.page || 1}</span>
                  <code className="om-error-row-expr">{title.slice(0, 40)}</code>
                  <span className="om-error-row-msg">{errReg.result?.error || "Ошибка вычисления"}</span>
                </button>
              );
            })}
          </div>
        </div>
      )}

      {a4OverlapInfo && a4OverlapInfo.count > 0 && (
        <div
          className="om-overlap-banner"
          role="region"
          aria-label="Наложения блоков A4"
          data-testid="a4-overlap-banner"
        >
          <span>
            <strong>{t("a4.foundPrefix")}</strong> {a4OverlapInfo.count}
          </span>
          <div className="om-overlap-banner-actions">
            <button
              type="button"
              className="om-mini-btn om-btn-primary"
              onClick={handleFixA4Overlaps}
            >
              {t("a4.fixBtn")}
            </button>
            <button
              type="button"
              className="om-mini-btn"
              onClick={() => setA4OverlapInfo(null)}
            >
              ✕
            </button>
          </div>
        </div>
      )}

      {showLintPanel && lintReport && (
        <div className="om-lint-drawer" role="region" aria-label="Результаты проверки листа (Lint)">
          <div className="om-error-drawer-head">
            <div className="om-lint-summary">
              <strong>{t("lint.title")}</strong>{" "}
              {lintReport.error_count === 0 && lintReport.warning_count === 0 ? (
                <span className="om-lint-ok">{t("lint.passed")}</span>
              ) : (
                <span>
                  <span className="om-lint-err-cnt">{t("lint.errors")} {lintReport.error_count}</span> ·{" "}
                  <span className="om-lint-warn-cnt">{t("lint.warnings")} {lintReport.warning_count}</span>
                </span>
              )}
            </div>
            <div className="om-error-drawer-nav">
              <button
                type="button"
                className={`om-mini-btn ${lintFilter === "all" ? "om-mini-btn-active" : ""}`}
                onClick={() => setLintFilter("all")}
              >
                {t("lint.all")} ({lintReport.issues.length})
              </button>
              <button
                type="button"
                className={`om-mini-btn ${lintFilter === "error" ? "om-mini-btn-active" : ""}`}
                onClick={() => setLintFilter("error")}
              >
                Error ({lintReport.error_count})
              </button>
              <button
                type="button"
                className={`om-mini-btn ${lintFilter === "warning" ? "om-mini-btn-active" : ""}`}
                onClick={() => setLintFilter("warning")}
              >
                Warning ({lintReport.warning_count})
              </button>
              <button type="button" className="om-mini-btn" onClick={handleRunLint}>
                {t("lint.refresh")}
              </button>
              <button
                type="button"
                className="om-mini-btn"
                onClick={() => setShowLintPanel(false)}
              >
                ✕
              </button>
            </div>
          </div>
          {lintReport.issues.length > 0 && (
            <div className="om-error-drawer-list">
              {[...lintReport.issues]
                .filter((it) => lintFilter === "all" || it.severity === lintFilter)
                .sort((a, b) => (a.severity === "error" ? 0 : 1) - (b.severity === "error" ? 0 : 1))
                .map((issue, idx) => (
                  <button
                    key={`${issue.code}_${issue.region_id}_${idx}`}
                    type="button"
                    className={`om-lint-row om-lint-${issue.severity}`}
                    onClick={() => jumpToRegionById(issue.region_id)}
                  >
                    <span className={`om-lint-sev-badge om-sev-${issue.severity}`}>
                      {issue.severity.toUpperCase()}
                    </span>
                    <code className="om-lint-code">{issue.code}</code>
                    <span className="om-error-row-loc">{t("vars.colPage")} {issue.page}</span>
                    <span className="om-lint-msg">{issue.message}</span>
                    {issue.suggestion && (
                      <span className="om-lint-hint">{t("lint.hint")} {issue.suggestion}</span>
                    )}
                  </button>
                ))}
            </div>
          )}
        </div>
      )}

      {!reportMode && (
        <SheetTabsBar
          tabs={sheetTabMetas}
          activeTabId={activeSheetTabId}
          onSelectTab={handleSelectSheetTab}
          onNewTab={handleNewSheetTab}
          onDuplicateTab={handleDuplicateSheetTab}
          onCloseTab={handleCloseSheetTab}
          onCompareTabs={handleCompareOpenTabs}
        />
      )}

      {!reportMode && selectedIds.length >= 2 && (
        <div
          className="om-align-toolbar"
          role="toolbar"
          aria-label="Выравнивание выделенных блоков"
        >
          <span className="om-align-count">
            {t("align.selected")}: <strong>{selectedIds.length}</strong>
          </span>
          <button
            type="button"
            className="om-mini-btn"
            onClick={() => handleAlignSelected("left")}
          >
            {t("align.left")}
          </button>
          <button
            type="button"
            className="om-mini-btn"
            onClick={() => handleAlignSelected("top")}
          >
            {t("align.top")}
          </button>
          <button
            type="button"
            className="om-mini-btn"
            disabled={selectedIds.length < 3}
            title="Равномерно распределить выбранные блоки по вертикали (Y)"
            onClick={handleDistributeSelectedY}
          >
            {t("doc.distributeY")}
          </button>
          <button
            type="button"
            className="om-mini-btn"
            title="Привязать координаты выбранных блоков к шагу сетки"
            onClick={handleSnapSelectedToGrid}
          >
            {t("align.snapGrid")}
          </button>
        </div>
      )}

      <div className="om-workspace">
        {!reportMode && (
          <UnitsPalette
            onInsertLatex={handleInsertLatex}
            selectedRegions={selectedRegions}
            onInsertSnippet={handleInsertSnippet}
          />
        )}
        <MathCanvas
          onVisiblePageChange={setCurrentPage}
          worksheet={worksheet}
          selectedIds={reportMode ? [] : selectedIds}
          searchMatchIds={reportMode ? [] : searchMatchIds}
          autoFocusId={reportMode ? null : autoFocusId}
          cursor={reportMode ? null : cursor}
          zoom={zoom}
          minPages={minPages}
          showRulers={showRulers && !reportMode}
          lockLayout={lockLayout}
          overlapIds={a4OverlapInfo?.regionIds ?? []}
          upstreamIds={reportMode ? [] : [...dependencyChain.upstreamIds]}
          downstreamIds={reportMode ? [] : [...dependencyChain.downstreamIds]}
          sliderRegionIds={reportMode ? undefined : sliderRegionIds}
          onToggleSlider={reportMode ? undefined : handleToggleSlider}
          onOpenContextMenu={reportMode ? undefined : setContextMenu}
          onZoomChange={setZoom}
          onSelect={handleSelect}
          onSelectMany={(ids) => {
            setSelectedIds(ids);
            if (ids.length > 0) setCursor(null);
          }}
          onSetCursor={handleSetCursor}
          onCreateAt={handleCreateAt}
          onUpdateRegion={handleUpdateRegion}
          onMoveRegions={handleMoveRegions}
          onDuplicateRegion={handleDuplicateRegion}
          onDeleteRegion={handleDeleteRegion}
          onFocusMathField={handleFocusMathField}
          onToggleAreaLock={async (areaId, password, shouldLock) => {
            const areaReg = worksheet.regions.find((r) => r.id === areaId && r.kind === "area");
            const nextWs = shouldLock
              ? await lockWorksheetArea(worksheet, areaId, password, Boolean(areaReg?.area_hide_on_export ?? true))
              : await unlockWorksheetArea(worksheet, areaId, password);
            commitWorksheet(() => nextWs, true);
            showToast(shouldLock ? "Область защищена (AES-256-GCM)" : "Область разблокирована");
          }}
          onTriggerControl={(regionId, action, value) => {
            const reqTabId = activeSheetTabIdRef.current;
            const reqRev = docRevisionRef.current;
            const reqEpoch = controlRequestSeqRef.current.__tabEpoch ?? 0;
            const ctrlKey = `${reqTabId}::${regionId}`;
            const nextSeq = (controlRequestSeqRef.current.__globalSeq ?? 0) + 1;
            controlRequestSeqRef.current.__globalSeq = nextSeq;
            controlRequestSeqRef.current[ctrlKey] = nextSeq;
            const abortMap = typeof controlAbortMapRef !== "undefined" ? controlAbortMapRef.current : null;
            if (abortMap && abortMap[ctrlKey]) {
              abortMap[ctrlKey].abort();
            }
            const ac = typeof AbortController !== "undefined" ? new AbortController() : undefined;
            if (ac && abortMap) {
              abortMap[ctrlKey] = ac;
            }
            void triggerWorksheetControl(worksheet, regionId, action, value, ac?.signal)
              .then((nextWs) => {
                // Discard stale response if aborted, epoch/tab changed (even A -> B -> A), or newer control seq exists
                if (
                  ac?.signal.aborted ||
                  activeSheetTabIdRef.current !== reqTabId ||
                  (controlRequestSeqRef.current.__tabEpoch ?? 0) !== reqEpoch ||
                  controlRequestSeqRef.current[ctrlKey] !== nextSeq
                ) {
                  return;
                }
                if (abortMap && abortMap[ctrlKey] === ac) {
                  delete abortMap[ctrlKey];
                }
                if (docRevisionRef.current === reqRev) {
                  docRevisionRef.current += 1;
                  isDirtyRef.current = true;
                  setWorksheet(nextWs);
                  setStatus("Пересчитано");
                  return;
                }
                // User edited other regions while control script ran: merge ONLY this control's updated value and re-evaluate
                const updatedCtrl = nextWs.regions.find((r) => r.id === regionId);
                if (!updatedCtrl) return;
                commitWorksheet(
                  (prev) => ({
                    ...prev,
                    regions: prev.regions.map((r) =>
                      r.id === regionId
                        ? {
                            ...r,
                            control_value: updatedCtrl.control_value,
                            result: updatedCtrl.result,
                          }
                        : r
                    ),
                  }),
                  false
                );
              })
              .catch((err) => {
                if (
                  ac?.signal.aborted ||
                  activeSheetTabIdRef.current !== reqTabId ||
                  (controlRequestSeqRef.current.__tabEpoch ?? 0) !== reqEpoch ||
                  controlRequestSeqRef.current[ctrlKey] !== nextSeq
                ) {
                  return;
                }
                showToast(err instanceof Error ? err.message : "Ошибка скрипта контрола");
              });
          }}
        />
        {showVariables && !reportMode && (
          <VariablesDrawer
            regions={worksheet.regions}
            selectedId={selectedId}
            numberFormat={ps.number_format || "general"}
            precision={ps.precision || 4}
            onSelectRegion={focusAndScrollToRegion}
            onNotify={showToast}
            onClose={() => setShowVariables(false)}
          />
        )}
        {showChecks && !reportMode && (
          <ChecksDrawer
            worksheet={worksheet}
            selectedId={selectedId}
            onSelectRegion={focusAndScrollToRegion}
            onClose={() => setShowChecks(false)}
          />
        )}
        {showOutline && !reportMode && (
          <OutlineDrawer
            regions={worksheet.regions}
            selectedId={selectedId}
            onSelectRegion={focusAndScrollToRegion}
            onToggleArea={handleToggleAreaCollapsed}
            onSetAllAreasCollapsed={handleSetAllAreasCollapsed}
            onClose={() => setShowOutline(false)}
          />
        )}
        {splitPdf && !reportMode && (
          <PdfSplitPane worksheet={worksheet} onClose={() => setSplitPdf(false)} />
        )}
      </div>

      {!reportMode && (
        <footer className="om-statusbar" aria-label="Навигация по страницам">
          <div className="om-statusbar-left">
            <button
              type="button"
              className="om-mini-btn"
              disabled={currentPage <= 1}
              aria-label="Предыдущая страница"
              title={t("nav.prevPage")}
              onClick={() => scrollToPage(currentPage - 1)}
            >
              <ChevronUp size={13} />
            </button>
            <label className="om-inline-field">
              <span>{t("nav.page")}:</span>
              <select
                aria-label="Перейти на страницу"
                className="om-statusbar-select"
                value={currentPage}
                onChange={(e) => scrollToPage(Number(e.target.value))}
              >
                {Array.from({ length: totalPages }, (_, i) => i + 1).map((p) => (
                  <option key={p} value={p}>
                    {p} {t("nav.of")} {totalPages}
                  </option>
                ))}
              </select>
            </label>
            <button
              type="button"
              className="om-mini-btn"
              disabled={currentPage >= totalPages}
              aria-label="Следующая страница"
              title={t("nav.nextPage")}
              onClick={() => scrollToPage(currentPage + 1)}
            >
              <ChevronDown size={13} />
            </button>
          </div>
          <div className="om-statusbar-right">
            <span>
              {worksheet.regions.length} {lang === "en" ? "blocks" : blockPlural === "one" ? "блок" : blockPlural === "few" ? "блока" : "блоков"}
            </span>
            {selectedIds.length === 1 &&
              (dependencyChain.upstreamIds.size > 0 || dependencyChain.downstreamIds.size > 0) && (
                <>
                  <span className="om-sb-sep" aria-hidden="true" />
                  <button
                    type="button"
                    className="om-statusbar-btn om-dep-chip"
                    data-testid="dep-chain-status"
                    title="Зависимости выбранного блока (предки ← / потомки →). Нажмите для открытия графа."
                    onClick={() => setShowDepGraph(true)}
                  >
                    ←{dependencyChain.upstreamIds.size} →{dependencyChain.downstreamIds.size}
                  </button>
                </>
              )}
            <span className="om-sb-sep" aria-hidden="true" />
            <span data-testid="eval-telemetry">
              {lastEvalMs !== null ? `${lastEvalMs} ms · ` : ""}
              {formulaCount}{" "}
              {lang === "en" ? "eqs" : plural === "one" ? "формула" : plural === "few" ? "формулы" : "формул"}
            </span>
            <span className="om-sb-sep" aria-hidden="true" />
            <span className="om-zoom-level"><Scaling size={13} />{Math.round(zoom * 100)}%</span>
            <button
              type="button"
              className="om-statusbar-btn"
              aria-label="Переключить зум По ширине A4 / 100%"
              title="Переключить масштаб: По ширине листа A4 / 100%"
              onClick={() => {
                if (Math.abs(zoom - 1.0) > 0.02) {
                  setZoom(1.0);
                } else {
                  const scroller = document.querySelector(".om-canvas-scroll");
                  const avail = scroller ? scroller.clientWidth - 72 : window.innerWidth - 280;
                  const target = Math.max(0.75, Math.min(1.4, Number((avail / 794).toFixed(2))));
                  setZoom(Math.abs(target - 1.0) < 0.03 ? 1.15 : target);
                }
              }}
            >
              {Math.abs(zoom - 1.0) > 0.02 ? "100%" : t("nav.fitWidth")}
            </button>
            <span className="om-sb-sep" aria-hidden="true" />
            <button
              type="button"
              data-testid="lock-layout-btn"
              className={`om-statusbar-btn ${lockLayout ? "om-statusbar-btn-active" : ""}`}
              aria-pressed={lockLayout}
              aria-label="Закрепить макет листа (Lock Layout)"
              title="Закрепить макет A4: запретить случайное перетаскивание и сдвиг стрелками, оставив редактирование формул"
              onClick={() => {
                setLockLayout((prev) => {
                  const next = !prev;
                  showToast(
                    next
                      ? "Макет закреплён — блоки защищены от сдвига"
                      : "Макет разблокирован"
                  );
                  return next;
                });
              }}
            >
              {lockLayout ? <Lock size={12} /> : <Unlock size={12} />}
              <span>{lockLayout ? t("doc.layoutLocked") : t("doc.lockLayout")}</span>
            </button>
            <span className="om-sb-sep" aria-hidden="true" />
            <span className="om-status">{displayStatus}</span>
            <span className="om-sb-sep" aria-hidden="true" />
            <button
              type="button"
              className="om-statusbar-btn"
              aria-label="Диагностика системы / О программе"
              title={t("doctor.statusBtn")}
              onClick={() => setShowDoctor(true)}
            >
              <Stethoscope size={12} />
              <span>{t("doctor.statusBtn")}</span>
            </button>
          </div>
        </footer>
      )}

      {showBatch && (
        <BatchVariantsModal
          worksheet={worksheet}
          onApplyVariant={(updatedWs, variantName) => {
            setPast((h) => [...h.slice(-49), worksheet]);
            setFuture([]);
            setWorksheet(updatedWs);
            triggerEvaluate(updatedWs);
            setStatus(`Применён вариант: ${variantName}`);
            showToast(`Применён вариант: ${variantName}`);
          }}
          onClose={() => setShowBatch(false)}
        />
      )}
      {showCad && (
        <CadSyncModal
          worksheet={worksheet}
          onApplyWorksheet={(updated, summary) => {
            setPast((h) => [...h.slice(-49), worksheet]);
            setFuture([]);
            setWorksheet(updated);
            setStatus(summary);
          }}
          onClose={() => setShowCad(false)}
        />
      )}
      {showHotkeys && <HotkeysModal onClose={() => setShowHotkeys(false)} />}
      {showDiff && (
        <DiffModal
          worksheet={worksheet}
          examples={examples}
          openTabs={otherOpenTabs}
          initialBaseline={
            diffTabBaseline
              ? diffTabBaseline
              : diffUsesSnapshot && snapshotBaseline
                ? {
                    worksheet: snapshotBaseline.worksheet,
                    label: `Снимок Вариант А (${snapshotBaseline.savedAt})`,
                  }
                : null
          }
          onClose={() => {
            setShowDiff(false);
            setDiffUsesSnapshot(false);
            setDiffTabBaseline(null);
          }}
        />
      )}
      {showHandbook && (
        <HandbookModal
          onInsertFunction={(fn) => {
            handlePickCatalogFunction(fn);
            showToast(`Вставлена функция: ${fn.name}`);
          }}
          onClose={() => setShowHandbook(false)}
        />
      )}
      {showMatrixEditor && (
        <MatrixEditorModal
          onInsertExpression={(expr) => {
            addRegion("math", expr);
            showToast("Матрица вставлена на лист");
          }}
          onClose={() => setShowMatrixEditor(false)}
        />
      )}
      {showSymbolsPalette && !reportMode && (
        <MathSymbolsPalette
          onInsert={handleInsertMathSymbol}
          onClose={() => setShowSymbolsPalette(false)}
        />
      )}
      {showQuickUnits && !reportMode && (
        <QuickUnitsPopover
          hasSelectedMath={Boolean(
            selectedId && worksheet.regions.some((r) => r.id === selectedId && r.kind === "math")
          )}
          onInsertUnit={handleInsertQuickUnit}
          onClose={() => setShowQuickUnits(false)}
        />
      )}
      {showExamplesGallery && (
        <ExamplesGalleryModal
          examples={examples}
          onOpenCurrent={handleLoadExampleById}
          onOpenNewTab={handleOpenExampleInNewTab}
          onClose={() => setShowExamplesGallery(false)}
        />
      )}
      {showFitsCalc && (
        <FitsCalculatorModal
          onInsertExpression={(expr) => {
            addRegion("math", expr);
            showToast("Формула посадки ГОСТ 25346 вставлена на лист");
          }}
          onClose={() => setShowFitsCalc(false)}
        />
      )}
      {showMohrCircle && (
        <MohrCircleModal
          onInsertExpression={(expr) => {
            addRegion("math", expr);
            showToast("Формула Круга Мора вставлена на лист");
          }}
          onClose={() => setShowMohrCircle(false)}
        />
      )}
      {showSectionCalc && (
        <SectionCalculatorModal
          onInsertExpression={(expr) => {
            addRegion("math", expr);
            showToast("Характеристика сечения вставлена на лист");
          }}
          onClose={() => setShowSectionCalc(false)}
        />
      )}
      {showBeamWizard && (
        <BeamWizardModal
          onInsertExpression={(expr) => {
            addRegion("math", expr);
            showToast("Формула изгибающего момента балки вставлена на лист");
          }}
          onClose={() => setShowBeamWizard(false)}
        />
      )}
      {showJointWizard && (
        <JointWizardModal
          onInsertExpression={(expr) => {
            addRegion("math", expr);
            showToast("Формула соединения СП 16 вставлена на лист");
          }}
          onClose={() => setShowJointWizard(false)}
        />
      )}
      {showGearWizard && (
        <GearWizardModal
          onInsertExpression={(expr) => {
            addRegion("math", expr);
            showToast("Формула межосевого расстояния передачи вставлена на лист");
          }}
          onClose={() => setShowGearWizard(false)}
        />
      )}
      {showSpringWizard && (
        <SpringWizardModal
          onInsertExpression={(expr) => {
            addRegion("math", expr);
            showToast("Формула жёсткости пружины вставлена на лист");
          }}
          onClose={() => setShowSpringWizard(false)}
        />
      )}
      {showPipeWizard && (
        <PipeFlowWizardModal
          onInsertExpression={(expr) => {
            addRegion("math", expr);
            showToast("Формула перепада давления Дарси–Вейсбаха вставлена на лист");
          }}
          onClose={() => setShowPipeWizard(false)}
        />
      )}
      {showBearingWizard && (
        <BearingWizardModal
          onInsertExpression={(expr) => {
            addRegion("math", expr);
            showToast("Формула ресурса подшипника ISO 281 вставлена на лист");
          }}
          onClose={() => setShowBearingWizard(false)}
        />
      )}
      {showQuickStart && (
        <QuickStartModal
          examplesCount={examples.length}
          functionsCount={ENGINEERING_FUNCTIONS.length}
          onAction={(action: QuickStartActionId) => {
            switch (action) {
              case "fits": setShowFitsCalc(true); break;
              case "mohr": setShowMohrCircle(true); break;
              case "section": setShowSectionCalc(true); break;
              case "beam": setShowBeamWizard(true); break;
              case "joint": setShowJointWizard(true); break;
              case "gear": setShowGearWizard(true); break;
              case "spring": setShowSpringWizard(true); break;
              case "pipe": setShowPipeWizard(true); break;
              case "bearing": setShowBearingWizard(true); break;
              case "matrix": setShowMatrixEditor(true); break;
              case "optimize": setShowOptimize(true); break;
              case "batch": setShowBatch(true); break;
              case "calculator": setShowCalculator(true); break;
              case "depGraph": setShowDepGraph(true); break;
              case "audit": setShowAudit(true); break;
              case "sheetTests": setShowSheetTests(true); break;
              case "a4Check": handleCheckA4Layout(); break;
              case "sensitivity": setShowSensitivity(true); break;
              case "examplesGallery": setShowExamplesGallery(true); break;
              case "handbook": setShowHandbook(true); break;
              case "doctor": setDoctorAutoVerify(false); setShowDoctor(true); break;
              case "units": setShowUnitConverter(true); break;
              case "cmdPalette": setShowCommandPalette(true); break;
              case "hotkeys": setShowHotkeys(true); break;
            }
          }}
          onClose={() => setShowQuickStart(false)}
        />
      )}
      {showSheetTests && (
        <SheetTestModal worksheet={worksheet} onClose={() => setShowSheetTests(false)} />
      )}
      {showDoctor && (
        <DoctorModal
          autoRunVerify={doctorAutoVerify}
          onClose={() => {
            setShowDoctor(false);
            setDoctorAutoVerify(false);
          }}
        />
      )}
      {showCalculator && (
        <CalculatorFormModal
          worksheet={worksheet}
          onApplyWorksheet={(updatedWs) => {
            setPast((h) => [...h.slice(-49), worksheet]);
            setFuture([]);
            setWorksheet(updatedWs);
            setStatus("Параметры из калькулятора применены к листу");
            showToast("Параметры калькулятора применены к листу");
          }}
          onClose={() => setShowCalculator(false)}
        />
      )}
      {showAudit && (
        <AuditModal
          worksheet={worksheet}
          onJumpToRegion={focusAndScrollToRegion}
          onClose={() => setShowAudit(false)}
        />
      )}
      {showSignoff && (
        <SignoffModal
          worksheet={worksheet}
          onSigned={(updatedWs) => {
            setWorksheet(updatedWs);
            setStatus("Лист подписан (SHA-256)");
          }}
          onClose={() => setShowSignoff(false)}
        />
      )}
      {showNewSheet && (
        <NewSheetModal
          onCreated={(ws, tplName) => {
            cancelPendingEval();
            setPast((h) => [...h.slice(-49), worksheet]);
            setFuture([]);
            setWorksheet(ws);
            setSelectedIds([]);
            setMinPages(1);
            setCurrentPage(1);
            setStatus(`Создан лист (${tplName})`);
          }}
          onOpenFilePicker={() => fileInputRef.current?.click()}
          onClose={() => setShowNewSheet(false)}
        />
      )}
      {showSensitivity && (
        <SensitivityModal
          worksheet={worksheet}
          onInsertTornadoPlot={handleInsertTornadoPlot}
          onClose={() => setShowSensitivity(false)}
        />
      )}
      {showUnitConverter && (
        <UnitConverterModal
          onInsertExpression={handleInsertConvertedUnit}
          onClose={() => setShowUnitConverter(false)}
        />
      )}
      {showCommandPalette && (
        <CommandPalette
          actions={commandActions}
          examples={examples}
          onLoadExample={(exId) => void handleLoadExampleById(exId)}
          onPickFunction={handlePickCatalogFunction}
          onClose={() => setShowCommandPalette(false)}
        />
      )}
      {showPortfolio && (
        <PortfolioModal
          currentWorksheet={worksheet}
          onClose={() => setShowPortfolio(false)}
        />
      )}
      {showReportSettings && (
        <ReportSettingsModal
          pageSettings={ps}
          worksheetTitle={worksheet.title}
          onApply={(nextPs) => {
            updatePageSettings(nextPs, true);
            setStatus("Настройки отчёта и ГОСТ применены");
          }}
          onClose={() => setShowReportSettings(false)}
        />
      )}
      {showOptimize && (
        <OptimizeModal
          worksheet={worksheet}
          onApplyWorksheet={(updated, summary) => {
            setPast((h) => [...h.slice(-49), worksheet]);
            setFuture([]);
            setWorksheet(updated);
            triggerEvaluate(updated);
            setStatus(summary);
          }}
          onClose={() => setShowOptimize(false)}
        />
      )}
      {showDepGraph && (
        <DependencyGraphModal
          worksheet={worksheet}
          onJumpToRegion={focusAndScrollToRegion}
          onClose={() => setShowDepGraph(false)}
        />
      )}
      {contextMenu && (
        <ContextMenu
          menu={contextMenu}
          numberFormat={ps.number_format || "general"}
          precision={ps.precision || 4}
          onClose={() => setContextMenu(null)}
          onInsertAt={handleContextInsertAt}
          onDuplicate={handleDuplicateRegion}
          onDelete={handleDeleteRegion}
          onCopyLatex={handleCopyLatex}
          onCopyValue={handleCopyValue}
          onToggleSubstitution={handleToggleSubstitution}
          onToggleSlider={handleToggleSlider}
          onSetNumberFormat={(fmt) => {
            updatePageSettings({ ...ps, number_format: fmt }, true);
            showToast(`Формат чисел: ${fmt}`);
          }}
          onSetPrecision={(prec) => {
            updatePageSettings({ ...ps, precision: prec }, true);
            showToast(`Точность: ${prec} знаков`);
          }}
          onSetResultUnit={(reg, unit) => {
            handleUpdateRegion({ ...reg, result_unit: unit }, true);
            showToast(unit ? `Единицы результата: ${unit}` : "Единицы сброшены");
          }}
          onAlignRegion={(reg, mode) => {
            const step = ps.grid_step_mm || 5;
            const minX = ps.gost_frame ? 27 : 10;
            const nextX = mode === "left" ? minX : Math.max(minX, Math.round(reg.x / step) * step);
            const nextY = mode === "grid" ? Math.max(10, Math.round(reg.y / step) * step) : reg.y;
            handleUpdateRegion({ ...reg, x: nextX, y: nextY }, true);
            showToast(mode === "left" ? "Выровнено по левому краю" : "Выровнено по сетке");
          }}
          onShowDependencies={() => setShowDepGraph(true)}
          onUpdateRegionDirect={(updated) => handleUpdateRegion(updated, true)}
          onExportPlot={(reg, format) => {
            const svg = reg.result?.plot_svg;
            if (!svg) {
              showToast("Сначала постройте график");
              return;
            }
            const nameBase = (reg.plot_title || "plot").replace(/[^A-Za-zА-Яа-я0-9_-]+/g, "_");
            if (format === "svg") {
              const blob = new Blob([svg], { type: "image/svg+xml;charset=utf-8" });
              const url = URL.createObjectURL(blob);
              const a = document.createElement("a");
              a.href = url;
              a.download = `${nameBase}.svg`;
              a.click();
              setTimeout(() => URL.revokeObjectURL(url), 1000);
              showToast("График сохранён в SVG");
            } else {
              const svgBlob = new Blob([svg], { type: "image/svg+xml;charset=utf-8" });
              const url = URL.createObjectURL(svgBlob);
              const img = new Image();
              img.onload = () => {
                const canvas = document.createElement("canvas");
                const scale = 2;
                canvas.width = (img.naturalWidth || 640) * scale;
                canvas.height = (img.naturalHeight || 400) * scale;
                const ctx = canvas.getContext("2d");
                if (ctx) {
                  ctx.fillStyle = "#ffffff";
                  ctx.fillRect(0, 0, canvas.width, canvas.height);
                  ctx.drawImage(img, 0, 0, canvas.width, canvas.height);
                  const a = document.createElement("a");
                  a.href = canvas.toDataURL("image/png");
                  a.download = `${nameBase}.png`;
                  a.click();
                  showToast("График сохранён в PNG");
                }
                URL.revokeObjectURL(url);
              };
              img.onerror = () => {
                URL.revokeObjectURL(url);
                showToast("Не удалось конвертировать график в PNG");
              };
              img.src = url;
            }
          }}
          onTableAction={(reg, action) => {
            const headers = [...(reg.headers || ["C1"])];
            const units = [...(reg.column_units || headers.map(() => ""))];
            const rows = (reg.rows || []).map((r) => [...r]);
            if (action === "addRow") {
              rows.push(headers.map(() => "0"));
              handleUpdateRegion({ ...reg, rows }, true);
              showToast("Строка добавлена");
            } else if (action === "delRow" && rows.length > 1) {
              rows.pop();
              handleUpdateRegion({ ...reg, rows }, true);
              showToast("Строка удалена");
            } else if (action === "addCol") {
              headers.push(`C${headers.length + 1}`);
              units.push("");
              const nextRows = rows.map((r) => [...r, "0"]);
              handleUpdateRegion({ ...reg, headers, column_units: units, rows: nextRows }, true);
              showToast("Столбец добавлен");
            } else if (action === "delCol" && headers.length > 1) {
              headers.pop();
              units.pop();
              const nextRows = rows.map((r) => r.slice(0, headers.length));
              handleUpdateRegion({ ...reg, headers, column_units: units, rows: nextRows }, true);
              showToast("Столбец удалён");
            } else if (action === "copyTsv") {
              const tsv = [headers.join("\t"), ...rows.map((r) => r.join("\t"))].join("\n");
              void navigator.clipboard?.writeText(tsv);
              showToast("Таблица скопирована (TSV для Excel)");
            }
          }}
        />
      )}
      {toastMessage && (
        <div className="om-toast" role="status" aria-live="polite" data-testid="om-toast">
          {toastMessage}
        </div>
      )}
    </div>
    </I18nContext.Provider>
  );
};
