# OpenMath Engineering Cookbook

Практическая книга рецептов для инженеров-расчётчиков, конструкторов и руководителей КБ: 8 готовых сценариев формата «скопировал и запустил».

См. также: [CLI_AND_API_REFERENCE.md](CLI_AND_API_REFERENCE.md), [SDK_AND_PLUGINS.md](SDK_AND_PLUGINS.md), [CAD_INTEGRATION.md](CAD_INTEGRATION.md), [VERIFICATION_BOOK.md](VERIFICATION_BOOK.md).

---

## Рецепт 1. Инженерный расчёт с физическими единицами Pint и подписанным PDF (Fluent Python SDK)

Создаёт расчётный лист балки с автоматическим контролем размерностей, проверкой запаса прочности и публикацией в Word (OMML), Excel (с живыми формулами проверок) и PDF со штампом подлинности SHA-256:

```python
from openmath import Sheet

sheet = (
    Sheet("Расчет стальной балки перекрытия", author="И. И. Иванов", gost_frame=True)
    .heading("1. Исходные данные")
    .define("L := 6 m")
    .define("q := 18 kN/m")
    .define("W_x := 450 cm^3")
    .define("R_y := 240 MPa")
    .heading("2. Проверка прочности")
    .define_eval("M_max := q * L^2 / 8", unit="kN*m", show_substitution=True)
    .define_eval("sigma := M_max / W_x", unit="MPa")
    .define_eval("k_safety := R_y / sigma")
    .evaluate()
)

print("M_max =", sheet.quantity("M_max").to("kN*m"))
print("k_safety =", round(sheet["k_safety"], 3))

sheet.to_pdf("out/Beam Report.pdf", signed=True)
sheet.to_docx("out/Beam Report.docx")
sheet.to_xlsx("out/Beam Report.xlsx")
```

---

## Рецепт 2. Параметрический перебор N вариантов и сводный PDF-альбом (`openmath batch`)

Пересчитывает таблицу вариантов (`variants.csv` или `variants.xlsx`) в 4 потока, выгружает сводную таблицу Excel и склеивает все варианты в единый `Batch Album.pdf` с закладками:

```bash
openmath batch examples/beam_bending_sopromat.omath.json \
  --variants variants.xlsx \
  --outputs M_max,sigma,k_zap,f_max \
  --formats omath,pdf,docx \
  --workers 4 \
  --merge-pdf \
  --out-dir out/batch_run
```

---

## Рецепт 3. Оптимизация параметров сечения с инженерными ограничениями (`openmath optimize`)

Подбирает минимальные габариты сечения с сохранением всех физических единиц Pint при соблюдении ограничений прочности и жёсткости:

```bash
openmath optimize examples/beam_bending_sopromat.omath.json \
  --var L=3:6:m \
  --var q=10:25:kN/m \
  --minimize sigma \
  --constraint "k_zap >= 1.5" \
  --method auto \
  -o out/optimized_beam.omath.json
```

---

## Рецепт 4. 2D/3D МКЭ и балка на упругом основании Винклера

Прямой расчёт 2D пластины (плоское напряжённое состояние, Мизес), 3D пространственной рамы и фундаментной балки на грунтовом основании Винклера через встроенный решатель `scipy.sparse`:

```python
from openmath import Sheet

s = (
    Sheet("Фундаментная балка на основании Винклера")
    .define("wb := fem_winkler_beam(10 m, 5e7 N*m^2, 2e7 N/m^2, [['point', 3 m, 350 kN], ['point', 7 m, 420 kN]], 'free_free', 60)")
    .define_eval("w_max := winkler_w_max(wb)", unit="mm")
    .define_eval("M_max := winkler_M_max(wb)", unit="kN*m")
    .define_eval("p_max := winkler_p_max(wb)", unit="kPa")
    .evaluate()
)
print(f"w_max={s['w_max']:.2f} mm, M_max={s['M_max']:.1f} kN*m, p_max={s['p_max']:.1f} kPa")
```

---

## Рецепт 5. Двусторонний Jupyter Notebook (`.ipynb`) и импорт CSV/TSV датчиков

Импорт лога испытательного стенда `.csv` (с автоопределением `,`/`;`/`\t`, UTF-8 BOM и единиц `[s]`/`(kN)`) в живой расчёт OpenMath и экспорт в исполняемый Jupyter Notebook (`nbformat 4.5`):

```bash
# 1. Импорт CSV-данных стенда в .omath.json и отчёт Word с OMML-формулами
openmath convert sensor_test.csv out/sensor_report.docx

# 2. Экспорт расчётного листа в исполняемый Jupyter Notebook (.ipynb)
openmath export examples/beam_bending_sopromat.omath.json -o out/beam_notebook.ipynb

# 3. Обратный импорт отредактированного .ipynb обратно в OpenMath
openmath convert out/beam_notebook.ipynb out/beam_roundtrip.omath.json
```

---

## Рецепт 6. Массовая миграция архива расчётов КБ (`openmath convert-dir`)

Рекурсивно конвертирует дерево папок с файлами Mathcad Prime (`.mcdx`), SMath Studio (`.sm`), MATLAB (`.m`), Excel (`.xlsx`), Jupyter (`.ipynb`) и CSV в выбранный формат в многопоточном режиме:

```bash
openmath convert-dir legacy_calcs/ migrated_docx/ --to docx --workers 4 --json
```

---

## Рецепт 7. Инженерный CI/CD и автоматический регресс-контроль (`ci-init` + `openmath test`)

Генерирует готовый конвейер GitHub Actions или GitLab CI для репозитория проектного отдела и прогоняет декларативный регресс-набор с выгрузкой JUnit XML:

```bash
# Создать .github/workflows/openmath-check.yml (или --provider gitlab для .gitlab-ci.yml)
openmath ci-init --provider github --sheets-dir calculations --suite calculations/suite.omath.test.json

# Локальный прогон официального регресс-набора (20 отраслевых примеров) с JUnit XML
openmath test examples/official_suite.omath.test.json --junit-xml reports/openmath-junit.xml
```

---

## Рецепт 8. Параметрический CAD: 2D DXF ГОСТ 2.104, 3D STL и STEP AP214

Выгружает готовые к открытию в AutoCAD / nanoCAD / КОМПАС-3D чертежи DXF R12 со слоями (`CONTOUR`, `AXIS`, `DIMENSIONS`, `TEXT`, `FRAME`) и основной надписью ГОСТ 2.104, watertight 3D STL и макросы STEP AP214 для FreeCAD:

```bash
# 1. Параметрический 2D-чертёж фланца ГОСТ 33259 с рамкой и основной надписью ГОСТ 2.104
openmath cad dxf flange_drawing --set D=260,d=125,D1=210,n=8,d_hole=20 \
  --gost-frame --designation "КБ-33259.01" --material "Сталь 09Г2С" \
  -o out/flange_drawing.dxf

# 2. Водонепроницаемая 3D STL-модель зубчатого колеса (или сосуда давления)
openmath cad stl spur_gear --set m=4,z=24,b=30,d_bore=28 -o out/spur_gear.stl

# 3. Макрос FreeCAD (.FCMacro) для генерации твердотельной B-Rep геометрии STEP AP214
openmath cad step-macro flange --set D_outer=220,d_bore=108,thickness=22 \
  --step-out out/flange.step -o out/build_flange.FCMacro

# 4. Ведомость материалов (BOM / Спецификация) в строгом монохромном Word .docx
openmath bom examples/gost_bolt_flange_joint.omath.json --format docx -o out/flange_bom.docx
```
