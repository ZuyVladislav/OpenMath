"""OpenMath calculation engine (SymPy + Pint + NumPy + SciPy)."""

from openmath.engine.evaluator import evaluate_worksheet
from openmath.engine.latex_parser import expr_to_latex, latex_to_expr
from openmath.engine.plotting import build_plot_svg, evaluate_plot_region
from openmath.engine.program import execute_program_block
from openmath.engine.solver import execute_solve_block

__all__ = [
    "evaluate_worksheet",
    "latex_to_expr",
    "expr_to_latex",
    "evaluate_plot_region",
    "build_plot_svg",
    "execute_solve_block",
    "execute_program_block",
]
