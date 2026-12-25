# Интеграция OpenMath с САПР (КОМПАС-3D, FreeCAD, DXF R12, OpenSCAD)

Пакет `openmath.cad` обеспечивает двустороннюю параметрическую синхронизацию между расчётными листами OpenMath (`.omath.json`, `.mcdx`) и 2D/3D САПР с автоматической конвертацией физических единиц через Pint (`м <-> мм`, `рад <-> град`, `см <-> мм`).

## 1. Проверка окружения (`openmath cad doctor`)

```bash
openmath cad doctor
openmath cad doctor --json
```

Команда проверяет доступность Pint, `lxml`, кроссплатформенного headless-движка `.FCStd`, нативного Python API FreeCAD, `freecadcmd`, `pywin32` и зарегистрированных COM-классов КОМПАС-3D (API 7 / API 5).

## 2. КОМПАС-3D (`.m3d` / `.a3d`, Windows COM API 7 и API 5)

- Работает через ленивый импорт `win32com.client` (`pip install pywin32` на рабочей станции Windows с установленным КОМПАС-3D).
- Поддерживает внешние переменные деталей `.m3d` и сборок `.a3d` (включая рекурсивный обход подсборок при `recursive=True`, квалифицированные имена вида `GearUnit/Shaft.d_shaft`).
- Единицы измерения можно задавать явно через `unit_map` или прямо в примечании переменной КОМПАС-3D: `Диаметр вала [мм]`, `Длина пролета [м]`, `Угол фаски [град]`.
- По умолчанию длины конвертируются в `mm`, углы — в `deg`.

```python
from openmath.cad import Kompas3DBridge, export_worksheet_to_cad
from openmath.batch import load_template

ws = load_template("examples/shaft_machine_design.omath.json")
bridge = Kompas3DBridge(api_version="auto", recursive=False)
report = export_worksheet_to_cad(
    ws,
    "shaft.m3d",
    bridge=bridge,
    names=["d_calc", "d_std"],
    name_map={"d_std": "d_shaft"},
    rebuild=True,
    save=True,
)
```

## 3. FreeCAD (`.FCStd`, кроссплатформенно: Windows + Astra Linux / РЕД ОС / Ubuntu)

`FreeCADBridge` поддерживает два режима:
- **`native`**: прямой Python API FreeCAD (`FreeCAD.openDocument`, `doc.recompute()`, `doc.save()`).
- **`archive` (headless)**: автономное чтение и обновление ZIP-архива `.FCStd` (`Document.xml` через `lxml.etree`) без установленного FreeCAD, с сохранением всех BREP-тел и опциональной генерацией макроса перестроения `.FCMacro`.

Поддерживаемые контейнеры параметров внутри `.FCStd`:
- `Spreadsheet::Sheet` (ячейки с `alias`, единицы измерения и комментарии из соседней колонки);
- `App::VarSet` (FreeCAD 1.0+ свойства `PropertyLength`, `PropertyAngle`, `PropertyForce`, `PropertyPressure`, `PropertyFloat`, `PropertyInteger`);
- `Sketcher::SketchObject` (именованные размерные ограничения `Distance`, `Diameter`, `Radius`, `Angle` с автоконвертацией `deg <-> rad`);
- `PartDesign::Pad`, `Pocket`, `Revolution`, `Fillet`, `Chamfer` (квалифицированные свойства `Pad.Length`, `Fillet.Radius`).

### Генерация готовых ГОСТ-шаблонов `.FCStd`

```bash
openmath cad template --list
openmath cad template shaft -o reducer_shaft.FCStd --set "d_shaft=45 mm,L_total=350" --emit-macro
openmath cad template flange -o flange_dn100.FCStd --emit-macro
```

Доступные шаблоны: `shaft` (вал ступенчатый Ra40), `ibeam` (двутавр ГОСТ 8239), `flange` (фланец ГОСТ 33259), `plate` (монтажная пластина СП 16).

### Двусторонний обмен через CLI

```bash
# 1. Экспорт вычисленных выходных переменных расчёта в 3D-модель FreeCAD
openmath cad export examples/gost_bolt_flange_joint.omath.json \
  --target flange_dn100.FCStd --vars D_outer,d_hole,t_flange --emit-macro

# 2. Инспекция переменных в CAD-модели
openmath cad inspect flange_dn100.FCStd

# 3. Импорт изменённых размеров из CAD обратно в расчёт с немедленным пересчётом
openmath cad import examples/gost_bolt_flange_joint.omath.json \
  --source flange_dn100.FCStd --vars PN -o recalculated.omath.json
```

### Пакетная генерация серии 3D-вариантов (`batch_cad_variants`)

```python
from openmath.cad import batch_cad_variants

summary = batch_cad_variants(
    template="examples/shaft_machine_design.omath.json",
    cad_template="reducer_shaft.FCStd",
    variants=[
        {"name": "Вал 12 кВт", "inputs": {"P": {"value": 12, "units": "kW"}}},
        {"name": "Вал 24 кВт", "inputs": {"P": {"value": 24, "units": "kW"}}},
    ],
    out_dir="out/shaft_series",
    names=["d_calc", "d_std"],
    name_map={"d_std": "d_shaft"},
    emit_macro=True,
)
```

В `out_dir` формируются обновлённые `.FCStd`, `.FCMacro`, `summary.csv` (UTF-8-SIG, `;`) и `summary.json`.

## 4. 2D DXF R12 сечения профилей ГОСТ

Чистый Python-генератор DXF R12 (`AC1009`, миллиметры, слои `CONTOUR`, `AXES`, `HOLES`, `TEXT`) напрямую открывается в КОМПАС-3D, NanoCAD, AutoCAD и FreeCAD:

```bash
openmath cad dxf ibeam --profile 20 -o ibeam20.dxf
openmath cad dxf channel --profile 16 -o channel16.dxf
openmath cad dxf angle --profile 75x6 -o angle75x6.dxf
openmath cad dxf flange --set "DN=100,D_outer=220,D_bolt=180,d_hole=18,n_bolts=8" -o flange.dxf
openmath cad dxf pipe --profile 108x4 -o pipe108.dxf
openmath cad dxf box --profile 100x60x4 -o box100x60.dxf
```

## 5. Параметрический OpenSCAD (`.scad`)

```bash
openmath cad openscad examples/gost_bolt_flange_joint.omath.json \
  --template flange -o flange.scad
```

Мост `OpenSCADBridge` также поддерживает обратное чтение переменных из `.scad` (`openmath cad inspect flange.scad`, `openmath cad import ...`) и точечное обновление параметров в существующем `.scad` без потери 3D-геометрии.

## 6. REST API и MCP

- REST: `POST /api/cad/inspect`, `POST /api/cad/export`, `POST /api/cad/import`, `POST /api/cad/batch`, `GET /api/cad/doctor`, `GET /api/cad/templates`, `POST /api/cad/templates/{kind}`, `POST /api/cad/dxf`, `POST /api/cad/openscad`.
- MCP (`openmath-mcp`): инструмент `cad_sync_variables` (`action`: `inspect` | `export` | `import` | `batch`).
