import React, { createContext, useContext } from "react";

export type Lang = "ru" | "en";

const DICT: Record<string, { ru: string; en: string }> = {
  "calc.ready": { ru: "Расчет актуален", en: "Up to date" },
  "calc.running": { ru: "Пересчет", en: "Calculating" },
  "calc.failed": { ru: "Сбой расчета", en: "Calculation failed" },
  "calc.empty": { ru: "Нет данных", en: "No data" },
  // Top bar
  "top.newSheet": { ru: "+ Новый", en: "+ New" },
  "top.examplesPlaceholder": { ru: "Инженерные примеры...", en: "Engineering examples..." },
  "top.examplesGallery": { ru: "Каталог", en: "Gallery" },
  "top.import": { ru: "Импорт .mcdx/.ipynb/.sm/.m/.xlsx/.csv", en: "Import .mcdx/.ipynb/.sm/.m/.xlsx/.csv" },
  "top.exportMcdx": { ru: "Экспорт .mcdx", en: "Export .mcdx" },
  "top.exportPub": { ru: "Публикация...", en: "Publish..." },
  "top.batch": { ru: "Пакет вариантов", en: "Batch Variants" },
  "top.quickStart": { ru: "Обзор", en: "Hub" },
  "top.hotkeys": { ru: "Шпаргалка горячих клавиш", en: "Keyboard Shortcuts" },
  "top.themeToggle": { ru: "Переключить тему интерфейса", en: "Toggle UI Theme" },
  "top.langToggle": { ru: "Переключить язык интерфейса (RU / EN)", en: "Switch interface language (RU / EN)" },

  // Ribbon tabs
  "tab.file": { ru: "Файл", en: "File" },
  "tab.document": { ru: "Документ", en: "Document" },
  "tab.math": { ru: "Математика", en: "Math" },
  "tab.matrices": { ru: "Матрицы и таблицы", en: "Matrices & Tables" },
  "tab.plots": { ru: "Графики", en: "Plots" },
  "tab.format": { ru: "Формат", en: "Format" },
  "tab.export": { ru: "ЕСКД и экспорт", en: "GOST & Export" },

  // Ribbon group captions
  "grp.fileCalc": { ru: "Расчёт", en: "Worksheet" },
  "grp.fileExamples": { ru: "Примеры и обзор", en: "Examples & Hub" },
  "grp.fileExchange": { ru: "Обмен и ревизии", en: "Exchange & Diff" },
  "grp.fileSystem": { ru: "Система", en: "System" },
  "grp.mathRegions": { ru: "Регионы", en: "Regions" },
  "grp.mathSymbols": { ru: "Символы и единицы", en: "Symbols & Units" },
  "grp.mathFuncs": { ru: "Функции и ГОСТ", en: "Functions & GOST" },
  "grp.mathWizards": { ru: "Инженерные расчёты", en: "Engineering" },
  "grp.mathEval": { ru: "Вычисление", en: "Calculate" },
  "grp.matCreate": { ru: "Матрицы и таблицы", en: "Matrices & Tables" },
  "grp.matAlgebra": { ru: "СЛАУ и данные", en: "Linear & Data" },
  "grp.plot2d": { ru: "2D Графики", en: "2D Plots" },
  "grp.plot3d": { ru: "Поля, МКЭ и 3D", en: "Fields, FEM & 3D" },
  "grp.plotAxes": { ru: "Оси", en: "Axes" },
  "grp.docView": { ru: "Вид и лист", en: "View & Sheet" },
  "grp.docLayout": { ru: "Разметка A4", en: "A4 Layout" },
  "grp.docPanels": { ru: "Панели и контроль", en: "Panels & QA" },
  "grp.fmtNumbers": { ru: "Числа и точность", en: "Numbers" },
  "grp.fmtHeaders": { ru: "Колонтитулы", en: "Headers & Footers" },
  "grp.fmtStyle": { ru: "Оформление", en: "Appearance" },
  "grp.expGost": { ru: "ГОСТ 2.104 (ЕСКД)", en: "GOST 2.104" },
  "grp.expDocs": { ru: "Экспорт", en: "Export" },
  "grp.expVerify": { ru: "Верификация и САПР", en: "Verify & CAD" },
  "math.wizardsMenu": { ru: "Мастера", en: "Wizards" },
  "file.open": { ru: "Открыть", en: "Open" },
  "file.save": { ru: "Сохранить", en: "Save" },
  "file.portfolio": { ru: "Пакет (ZIP)...", en: "Bundle (ZIP)..." },
  "file.doctor": { ru: "Диагностика", en: "Doctor" },

  // Right status controls
  "ctrl.reportMode": { ru: "Вид отчёта", en: "Report View" },
  "ctrl.print": { ru: "Печать (Ctrl+P)", en: "Print (Ctrl+P)" },
  "ctrl.splitPdf": { ru: "PDF Split", en: "PDF Split" },
  "ctrl.diff": { ru: "Сравнить (Diff)", en: "Compare (Diff)" },
  "ctrl.snapshot": { ru: "Снимок", en: "Snapshot" },
  "ctrl.diffSnapshot": { ru: "Сравнить со снимком", en: "Diff Snapshot" },
  "ctrl.tornado": { ru: "Торнадо / Риск", en: "Tornado / Risk" },
  "ctrl.checks": { ru: "Проверки", en: "Checks" },
  "ctrl.signoff": { ru: "Утвердить (SHA-256)", en: "Sign-off (SHA-256)" },
  "ctrl.variables": { ru: "Переменные", en: "Variables" },
  "ctrl.outline": { ru: "Структура", en: "Outline" },
  "ctrl.lint": { ru: "Проверить лист (Lint)", en: "Lint Sheet" },
  "ctrl.lintBusy": { ru: "Проверка...", en: "Checking..." },
  "ctrl.search": { ru: "Поиск", en: "Search" },
  "ctrl.errors": { ru: "Ошибок", en: "Errors" },

  // Math tab
  "math.addMath": { ru: "Формула", en: "Formula" },
  "math.addText": { ru: "Текст", en: "Text" },
  "math.addSolve": { ru: "Solve Block", en: "Solve Block" },
  "math.addProgram": { ru: "Программа", en: "Program" },
  "math.addArea": { ru: "+ Область (Area)", en: "+ Area" },
  "math.gostSelect": { ru: "Сортамент ГОСТ", en: "GOST profiles" },
  "math.fnCatalog": { ru: "Каталог функций", en: "Function catalog" },
  "math.unitsConverter": { ru: "Единицы", en: "Units" },
  "math.optimize": { ru: "Оптимизация", en: "Optimize" },
  "math.depGraph": { ru: "Граф связей", en: "Dep Graph" },
  "math.batchWizard": { ru: "Варианты", en: "Variants" },
  "math.calculator": { ru: "Калькулятор", en: "Calculator" },
  "math.handbook": { ru: "Справочник", en: "Handbook" },
  "math.matrixEditor": { ru: "Матрица", en: "Matrix" },
  "math.symbolsPalette": { ru: "Символы", en: "Symbols" },
  "math.quickUnits": { ru: "Вставить ед.", en: "Units" },
  "math.fitsCalc": { ru: "Посадки", en: "ISO Fits" },
  "math.mohrCircle": { ru: "Круг Мора", en: "Mohr Circle" },
  "math.sectionCalc": { ru: "Сечения", en: "Sections" },
  "math.beamWizard": { ru: "Балка", en: "Beam" },
  "math.jointWizard": { ru: "Узлы", en: "Joints" },
  "math.gearWizard": { ru: "Передача", en: "Gears" },
  "math.springWizard": { ru: "Пружина", en: "Spring" },
  "math.pipeWizard": { ru: "Труба", en: "Pipe" },
  "math.bearingWizard": { ru: "Подшипник", en: "Bearing" },
  "math.cmdPalette": { ru: "Ctrl+K", en: "Ctrl+K" },
  "math.duplicate": { ru: "Дублировать", en: "Duplicate" },
  "math.recalc": { ru: "Пересчитать", en: "Recalculate" },

  // Matrices tab
  "mat.addTable": { ru: "+ Таблица", en: "+ Table" },
  "mat.addMatrix": { ru: "+ Матрица 2×2", en: "+ 2×2 Matrix" },
  "mat.addRange": { ru: "+ Диапазон 0..5", en: "+ Range 0..5" },
  "mat.addLsolve": { ru: "+ СЛАУ lsolve", en: "+ Linear lsolve" },

  // Plots tab
  "plot.addXy": { ru: "2D График XY", en: "2D XY Plot" },
  "plot.addPolar": { ru: "Полярный график", en: "Polar Plot" },
  "plot.addHistogram": { ru: "Гистограмма", en: "Histogram" },
  "plot.addTruss2d": { ru: "МКЭ Ферма", en: "FEM Truss 2D" },
  "plot.addTornado": { ru: "Торнадо", en: "Tornado" },
  "plot.addQuiver": { ru: "Векторное поле (Quiver)", en: "Vector Field (Quiver)" },
  "plot.addContour": { ru: "Контур (Contour)", en: "Contour Plot" },
  "plot.addSurface": { ru: "3D Поверхность", en: "3D Surface" },
  "plot.addFunc": { ru: "Задать f(x)", en: "Define f(x)" },

  // Status labels
  "status.ready": { ru: "Готов", en: "Ready" },
  "status.evaluating": { ru: "Вычисление...", en: "Evaluating..." },
  "status.evaluated": { ru: "Пересчитано", en: "Evaluated" },
  "status.loadingExample": { ru: "Загрузка примера...", en: "Loading example..." },

  // Context menu (right click)
  "ctx.insertAt": { ru: "Вставить в точку курсора", en: "Insert at cursor" },
  "ctx.addMath": { ru: "+ Формула", en: "+ Formula" },
  "ctx.addText": { ru: "+ Текст", en: "+ Text" },
  "ctx.addTable": { ru: "+ Таблица", en: "+ Table" },
  "ctx.addPlot": { ru: "+ График XY", en: "+ 2D XY Plot" },
  "ctx.addPolar": { ru: "+ Полярный график", en: "+ Polar Plot" },
  "ctx.addArea": { ru: "+ Область (Area)", en: "+ Collapsible Area" },
  "ctx.addProgram": { ru: "+ Программа", en: "+ Program Block" },
  "ctx.duplicate": { ru: "Дублировать", en: "Duplicate" },
  "ctx.delete": { ru: "Удалить", en: "Delete" },
  "ctx.copyLatex": { ru: "Копировать как LaTeX", en: "Copy as LaTeX" },
  "ctx.copyValue": { ru: "Копировать значение", en: "Copy Result Value" },
  "ctx.toggleSub": { ru: "Вкл/выкл подстановку", en: "Toggle Substitution" },
  "ctx.toggleSlider": { ru: "Вкл/выкл ползунок", en: "Toggle What-If Slider" },

  // What-If Slider
  "slider.btn": { ru: "Ползунок", en: "Slider" },
  "slider.min": { ru: "Мин", en: "Min" },
  "slider.max": { ru: "Макс", en: "Max" },
  "slider.step": { ru: "Шаг", en: "Step" },

  // Revision Diff Modal
  "diff.title": { ru: "Сравнение ревизий расчёта (Semantic Diff)", en: "Worksheet Revision Diff" },
  "diff.pickFile": { ru: "Загрузить базовый (.omath.json / .mcdx)", en: "Load Baseline (.omath.json / .mcdx)" },
  "diff.pickExample": { ru: "Сравнить с примером...", en: "Compare against example..." },
  "diff.pickTab": { ru: "Сравнить с вкладкой...", en: "Compare with open tab..." },
  "diff.showUnchanged": { ru: "Показать без изменений", en: "Show unchanged" },
  "diff.dlPdf": { ru: "↓ Протокол (PDF)", en: "↓ Report (PDF)" },
  "diff.dlHtml": { ru: "↓ HTML Diff", en: "↓ HTML Diff" },
  "diff.dlMd": { ru: "↓ Markdown Diff", en: "↓ Markdown Diff" },
  "diff.empty": {
    ru: "Выберите базовый файл или официальный пример выше для сравнения с текущим листом.",
    en: "Load a baseline file or select an official example above to compare with the current sheet.",
  },
  "diff.noChanges": {
    ru: "Отличий не обнаружено — ревизии совпадают.",
    en: "No differences detected — revisions match.",
  },
  "diff.colParam": { ru: "Параметр", en: "Parameter" },
  "diff.colStatus": { ru: "Статус", en: "Status" },
  "diff.colOld": { ru: "Было", en: "Old" },
  "diff.colNew": { ru: "Стало", en: "New" },
  "diff.colDelta": { ru: "Δ абс.", en: "Δ abs" },
  "diff.colPct": { ru: "Δ %", en: "Δ %" },
  "diff.total": { ru: "Всего", en: "Total" },
  "diff.changed": { ru: "Изменено", en: "Changed" },

  // Document tab
  "doc.grid": { ru: "Сетка A4", en: "A4 Grid" },
  "doc.rulers": { ru: "Линейки мм", en: "mm Rulers" },
  "doc.autoReflow": { ru: "Авто-сдвиг", en: "Auto-Reflow" },
  "doc.autoPaginate": { ru: "Авторазбивка A4", en: "Auto-Paginate A4" },
  "doc.distributeY": { ru: "Распределить по Y", en: "Distribute Y" },
  "doc.gostFrame": { ru: "ГОСТ-рамка", en: "GOST Frame" },
  "doc.titlePage": { ru: "Титульный лист ГОСТ", en: "GOST Title Page" },
  "doc.reportSettings": { ru: "Отчёт и ГОСТ...", en: "Report & GOST..." },
  "doc.audit": { ru: "Экспертиза", en: "Quality Audit" },
  "doc.sheetTests": { ru: "Тесты", en: "Tests" },
  "doc.portrait": { ru: "A4 Книжная", en: "A4 Portrait" },
  "doc.landscape": { ru: "A4 Альбомная", en: "A4 Landscape" },
  "doc.precision": { ru: "Знаков:", en: "Digits:" },
  "doc.numFormat": { ru: "Формат:", en: "Format:" },
  "doc.fmtGeneral": { ru: "Общий", en: "General" },
  "doc.fmtFixed": { ru: "Фиксированный", en: "Fixed" },
  "doc.fmtScientific": { ru: "Научный (10ⁿ)", en: "Scientific (10ⁿ)" },
  "doc.fmtEngineering": { ru: "Инженерный (10³ᵏ)", en: "Engineering (10³ᵏ)" },
  "doc.zoom": { ru: "Зум:", en: "Zoom:" },
  "doc.addPage": { ru: "+ Лист", en: "+ Page" },
  "doc.pageNumbers": { ru: "Лист X из Y", en: "Page X of Y" },

  // Units palette
  "palette.operators": { ru: "Операторы 2D", en: "2D Operators" },
  "palette.greek": { ru: "Греческие", en: "Greek" },
  "palette.units": { ru: "Единицы СИ / ГОСТ", en: "SI / GOST Units" },
  "palette.tabOps": { ru: "Операторы", en: "Operators" },
  "palette.tabSnippets": { ru: "Сниппеты", en: "Snippets" },

  // Snippets library
  "snippets.saveTitle": { ru: "Сохранить выбранные блоки", en: "Save selected blocks" },
  "snippets.namePlaceholder": { ru: "Имя сниппета...", en: "Snippet name..." },
  "snippets.saveBtn": { ru: "+ Сохранить", en: "+ Save" },
  "snippets.builtin": { ru: "Встроенные шаблоны", en: "Built-in Templates" },
  "snippets.custom": { ru: "Мои сниппеты", en: "My Snippets" },
  "snippets.insert": { ru: "Вставить", en: "Insert" },
  "snippets.selectHint": {
    ru: "Выделите блок или группу блоков на листе, чтобы сохранить их как сниппет",
    en: "Select one or more blocks on the sheet to save them as a reusable snippet",
  },

  // Signoff SHA-256 Modal
  "signoff.title": {
    ru: "Контрольный штамп целостности (SHA-256)",
    en: "Engineering Integrity Sign-off (SHA-256)",
  },
  "signoff.author": { ru: "Автор / Утвердил", en: "Author / Signer" },
  "signoff.role": { ru: "Роль", en: "Role" },
  "signoff.comment": { ru: "Примечание", en: "Comment" },
  "signoff.signBtn": { ru: "Подписать лист (SHA-256)", en: "Sign Sheet (SHA-256)" },
  "signoff.verifyBtn": { ru: "Проверить целостность (Verify)", en: "Verify Integrity" },
  "signoff.statusUnsigned": {
    ru: "Лист ещё не подписан контрольным штампом SHA-256.",
    en: "This sheet does not have an embedded SHA-256 sign-off stamp yet.",
  },
  "signoff.verifiedOk": {
    ru: "Целостность подтверждена: формулы, входы и результаты совпадают с подписью.",
    en: "Integrity verified: formulas, inputs, and results match the SHA-256 stamp.",
  },
  "signoff.verifiedFail": {
    ru: "Обнаружено расхождение целостности после подписания!",
    en: "Integrity mismatch detected after sign-off!",
  },

  // Example industry groups
  "exGroup.structural": { ru: "Сопромат и строительство", en: "Structural & Civil" },
  "exGroup.mechanical": { ru: "Машиностроение, сосуды и ГОСТ", en: "Mechanical, Vessels & GOST" },
  "exGroup.thermalFluid": { ru: "Гидравлика и теплотехника", en: "Hydraulics & Thermal" },
  "exGroup.electrical": { ru: "Электротехника и энергетика (ПУЭ)", en: "Electrical & Power (PUE)" },
  "exGroup.controlPlots": { ru: "ТАУ, сигналы и графика", en: "Control, DSP & Plots" },

  // Function catalog
  "fn.searchPlaceholder": {
    ru: "Фильтр: eurocode, gost_, material, water, tf_bode, Pdesolve...",
    en: "Filter: eurocode, gost_, material, water, tf_bode, Pdesolve...",
  },
  "fn.empty": { ru: "Функции не найдены", en: "No functions found" },
  "fn.catAll": { ru: "Все", en: "All" },
  "fn.catGost": { ru: "ГОСТ / Детали машин", en: "GOST / Machine Elements" },
  "fn.catEurocode": { ru: "Eurocode 3 / СП", en: "Eurocode 3 / SP" },
  "fn.catMaterials": { ru: "Материалы и теплофизика", en: "Materials & Thermophysics" },
  "fn.catControl": { ru: "ТАУ и ЦОС", en: "Control & DSP" },
  "fn.catFem": { ru: "МКЭ и сечения", en: "FEM & Sections" },
  "fn.catUncertainty": { ru: "Монте-Карло и риски", en: "Monte Carlo & Risk" },
  "fn.catElectrical": { ru: "Электротехника / ПУЭ", en: "Electrical / PUE" },
  "fn.catHvac": { ru: "ОВиК, трубы и тепло", en: "HVAC, Piping & Thermal" },
  "fn.catStats": { ru: "Статистика, PCA и датчики", en: "Statistics, PCA & Signals" },
  "fn.catEmGeo": { ru: "ВЧ / ЭМ / Оптика / Геодезия", en: "RF / EM / Optics / Geodesy" },
  "fn.catProcessEnergy": { ru: "Химтех, ВИЭ, Пар и Аэро", en: "Process, Energy, Steam & Aero" },
  "fn.catSolvers": { ru: "ОДУ / УРЧП / Символьно / ЛП", en: "ODE / PDE / Symbolic / LP" },
  "fn.catData": { ru: "Аппроксимация / Excel", en: "Fitting / Excel" },

  // 3D STL Viewer & Commercial CAD Tables
  "stl.loading": { ru: "Построение 3D STL-сетки...", en: "Building 3D STL mesh..." },
  "stl.empty": { ru: "Выберите ГОСТ-деталь для 3D STL предпросмотра", en: "Select a GOST part for 3D STL preview" },
  "stl.triangles": { ru: "Треугольников", en: "Triangles" },
  "stl.wireframe": { ru: "Каркас", en: "Wireframe" },
  "stl.reset": { ru: "Сброс", en: "Reset" },
  "stl.download": { ru: "↓ Скачать .STL", en: "↓ Download .STL" },
  "stl.dragHint": {
    ru: "Потяните мышью для вращения 3D-модели · Колесо мыши — зум",
    en: "Drag to rotate 3D mesh · Mouse wheel to zoom",
  },
  "cad.commercialTables": {
    ru: "Таблицы параметров САПР (SolidWorks / Inventor / T-FLEX):",
    en: "Commercial CAD Parameter Tables (SolidWorks / Inventor / T-FLEX):",
  },

  // New Sheet Wizard Modal
  "newSheet.title": { ru: "Создать новый инженерный расчёт", en: "Create New Engineering Calculation" },
  "newSheet.blankTitle": { ru: "Пустой лист A4", en: "Blank A4 Sheet" },
  "newSheet.blankDesc": {
    ru: "Чистый расчётный лист формата A4 с сеткой 5 мм и одной стартовой формулой.",
    en: "Clean A4 calculation sheet with 5 mm grid and a single starter formula.",
  },
  "newSheet.openFile": {
    ru: "Открыть файл (.mcdx / .omath.json / .ipynb / .xlsx)",
    en: "Open File (.mcdx / .omath.json / .ipynb / .xlsx)",
  },
  "newSheet.fieldTitle": { ru: "Название расчёта", en: "Calculation Title" },
  "newSheet.fieldAuthor": { ru: "Автор", en: "Author" },
  "newSheet.fieldOrg": { ru: "Организация", en: "Organization" },
  "newSheet.fieldCode": { ru: "Шифр ГОСТ", en: "Document Code" },
  "newSheet.createBtn": { ru: "Создать лист", en: "Create Sheet" },

  // Sensitivity & Tolerance Explorer Modal
  "sens.title": {
    ru: "Анализ чувствительности и допусков (Торнадо / Риск)",
    en: "Sensitivity & Tolerance Explorer (Tornado / Risk)",
  },
  "sens.targetOut": { ru: "Целевой выход (OUT)", en: "Target Output (OUT)" },
  "sens.deltaPct": { ru: "Допуск ±%", en: "Tolerance ±%" },
  "sens.limit": { ru: "Предел (опц.)", en: "Limit (opt.)" },
  "sens.runBtn": { ru: "Рассчитать Торнадо", en: "Run Tornado" },
  "sens.insertPlot": { ru: "+ Вставить график Торнадо на лист", en: "+ Insert Tornado Plot on Sheet" },
  "sens.base": { ru: "Номинал", en: "Nominal" },
  "sens.worstCase": { ru: "Диапазон (Worst-case)", en: "Worst-case range" },
  "sens.inLimit": { ru: "В допуске", en: "Within limit" },
  "sens.overLimit": { ru: "Превышение предела!", en: "Exceeds limit!" },
  "sens.noInputs": {
    ru: "На листе не найдено числовых входных параметров для анализа.",
    en: "No numeric input parameters found on this sheet.",
  },

  // Bottom page navigator bar
  "nav.page": { ru: "Стр.", en: "Page" },
  "nav.of": { ru: "из", en: "of" },
  "nav.prev": { ru: "Предыдущая страница", en: "Previous page" },
  "nav.next": { ru: "Следующая страница", en: "Next page" },

  // Search / Errors / Lint / Variables
  "search.placeholder": {
    ru: "Поиск переменной, формулы, текста или ячейки...",
    en: "Search variable, formula, text, or table cell...",
  },
  "search.enterQuery": { ru: "Введите запрос", en: "Type to search" },
  "search.noMatches": { ru: "0 совпадений", en: "0 matches" },
  "search.replaceToggle": { ru: "Замена", en: "Replace" },
  "search.replacePlaceholder": { ru: "Заменить на...", en: "Replace with..." },
  "search.replaceOne": { ru: "Заменить", en: "Replace" },
  "search.replaceAll": { ru: "Заменить все", en: "Replace all" },

  // Outline Drawer (W25)
  "outline.title": { ru: "Структура листа", en: "Document Outline" },
  "outline.all": { ru: "Все", en: "All" },
  "outline.sections": { ru: "Разделы", en: "Sections" },
  "outline.visuals": { ru: "Графики/Табл.", en: "Plots/Tables" },
  "outline.errors": { ru: "Ошибки", en: "Errors" },
  "outline.collapseAll": { ru: "Свернуть области", en: "Collapse Areas" },
  "outline.expandAll": { ru: "Развернуть области", en: "Expand Areas" },
  "outline.empty": { ru: "Элементы структуры не найдены", en: "No outline items found" },
  "errors.title": { ru: "Ошибки расчёта", en: "Calculation Errors" },
  "errors.prev": { ru: "↑ Пред.", en: "↑ Prev" },
  "errors.next": { ru: "↓ След.", en: "↓ Next" },
  "lint.title": { ru: "Инженерный линтер:", en: "Engineering Linter:" },
  "lint.passed": {
    ru: "Лист прошёл проверку (0 ошибок, 0 предупреждений)",
    en: "Sheet passed all checks (0 errors, 0 warnings)",
  },
  "lint.errors": { ru: "Ошибок:", en: "Errors:" },
  "lint.warnings": { ru: "Предупреждений:", en: "Warnings:" },
  "lint.all": { ru: "Все", en: "All" },
  "lint.refresh": { ru: "↻ Обновить", en: "↻ Refresh" },
  "lint.hint": { ru: "Подсказка:", en: "Hint:" },
  "vars.title": { ru: "Переменные листа", en: "Sheet Variables" },
  "vars.filterPlaceholder": {
    ru: "Фильтр по имени, значению, ед...",
    en: "Filter by name, value, unit...",
  },
  "vars.all": { ru: "Все", en: "All" },
  "vars.withUnits": { ru: "С единицами", en: "With Units" },
  "vars.errors": { ru: "Ошибки", en: "Errors" },
  "vars.empty": { ru: "Переменные не найдены", en: "No variables found" },
  "vars.colName": { ru: "Имя", en: "Name" },
  "vars.colRole": { ru: "Роль", en: "Role" },
  "vars.colValue": { ru: "Значение", en: "Value" },
  "vars.colPage": { ru: "Стр.", en: "Pg." },

  // Design Checks Drawer (W20)
  "checks.title": { ru: "Нормативные проверки", en: "Design Checks" },
  "checks.refresh": { ru: "↻ Обновить", en: "↻ Refresh" },
  "checks.empty": {
    ru: "Нормативные проверки (≤, ≥, if_cond, k_safety, util_*) на листе не найдены",
    en: "No normative checks (≤, ≥, if_cond, k_safety, util_*) found on sheet",
  },
  "checks.colLabel": { ru: "Проверка", en: "Check" },
  "checks.colStatus": { ru: "Статус", en: "Status" },
  "checks.colUtil": { ru: "К_исп", en: "Util." },
  "checks.colMargin": { ru: "Запас", en: "Margin" },
  "checks.all": { ru: "Все", en: "All" },
  "checks.maxUtil": { ru: "Макс. загрузка", en: "Max util." },
  "checks.fallbackHint": {
    ru: "Локальный разбор (сервер без /api/checks)",
    en: "Client fallback (server without /api/checks)",
  },

  // Edit History popover (W20)
  "hist.title": { ru: "История правок", en: "Edit History" },
  "hist.current": { ru: "Текущее состояние", en: "Current state" },
  "hist.empty": { ru: "История правок пока пуста", en: "No edit history yet" },
  "hist.step": { ru: "Ревизия", en: "Revision" },

  // Command Palette Ctrl+K (W21)
  "cmd.placeholder": {
    ru: "Поиск команды, примера или функции ГОСТ/СП/МКЭ (↑↓ Enter Esc)...",
    en: "Search command, example, or engineering function (↑↓ Enter Esc)...",
  },
  "cmd.empty": { ru: "Ничего не найдено", en: "No matching commands" },
  "cmd.groupAction": { ru: "Действие", en: "Action" },
  "cmd.groupExample": { ru: "Пример", en: "Example" },
  "cmd.groupFunc": { ru: "Функция", en: "Function" },

  // Unit Converter Modal (W21)
  "units.title": { ru: "Конвертер инженерных единиц (СИ / ГОСТ / USCS)", en: "Engineering Unit Converter (SI / GOST / USCS)" },
  "units.exprLabel": { ru: "Исходное значение", en: "Input quantity" },
  "units.toLabel": { ru: "В единицы", en: "Target unit" },
  "units.convertBtn": { ru: "Перевести", en: "Convert" },
  "units.insertBtn": { ru: "+ Вставить на лист", en: "+ Insert on Sheet" },
  "units.presets": { ru: "Быстрые пресеты:", en: "Quick presets:" },
  "units.catalogTitle": { ru: "Справочник единиц (клик — выбрать целевую):", en: "Units catalog (click to set target):" },

  // Project Portfolio Bundle Modal (W23)
  "portfolio.title": { ru: "Сборка проектного пакета расчётов (ZIP)", en: "Project Calculation Portfolio Bundle (ZIP)" },
  "portfolio.projectTitle": { ru: "Название проекта", en: "Project Title" },
  "portfolio.projectCode": { ru: "Шифр проекта", en: "Project Code" },
  "portfolio.includePdf": { ru: "Включить PDF-копии всех листов", en: "Include PDF copies of all sheets" },
  "portfolio.strict": { ru: "Строгий режим проверок (strict)", en: "Strict verification mode" },
  "portfolio.dropHint": {
    ru: "Перетащите .omath.json / .mcdx / .sm сюда или выберите файлы:",
    en: "Drop .omath.json / .mcdx / .sm files here or browse:",
  },
  "portfolio.addFiles": { ru: "+ Добавить листы", en: "+ Add Sheets" },
  "portfolio.buildBtn": { ru: "↓ Собрать и скачать ZIP", en: "↓ Build & Download ZIP" },
  "portfolio.building": { ru: "Сборка пакета...", en: "Building bundle..." },
  "portfolio.close": { ru: "Закрыть", en: "Close" },

  // Report & GOST Stamp Settings Modal (W23)
  "reportCfg.title": {
    ru: "Конструктор отчёта, титульного листа и ГОСТ-штампа",
    en: "Report, Title Page & GOST Stamp Designer",
  },
  "reportCfg.secLayout": { ru: "Структура документа A4", en: "A4 Document Structure" },
  "reportCfg.titlePageToc": { ru: "Титульный лист ГОСТ + авто-оглавление", en: "GOST Title Page + Auto-TOC" },
  "reportCfg.secStamp": { ru: "Реквизиты и ГОСТ-штамп", en: "Metadata & GOST Title Block" },
  "reportCfg.org": { ru: "Организация", en: "Organization" },
  "reportCfg.docCode": { ru: "Шифр документа", en: "Document Code" },
  "reportCfg.author": { ru: "Разработал (автор)", en: "Author" },
  "reportCfg.checker": { ru: "Проверил", en: "Checker" },
  "reportCfg.stampTitle": { ru: "Наименование в штампе", en: "Title Block Heading" },
  "reportCfg.date": { ru: "Дата", en: "Date" },
  "reportCfg.secHeaders": { ru: "Колонтитулы страниц", en: "Page Headers & Footers" },
  "reportCfg.headerText": { ru: "Верхний колонтитул", en: "Header Text" },
  "reportCfg.footerText": { ru: "Нижний колонтитул", en: "Footer Text" },
  "reportCfg.tokens": { ru: "Вставить токен:", en: "Insert token:" },
  "reportCfg.secNumbers": { ru: "Форматирование чисел", en: "Number Formatting" },
  "reportCfg.preview": { ru: "Живое мини-превью A4", en: "Live A4 Mini-Preview" },
  "reportCfg.apply": { ru: "Применить к листу", en: "Apply to Sheet" },

  // Sheet Optimizer Modal (W24)
  "opt.title": { ru: "Оптимизация параметров расчётного листа", en: "Calculation Sheet Parameter Optimizer" },
  "opt.objective": { ru: "Целевая переменная", en: "Objective variable" },
  "opt.sense": { ru: "Направление", en: "Sense" },
  "opt.minimize": { ru: "Минимизировать", en: "Minimize" },
  "opt.maximize": { ru: "Максимизировать", en: "Maximize" },
  "opt.method": { ru: "Метод", en: "Method" },
  "opt.varsTitle": { ru: "Варьируемые параметры [мин .. макс]", en: "Decision variables [min .. max]" },
  "opt.constraintsTitle": { ru: "Ограничения (напр. sigma <= 200, k_zap >= 1.5)", en: "Constraints (e.g. sigma <= 200, k_zap >= 1.5)" },
  "opt.addConstraint": { ru: "+ Ограничение", en: "+ Add Constraint" },
  "opt.runBtn": { ru: "Запустить оптимизацию", en: "Run Optimization" },
  "opt.running": { ru: "Оптимизация...", en: "Optimizing..." },
  "opt.applyBtn": { ru: "Применить оптимум к листу", en: "Apply Optimum to Sheet" },
  "opt.convergence": { ru: "Сходимость целевой функции по итерациям", en: "Objective Convergence History" },
  "opt.feasibleOk": { ru: "Оптимум найден (ограничения выполнены)", en: "Optimum found (all constraints satisfied)" },
  "opt.feasibleFail": { ru: "Ограничения не полностью выполнены", en: "Constraints not fully satisfied" },

  // Dependency Graph Modal (W26)
  "depGraph.title": { ru: "Граф зависимостей формул листа", en: "Formula Dependency Graph" },
  "depGraph.nodes": { ru: "Узлов", en: "Nodes" },
  "depGraph.edges": { ru: "Связей", en: "Edges" },
  "depGraph.legIn": { ru: "Входные (пунктир)", en: "Inputs (dashed)" },
  "depGraph.legMid": { ru: "Промежуточные", en: "Intermediate" },
  "depGraph.legOut": { ru: "Итоговые / Графики", en: "Outputs / Plots" },
  "depGraph.reset": { ru: "Сбросить подсветку", en: "Reset highlight" },
  "depGraph.empty": { ru: "На листе нет формул с переменными", en: "No formula variables found on sheet" },
  "depGraph.dependsOn": { ru: "Зависит от", en: "Depends on" },
  "depGraph.affects": { ru: "Влияет на", en: "Affects" },
  "depGraph.jumpBtn": { ru: "Перейти к формуле", en: "Jump to Formula" },
  "depGraph.hint": {
    ru: "Клик по узлу — подсветить цепочку предков (синий) и потомков (красный) · Двойной клик — перейти к формуле",
    en: "Click a node to highlight ancestors (blue) and descendants (red) · Double-click to jump to formula",
  },

  // System Doctor Modal & CAD STEP hint (W27)
  "doctor.title": { ru: "Диагностика системы OpenMath / О программе", en: "OpenMath System Doctor / About" },
  "doctor.packages": { ru: "Научное ядро и зависимости", en: "Scientific Engine & Packages" },
  "doctor.cad": { ru: "CAD 3D интеграции", en: "CAD 3D Integrations" },
  "doctor.copyReport": { ru: "Копировать отчёт", en: "Copy Report" },
  "doctor.copied": { ru: "Скопировано", en: "Copied" },
  "doctor.fallbackHint": {
    ru: "Базовый режим (сервер без /api/doctor, данные из /api/health)",
    en: "Basic mode (server without /api/doctor, using /api/health)",
  },
  "doctor.statusBtn": { ru: "Диагностика / О программе", en: "System Doctor / About" },
  "doctor.runVerify": { ru: "Запустить верификацию эталонов", en: "Run Analytical Benchmarks" },
  "doctor.runningVerify": { ru: "Выполнение верификации эталонов...", en: "Running analytical benchmarks..." },
  "doctor.verifyTitle": { ru: "Верификация расчётного ядра (аналитические эталоны)", en: "Engine Analytical Verification Benchmarks" },
  "doctor.downloadVerifyMd": { ru: "↓ Скачать протокол (.md)", en: "↓ Download Protocol (.md)" },
  "doctor.verifyFallback": {
    ru: "Клиентский прогон базовых эталонов через /api/evaluate (сервер без /api/verify-benchmarks)",
    en: "Client benchmark run via /api/evaluate (server without /api/verify-benchmarks)",
  },

  // Calculator Form Mode Modal (W30)
  "calc.title": { ru: "Режим инженерного калькулятора (Ввод → Итоги)", en: "Engineering Calculator Form (Inputs → Outputs)" },
  "calc.inputs": { ru: "Исходные данные", en: "Input Parameters" },
  "calc.outputs": { ru: "Ключевые результаты", en: "Computed Results" },
  "calc.noInputs": { ru: "На листе не найдено простых числовых входных переменных.", en: "No simple scalar input variables found on this sheet." },
  "calc.reset": { ru: "Сбросить", en: "Reset" },
  "calc.liveHint": { ru: "Изменение любого входа мгновенно пересчитывает лист", en: "Editing any input recalculates live" },
  "calc.applyBtn": { ru: "Применить к листу", en: "Apply to Sheet" },
  "calc.exportPdf": { ru: "↓ Экспорт PDF", en: "↓ Export PDF" },
  "cad.stepCliHint": {
    ru: "CLI генерация STEP AP214 (ISO 10303) через FreeCADCmd:",
    en: "CLI STEP AP214 (ISO 10303) macro via FreeCADCmd:",
  },
  "cad.pickVars": {
    ru: "Параметры листа для экспорта в CAD",
    en: "Sheet parameters to export to CAD",
  },

  // Quality Audit Modal (W28)
  "audit.title": { ru: "Комплексная экспертиза качества расчёта (Audit)", en: "Calculation Quality Audit" },
  "audit.running": { ru: "Выполнение комплексной экспертизы...", en: "Running quality audit..." },
  "audit.grade": { ru: "Оценка", en: "Grade" },
  "audit.ready": { ru: "Готов к выпуску", en: "Release Ready" },
  "audit.needsFix": { ru: "Требуются правки", en: "Needs Attention" },
  "audit.findings": { ru: "Замечания экспертизы", en: "Audit Findings" },
  "audit.noFindings": { ru: "Замечаний нет — расчёт прошёл все проверки чисто.", en: "No findings — sheet passed all checks cleanly." },
  "audit.recommendations": { ru: "Рекомендации по улучшению отчёта", en: "Recommendations" },
  "audit.fallbackHint": {
    ru: "Клиентский аудит (lint + checks, без /api/audit)",
    en: "Client-side audit (lint + checks, without /api/audit)",
  },

  // Split PDF Preview
  "splitPdf.title": { ru: "Предпросмотр PDF A4", en: "Live PDF A4 Preview" },
  "splitPdf.refresh": { ru: "↻ Обновить", en: "↻ Refresh" },
  "splitPdf.download": { ru: "↓ Скачать PDF", en: "↓ Download PDF" },
  "splitPdf.openTab": { ru: "↗ Открыть", en: "↗ Open" },
  "splitPdf.loading": { ru: "Генерация векторного PDF...", en: "Rendering vector PDF..." },

  // Modals
  "batch.title": {
    ru: "Пакетный расчёт вариантов (Batch Variants)",
    en: "Batch Variants Wizard",
  },
  "batch.inputVars": { ru: "Входные переменные", en: "Input variables" },
  "batch.seriesGen": { ru: "Генератор серии", en: "Series sweep" },
  "batch.from": { ru: "От:", en: "From:" },
  "batch.to": { ru: "До:", en: "To:" },
  "batch.step": { ru: "Шаг:", en: "Step:" },
  "batch.generateBtn": { ru: "+ Сгенерировать серию", en: "+ Generate Series" },
  "batch.pasteTsv": { ru: "Вставить TSV из Excel", en: "Paste Excel TSV" },
  "batch.runBtn": { ru: "Рассчитать варианты", en: "Run Variants" },
  "batch.downloadCsv": { ru: "↓ Скачать сводку CSV", en: "↓ Download CSV" },
  "batch.applyRow": { ru: "Применить к листу", en: "Apply to Sheet" },
  "batch.upload": { ru: "Загрузить варианты (.xlsx / .csv)", en: "Load variants (.xlsx / .csv)" },
  "batch.preview": { ru: "Предпросмотр таблицы", en: "Preview Summary Table" },
  "batch.download": { ru: "Скачать ZIP (summary.xlsx + CSV)", en: "Download ZIP (summary.xlsx + CSV)" },
  "cad.title": {
    ru: "CAD 3D — Параметрический мост (FreeCAD / КОМПАС-3D / ГОСТ-шаблоны)",
    en: "CAD 3D — Parametric Bridge (FreeCAD / KOMPAS-3D / GOST Templates)",
  },
  "cad.tabSync": { ru: "Синхронизация файла", en: "File Sync" },
  "cad.tabTemplates": {
    ru: "ГОСТ-шаблоны 3D + DXF/OpenSCAD + Doctor",
    en: "GOST 3D Templates + DXF/OpenSCAD + Doctor",
  },
  "hotkeys.title": {
    ru: "Шпаргалка горячих клавиш OpenMath (совместимость с Mathcad Prime)",
    en: "OpenMath Keyboard Shortcuts (Mathcad Prime Compatible)",
  },
  "dnd.title": {
    ru: "Отпустите файл .mcdx, .omath.json, .ipynb, .sm, .m, .xlsx или .csv",
    en: "Drop .mcdx, .omath.json, .ipynb, .sm, .m, .xlsx, or .csv file here",
  },
  // Multi-tab workspace (W31)
  "tabs.newTab": { ru: "Новая вкладка расчёта", en: "New calculation tab" },
  "tabs.duplicate": { ru: "Дублировать вкладку", en: "Duplicate tab" },
  "tabs.close": { ru: "Закрыть вкладку", en: "Close tab" },
  "tabs.untitled": { ru: "Новый расчёт", en: "Untitled Sheet" },
  "tabs.compareTabs": { ru: "⇄ Сравнить вкладки", en: "⇄ Compare Tabs" },

  // Engineering Function Handbook Modal (W32)
  "handbook.title": { ru: "Инженерный справочник функций OpenMath", en: "OpenMath Engineering Function Handbook" },
  "handbook.total": { ru: "Всего функций", en: "Total functions" },
  "handbook.shown": { ru: "Показано", en: "Shown" },
  "handbook.searchPlaceholder": {
    ru: "Поиск по имени, формуле, ГОСТ/СП, МКЭ, ОДУ, композитам...",
    en: "Search by name, signature, GOST/SP, FEM, ODE, composites...",
  },
  "handbook.insertBtn": { ru: "+ Вставить на лист", en: "+ Insert on Sheet" },

  // Visual Matrix Editor & Alignment Toolbar (W33)
  "matEdit.title": { ru: "Конструктор матриц и векторов (Insert Matrix)", en: "Matrix & Vector Builder (Insert Matrix)" },
  "matEdit.name": { ru: "Имя", en: "Name" },
  "matEdit.unit": { ru: "Единица", en: "Unit" },
  "matEdit.presets": { ru: "Пресеты", en: "Presets" },
  "matEdit.preview": { ru: "Выражение", en: "Expression" },
  "align.selected": { ru: "Выделено", en: "Selected" },
  "align.left": { ru: "⇤ По левому краю", en: "⇤ Align Left" },
  "align.top": { ru: "⇡ По верхнему краю", en: "⇡ Align Top" },
  "align.snapGrid": { ru: "⊞ Привязать к сетке", en: "⊞ Snap to Grid" },

  // Math Symbols Palette (W34)
  "sym.title": { ru: "Палитра символов, операторов и констант", en: "Symbols, Operators & Constants" },
  "sym.tabGreek": { ru: "Греческие", en: "Greek" },
  "sym.tabOps": { ru: "Операторы", en: "Operators" },
  "sym.tabConsts": { ru: "Константы", en: "Constants" },

  // ISO 286 / GOST 25346 Fits Calculator Modal (W35)
  "fits.title": { ru: "Посадки и допуски ГОСТ 25346 / ISO 286", en: "ISO 286 / GOST 25346 Limits & Fits" },
  "fits.nominal": { ru: "Номинал (мм)", en: "Nominal (mm)" },
  "fits.hole": { ru: "Отверстие", en: "Hole" },
  "fits.shaft": { ru: "Вал", en: "Shaft" },
  "fits.typeClearance": { ru: "Посадка с зазором", en: "Clearance fit" },
  "fits.typeTransition": { ru: "Переходная посадка", en: "Transition fit" },
  "fits.typeInterference": { ru: "Посадка с натягом", en: "Interference fit" },

  // Sheet Regression Test Runner Modal (W36)
  "sheetTest.title": { ru: "Инженерные автотесты расчёта (.omath.test.json)", en: "Sheet Regression Tests (.omath.test.json)" },
  "sheetTest.fromCurrent": { ru: "+ Из текущих результатов", en: "+ From Current Outputs" },
  "sheetTest.runBtn": { ru: "▶ Запустить тесты", en: "▶ Run Tests" },
  "sheetTest.downloadJson": { ru: "↓ .omath.test.json", en: "↓ .omath.test.json" },
  "nav.fitWidth": { ru: "По ширине A4", en: "Fit A4 Width" },

  // Quick Units Picker (W37)
  "qunits.title": { ru: "Быстрая вставка единиц измерения", en: "Quick Engineering Units Picker" },
  "qunits.modeFormula": { ru: "В формулу (* unit)", en: "Into Formula (* unit)" },
  "qunits.modeOutput": { ru: "В единицу вывода (→ unit)", en: "Output Unit (→ unit)" },

  // Interactive Examples Gallery Modal (W38)
  "gallery.title": { ru: "Галерея инженерных примеров OpenMath", en: "OpenMath Engineering Examples Gallery" },
  "gallery.shown": { ru: "Показано", en: "Shown" },
  "gallery.all": { ru: "Все", en: "All" },
  "gallery.searchPlaceholder": {
    ru: "Поиск примера по названию, ГОСТ/СП, МКЭ, теплообмену, гидравлике...",
    en: "Search example by title, GOST/SP, FEM, thermal, hydraulics, control...",
  },
  "gallery.empty": { ru: "Примеры по запросу не найдены", en: "No matching examples found" },
  "gallery.open": { ru: "Открыть", en: "Open" },
  "gallery.openNewTab": { ru: "+ В новой вкладке", en: "+ New Tab" },

  // STL 3D shapes & Lock Layout (W39)
  "stl.shapeLabel": { ru: "3D STL-примитив", en: "3D STL Primitive" },
  "stl.dimsMm": { ru: "мм", en: "mm" },
  "stl.dimsTriangles": { ru: "треугольников", en: "triangles" },
  "doc.lockLayout": { ru: "Закрепить макет", en: "Lock Layout" },
  "doc.layoutLocked": { ru: "Макет закреплён", en: "Layout Locked" },

  // A4 Layout Overlap Detector & Auto-Fixer (W40)
  "doc.checkA4": { ru: "Проверить A4", en: "Check A4 Layout" },
  "a4.cleanToast": { ru: "Вёрстка A4 чиста: 0 наложений", en: "A4 Layout Clean: 0 overlaps" },
  "a4.foundPrefix": { ru: "Найдены наложения блоков на A4:", en: "Block overlaps detected on A4:" },
  "a4.fixBtn": { ru: "Раздвинуть наложения", en: "Fix Overlaps" },
  "a4.fixedToast": { ru: "Наложения устранены: 0 наложений", en: "Overlaps resolved: 0 overlaps" },

  // Mohr Circle 2D Modal (W42)
  "mohr.title": { ru: "Круг Мора (2D напряжённое состояние)", en: "Mohr's Circle (2D Plane Stress)" },
  "mohr.insertBtn": { ru: "+ Вставить на лист", en: "+ Insert on Sheet" },

  // Cross-Section Properties Calculator Modal (W43)
  "sec.title": {
    ru: "Калькулятор геометрических характеристик сечений",
    en: "Cross-Section Properties Calculator",
  },
  "sec.insertBtn": { ru: "+ Вставить на лист", en: "+ Insert on Sheet" },

  // Beam Q / M / w Diagrams Wizard Modal (W44)
  "beam.title": {
    ru: "Калькулятор балки и эпюр Q(x), M(x), w(x)",
    en: "Beam Calculator & Q(x), M(x), w(x) Diagrams",
  },
  "beam.insertBtn": { ru: "+ Вставить на лист", en: "+ Insert on Sheet" },

  // SP 16 Bolted & Welded Joint Wizard Modal (W45)
  "joint.title": {
    ru: "Калькулятор болтовых и сварных соединений (СП 16.13330)",
    en: "Bolted & Welded Steel Joints Calculator (SP 16)",
  },
  "joint.tabBolts": { ru: "Болтовой стык (СП 16)", en: "Bolted Joint (SP 16)" },
  "joint.tabWeld": { ru: "Угловой сварной шов (СП 16)", en: "Fillet Weld (SP 16)" },
  "joint.insertBtn": { ru: "+ Вставить на лист", en: "+ Insert on Sheet" },

  // GOST 21354 Gear Pair Wizard & DXF GOST 2.104 Frame (W46)
  "gear.title": {
    ru: "Калькулятор зубчатой передачи (ГОСТ 21354-87)",
    en: "Spur / Helical Gear Pair Calculator (GOST 21354)",
  },
  "gear.insertBtn": { ru: "+ Вставить на лист", en: "+ Insert on Sheet" },
  "cad.dxfGostFrame": {
    ru: "Рамка и основная надпись ГОСТ 2.104",
    en: "GOST 2.104 Frame & Title Block",
  },

  // GOST 13765 Compression Spring Wizard Modal (W47)
  "spring.title": {
    ru: "Калькулятор пружины сжатия (ГОСТ 13765-87)",
    en: "Compression Coil Spring Calculator (GOST 13765)",
  },
  "spring.insertBtn": { ru: "+ Вставить на лист", en: "+ Insert on Sheet" },

  // Darcy-Weisbach Pipe Flow Wizard Modal (W48)
  "pipe.title": {
    ru: "Калькулятор трубопровода (Дарси–Вейсбах)",
    en: "Pipe Flow Hydraulics Calculator (Darcy-Weisbach)",
  },
  "pipe.insertBtn": { ru: "+ Вставить на лист", en: "+ Insert on Sheet" },

  // GOST 8338 / ISO 281 Bearing Life Wizard Modal (W49)
  "bearing.title": {
    ru: "Калькулятор подшипников качения (ГОСТ 8338 / ISO 281)",
    en: "Rolling Bearing Life Calculator (GOST 8338 / ISO 281)",
  },
  "bearing.insertBtn": { ru: "+ Вставить на лист", en: "+ Insert on Sheet" },

  // Quick Start & Tools Hub Modal (W50)
  "qs.title": {
    ru: "Центр инструментов и быстрого старта",
    en: "Quick Start & Engineering Tools Hub",
  },
  "dnd.sub": {
    ru: "Лист откроется и пересчитается автоматически",
    en: "The calculation sheet will open and evaluate automatically",
  },
};

export interface I18nContextValue {
  lang: Lang;
  setLang: (lang: Lang) => void;
  t: (key: string) => string;
}

export function translate(lang: Lang, key: string): string {
  const entry = DICT[key];
  if (!entry) return key;
  return entry[lang] || entry.ru;
}

export const I18nContext = createContext<I18nContextValue>({
  lang: "ru",
  setLang: () => {},
  t: (key) => translate("ru", key),
});

export function useI18n(): I18nContextValue {
  return useContext(I18nContext);
}

export function loadSavedLang(): Lang {
  try {
    const raw = window.localStorage.getItem("openmath_lang_v1");
    if (raw === "en" || raw === "ru") return raw;
  } catch {
    // ignore storage errors
  }
  return "ru";
}

export function saveLang(lang: Lang): void {
  try {
    window.localStorage.setItem("openmath_lang_v1", lang);
  } catch {
    // ignore storage errors
  }
}
