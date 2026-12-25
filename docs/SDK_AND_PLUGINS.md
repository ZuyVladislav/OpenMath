# OpenMath Python SDK, Plugins & Jupyter Integration

OpenMath provides a fluent Python SDK (`Sheet`), a Jupyter Notebook / JupyterLab integration (`_repr_html_()` and `.ipynb` import), and a zero-dependency user plugin registry (`openmath.plugins`).

## 1. Python Fluent SDK (`Sheet`)

Build, evaluate, lint, inspect, and export engineering calculation sheets directly from Python:

```python
from openmath import Sheet

sheet = (
    Sheet("Расчет стальной балки", author="Инженер", gost_frame=True)
    .heading("1. Исходные данные")
    .define("L := 5 m")
    .define("q := 24 kN/m")
    .define("W_x := 285 cm^3")
    .heading("2. Проверка прочности")
    .define_eval("M_max := q * L^2 / 8", unit="kN*m")
    .define_eval("sigma_max := M_max / W_x", unit="MPa")
    .plot("q * L * x / 2 - q * x^2 / 2", var="x", x_min="0 m", x_max="5 m", title="M(x)")
    .evaluate()
)

print("M_max =", sheet["M_max"], "kN*m")
print("sigma_max =", sheet.quantity("sigma_max"))

report = sheet.lint(strict=True)
assert report.ok

sheet.to_pdf("beam_report.pdf")
sheet.to_docx("beam_report.docx")
sheet.to_mcdx("beam_report.mcdx")
sheet.to_html("beam_report.html")
sheet.to_latex("beam_report.tex")
sheet.to_markdown("beam_report.md")
```

### Loading Existing Sheets

```python
s_json = Sheet.from_file("examples/eurocode3_steel_beam.omath.json").evaluate()
s_mcdx = Sheet.from_file("calculation.mcdx").evaluate()
s_nb = Sheet.from_file("analysis.ipynb").evaluate()
```

## 2. Jupyter Notebook & JupyterLab Integration

### Rich Inline Rendering (`_repr_html_()`)

Evaluating a `Sheet` at the end of a Jupyter cell automatically invokes `_repr_html_()` and renders the calculation sheet inline with MathML formulas (`<math>`), inline SVG plots, and monochrome engineering tables.

### Importing `.ipynb` Notebooks

Convert an existing Jupyter notebook (Markdown headings + Python formulas with optional `# [unit]` comments) into an OpenMath `.omath.json` worksheet:

```python
from openmath.sdk import import_jupyter_notebook

ws = import_jupyter_notebook("beam_calc.ipynb", gost_frame=True)
```

Or via CLI:

```bash
openmath convert beam_calc.ipynb beam_calc.omath.json
openmath convert beam_calc.ipynb beam_calc.pdf
openmath convert beam_calc.ipynb beam_calc.mcdx
```

Unit comments in Python cells are recognized automatically:

```python
L = 6.0  # [m]
q = 18.0  # [kN/m]
M_max = q * L**2 / 8  # [kN*m]
```

## 3. User Plugin System (`openmath.plugins`)

Extend the OpenMath calculation engine with custom corporate or domain-specific functions without modifying the core engine.

### Runtime Registration

```python
from openmath.plugins import register_plugin_function
from openmath import Sheet

def flange_bolt_torque(F_preload, d_bolt, k_nut=0.2):
    return k_nut * F_preload * d_bolt

register_plugin_function(
    "flange_bolt_torque",
    flange_bolt_torque,
    description="Bolt tightening torque T = k * F * d",
    category="Fasteners",
)

s = (
    Sheet("Bolt torque")
    .define("F := 45 kN")
    .define("d := 20 mm")
    .define_eval("T_tight := flange_bolt_torque(F, d, 0.2)", unit="N*m")
    .evaluate()
)
```

### Directory Auto-Loading

Place `.py` modules inside a plugin directory using either `OPENMATH_PLUGINS`, a `register(reg)` hook, or `@plugin_function(...)`:

```python
from openmath.plugins import plugin_function

@plugin_function("reynolds_pipe", description="Pipe Reynolds number", category="Hydraulics")
def reynolds_pipe(v, d, nu):
    return (v * d / nu).to_base_units().magnitude
```

Load the directory from Python or CLI:

```python
from openmath.plugins import load_plugins_from_dir
load_plugins_from_dir("./my_plugins")
```

```bash
openmath plugins list
openmath plugins list --dir ./my_plugins --json
```

### Python Packaging Entry Points

Third-party Python packages can automatically advertise OpenMath functions in `pyproject.toml`:

```toml
[project.entry-points."openmath.plugins"]
my_stress_fn = "my_company_engineering.stress:compute_von_mises"
```

Load all installed entry-point plugins with:

```python
from openmath.plugins import load_entry_point_plugins
load_entry_point_plugins()
```
