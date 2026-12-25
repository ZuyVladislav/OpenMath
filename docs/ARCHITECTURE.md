# Архитектура OpenMath

OpenMath — открытая инженерная расчётная среда (Apache-2.0, 0% GPL/AGPL/LGPL в рантайме), совместимая с форматом PTC Mathcad Prime (`.mcdx`) и собственным декларативным форматом расчётных листов `.omath.json`.

## Слои архитектуры

```text
+------------------------------------------------------------------------+
|  Клиенты: Web 2D WYSIWYG Canvas (React/MathLive) | Tauri v2 | CLI | MCP |
+------------------------------------+-----------------------------------+
                                     | REST (/api/*) & JSON-RPC 2.0 (/mcp)
+------------------------------------v-----------------------------------+
|  Service & API Layer: openmath/server.py, service.py, mcp_server.py    |
+-------+----------------+----------------+---------------+--------------+
        |                |                |               |
+-------v------+  +------v-------+  +-----v------+  +-----v-------------+
| Core Engine  |  | MCDX OPC/XML |  | Exporters  |  | CAD Bridges       |
| evaluator.py |  | reader.py    |  | pdf_exp    |  | kompas3d.py       |
| units (Pint) |  | writer.py    |  | docx_exp   |  | freecad_bridge.py |
| solver.py    |  | validator.py |  | omml.py    |  | dxf_profile.py    |
| program.py   |  | xsd/         |  | excel_io   |  | openscad_bridge.py|
| plotting.py  |  +--------------+  +------------+  | templates/doctor  |
| gost_catalog |                                    +-------------------+
+--------------+        +------------------+
                        | Batch & Linter   |
                        | batch.py         |
                        | excel_io.py      |
                        | linter.py        |
                        +------------------+
```

## Ключевые подсистемы

1. **Модель расчётного листа (`openmath/models.py`)**:
   - `Worksheet` + упорядоченный список 2D-регионов `Region` (`math`, `text`, `table`, `plot`, `solve`, `program`, `area`).
   - Вычисление строго сверху вниз и слева направо (`page`, `y`, `x`, `id`), аналогично семантике Mathcad Prime.
2. **Расчётное ядро и единицы измерения (`openmath/engine/`, `openmath/units.py`)**:
   - Единый реестр физических единиц Pint с поддержкой СИ и русских ГОСТ-обозначений (`мм`, `м`, `кН`, `МПа`, `Нм`, `об/мин`, `град`, `рад`, `чел_ч`, `маш_ч`).
   - Встроенные инженерные справочники (`openmath/engine/gost_catalog.py`): сортаменты ГОСТ 8239/8240/8509/10704/30245/8278, стали ГОСТ 27772, болты ГОСТ 7798, бетон и арматура СП 63.13330, нагрузки СП 20.13330, устойчивость СП 16.13330.
   - Нелинейные решатели и оптимизация (`Find`, `Minimize`, `Maximize`, `Odesolve`), символьная алгебра SymPy, 2D/3D графики (включая декадные лог-сетки `10^k` и векторные поля `quiver`).
3. **Совместимость с `.mcdx` (`openmath/mcdx/`)**:
   - Чтение, запись и XSD/OPC-валидация архивов Mathcad Prime без установленного Mathcad.
   - Сохранение метаданных, алиасов `input`/`output`, таблиц, областей и формул.
4. **Документный экспорт (`openmath/exporters/`, `openmath/excel_io.py`)**:
   - Векторный PDF A4 с опциональной рамкой и основной надписью ГОСТ 2.104-2006, двухпроходными колонтитулами («Лист X из Y») и переносом многостраничных таблиц ГОСТ 2.105.
   - Word `.docx` с нативными математическими формулами OMML (`<m:oMath>`) и совместимостью с MS Word 365.
   - Пакетный Excel-ввод/вывод `.xlsx` на чистом OOXML (`zipfile` + `lxml.etree`) без сторонних GPL-библиотек.
5. **Параметрические CAD-мосты (`openmath/cad/`)**:
   - Единый интерфейс `CadBridge` + `CadParameter` с автоматической Pint-конвертацией единиц (`м <-> мм`, `рад <-> град`).
   - Поддержка КОМПАС-3D (Windows COM API 7/5, включая рекурсивные подсборки `.a3d`), FreeCAD (нативный Python API + кроссплатформенный headless ZIP/`Document.xml` движок для `Spreadsheet::Sheet`, `App::VarSet`, `Sketcher::SketchObject`, `PartDesign`), 2D DXF R12 ГОСТ-профилей, OpenSCAD (`.scad`) и JSON-манифестов.
6. **Инженерный линтер (`openmath/linter.py`) и автоматизация (`openmath/mcp_server.py`)**:
   - Статический и динамический контроль листов (`openmath lint --strict`).
   - Встроенный MCP-сервер (`openmath-mcp`, JSON-RPC 2.0, спецификация `2025-03-26`) по `stdio` и Streamable HTTP (`POST /mcp`).

## Политика лицензий и качества

- Лицензия проекта: **Apache-2.0** (см. `LICENSE`, `NOTICE`, `THIRD_PARTY_NOTICES.md`).
- В рантайме и зависимостях поддерживается **0% GPL/AGPL/LGPL/SSPL** — проверяется автоматически тестом `tests/test_licenses_and_hygiene.py`.
