# Руководство инженера OpenMath

OpenMath — среда для инженерных расчётов с автоматическим контролем физических единиц, 2D-холстом формата A4, экспортом в ГОСТ PDF / Word DOCX (OMML) / Mathcad Prime `.mcdx`, пакетным расчётом вариантов из Excel и связкой с 3D САПР.

## 1. Быстрый старт

```bash
# Установка из исходников (Python 3.11+)
pip install -e .

# Запуск веб-интерфейса на http://127.0.0.1:8000
openmath serve

# Расчёт листа из консоли
openmath eval examples/shaft_machine_design.omath.json
```

## 2. Физические единицы и ГОСТ/СП справочники

Все формулы автоматически проверяют размерности через Pint. Поддерживаются как международные, так и русские обозначения единиц:
- Длина: `мм`, `см`, `м`, `mm`, `cm`, `m`;
- Сила и давление/напряжения: `Н`, `кН`, `Па`, `кПа`, `МПа`, `ГПа`, `N`, `kN`, `MPa`;
- Момент и мощность: `Нм`, `кНм`, `Вт`, `кВт`, `об/мин`, `N*m`, `kN*m`, `kW`, `rpm`;
- Углы: `град`, `рад`, `deg`, `rad`.

Встроенные нормативные функции:
- Прокат: `gost_ibeam("20", "Wx")`, `gost_pick_ibeam(W_req)`, `gost_channel`, `gost_angle`, `gost_pipe`, `gost_box`, `gost_bent_channel`;
- Материалы и крепёж: `gost_steel("С245", "Ry")`, `gost_bolt("M16", "Abn")`, `gost_bolt_class("8.8", "Rbt")`;
- Строительные нормы: `sp_concrete("B25", "Rb")`, `sp_rebar("A500", "Rs")`, `sp_phi(lambda_bar, "b")`, `sp_snow("III")`, `sp_wind("II")`.

Готовые примеры находятся в каталоге `examples/`:
- `beam_bending_sopromat.omath.json` — изгиб балки (сопромат);
- `shaft_machine_design.omath.json` — проектный расчёт вала редуктора;
- `sp63_rc_beam_flexure.omath.json` — расчёт ж/б балки по СП 63.13330;
- `gost_bolt_flange_joint.omath.json` — расчёт болтового фланцевого соединения ГОСТ 33259;
- `enir_construction_earthwork.omath.json` — расчёт трудозатрат по ЕНиР;
- `bode_and_vector_field.omath.json` — логарифмические графики Боде и векторное поле `quiver`.

## 3. Проверка качества расчётного листа (`openmath lint`)

Перед сдачей отчёта или запуском серии вариантов проверьте лист инженерным линтером:

```bash
openmath lint examples/sp63_rc_beam_flexure.omath.json --strict
openmath lint sheet.mcdx --json
```

Линтер проверяет:
- ошибки вычисления и несовместимость физических единиц (`E001`, `E002`);
- `NaN` / `Inf` в результатах (`E003`);
- неопределённые переменные с подсказкой ближайшего имени (`E004`);
- неиспользуемые определения (`W001`) и дублирующиеся алиасы (`W002`);
- выход блоков за границы страницы A4 и наезд на основную надпись ГОСТ 2.104 (`W003`, `W004`).

## 4. Экспорт отчётов и работа с `.mcdx`

```bash
# Экспорт в PDF с рамкой ГОСТ, Word DOCX (нативные формулы OMML) или Mathcad Prime .mcdx
openmath export examples/shaft_machine_design.omath.json -o report.pdf
openmath export examples/shaft_machine_design.omath.json -o report.docx
openmath export examples/shaft_machine_design.omath.json -o sheet.mcdx

# Инспекция и XSD/OPC-валидация внешнего файла Mathcad Prime
openmath inspect-mcdx sheet.mcdx --validate
```

## 5. Пакетный расчёт вариантов из Excel `.xlsx` / `.csv` / `.json`

Подготовьте таблицу вариантов в Excel (`.xlsx`) или CSV с единицами измерения в заголовках столбцов (`Вариант`, `P [kW]`, `n [rpm]`):

```bash
openmath batch examples/shaft_machine_design.omath.json \
  --variants variants.xlsx \
  --outputs d_calc,d_std,tau_fact \
  --formats omath,pdf,docx \
  --out-dir out/variants
```

На выходе автоматически формируются расчётные файлы по каждому варианту и сводные таблицы `summary.xlsx` (в строгом деловом стиле без цветных заливок, с тонкими рамками и автошириной столбцов), `summary.csv` (UTF-8-SIG, `;`) и `summary.json`.

## 6. Связь с 3D САПР и документация

Подробное руководство по двусторонней синхронизации с КОМПАС-3D, FreeCAD, DXF R12 и OpenSCAD приведено в [CAD_INTEGRATION.md](CAD_INTEGRATION.md), а инструкции по установке на Astra Linux / РЕД ОС / Docker — в [LINUX_DEPLOYMENT.md](LINUX_DEPLOYMENT.md).
