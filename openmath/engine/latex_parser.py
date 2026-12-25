"""Bidirectional converter between MathLive LaTeX and canonical OpenMath expressions."""

from __future__ import annotations

import re

# Greek letter mapping (LaTeX command <-> canonical Unicode identifier)
LATEX_TO_GREEK: dict[str, str] = {
    r"\alpha": "α",
    r"\beta": "β",
    r"\gamma": "γ",
    r"\delta": "δ",
    r"\epsilon": "ε",
    r"\varepsilon": "ε",
    r"\zeta": "ζ",
    r"\eta": "η",
    r"\theta": "θ",
    r"\vartheta": "θ",
    r"\iota": "ι",
    r"\kappa": "κ",
    r"\lambda": "λ",
    r"\mu": "μ",
    r"\nu": "ν",
    r"\xi": "ξ",
    r"\pi": "π",
    r"\rho": "ρ",
    r"\sigma": "σ",
    r"\tau": "τ",
    r"\upsilon": "υ",
    r"\phi": "φ",
    r"\varphi": "φ",
    r"\chi": "χ",
    r"\psi": "ψ",
    r"\omega": "ω",
    r"\Gamma": "Γ",
    r"\Delta": "Δ",
    r"\Theta": "Θ",
    r"\Lambda": "Λ",
    r"\Xi": "Ξ",
    r"\Pi": "Π",
    r"\Sigma": "Σ",
    r"\Phi": "Φ",
    r"\Psi": "Ψ",
    r"\Omega": "Ω",
}

GREEK_TO_LATEX: dict[str, str] = {
    "α": r"\alpha",
    "β": r"\beta",
    "γ": r"\gamma",
    "δ": r"\delta",
    "ε": r"\varepsilon",
    "ζ": r"\zeta",
    "η": r"\eta",
    "θ": r"\theta",
    "ι": r"\iota",
    "κ": r"\kappa",
    "λ": r"\lambda",
    "μ": r"\mu",
    "ν": r"\nu",
    "ξ": r"\xi",
    "π": r"\pi",
    "ρ": r"\rho",
    "σ": r"\sigma",
    "τ": r"\tau",
    "υ": r"\upsilon",
    "φ": r"\varphi",
    "χ": r"\chi",
    "ψ": r"\psi",
    "ω": r"\omega",
    "Γ": r"\Gamma",
    "Δ": r"\Delta",
    "Θ": r"\Theta",
    "Λ": r"\Lambda",
    "Ξ": r"\Xi",
    "Π": r"\Pi",
    "Σ": r"\Sigma",
    "Φ": r"\Phi",
    "Ψ": r"\Psi",
    "Ω": r"\Omega",
}


def _find_matching_brace(s: str, start: int) -> int:
    """Return index of matching '}' for '{' at start, or -1."""
    depth = 0
    for idx in range(start, len(s)):
        if s[idx] == "{":
            depth += 1
        elif s[idx] == "}":
            depth -= 1
            if depth == 0:
                return idx
    return -1


def _replace_fracs(s: str) -> str:
    """Recursively replace \\frac{a}{b} and \\dfrac{a}{b} with ((a)/(b))."""
    for cmd in (r"\dfrac", r"\tfrac", r"\frac"):
        while cmd in s:
            pos = s.find(cmd)
            b1_start = s.find("{", pos + len(cmd))
            if b1_start == -1:
                break
            b1_end = _find_matching_brace(s, b1_start)
            if b1_end == -1:
                break
            b2_start = s.find("{", b1_end + 1)
            if b2_start == -1:
                break
            b2_end = _find_matching_brace(s, b2_start)
            if b2_end == -1:
                break
            num = _replace_fracs(s[b1_start + 1 : b1_end])
            den = _replace_fracs(s[b2_start + 1 : b2_end])
            s = s[:pos] + f"(({num})/({den}))" + s[b2_end + 1 :]
    return s


def _replace_sqrt(s: str) -> str:
    """Replace \\sqrt[n]{x} and \\sqrt{x} with nthroot/sqrt calls."""
    while r"\sqrt" in s:
        pos = s.find(r"\sqrt")
        cur = pos + 5
        while cur < len(s) and s[cur].isspace():
            cur += 1
        nth = None
        if cur < len(s) and s[cur] == "[":
            end_br = s.find("]", cur)
            if end_br != -1:
                nth = s[cur + 1 : end_br].strip()
                cur = end_br + 1
        while cur < len(s) and s[cur].isspace():
            cur += 1
        if cur >= len(s) or s[cur] != "{":
            break
        end_b = _find_matching_brace(s, cur)
        if end_b == -1:
            break
        inner = _replace_sqrt(s[cur + 1 : end_b])
        if nth:
            rep = f"(({inner})**(1/({nth})))"
        else:
            rep = f"sqrt({inner})"
        s = s[:pos] + rep + s[end_b + 1 :]
    return s


def _replace_matrices(s: str) -> str:
    """Convert \\begin{bmatrix}...\\end{bmatrix} (and pmatrix/matrix) to matrix([[...]])."""
    pattern = re.compile(
        r"\\begin\{(?:b|p|v)?matrix\}(.*?)\\end\{(?:b|p|v)?matrix\}",
        re.DOTALL,
    )

    def _conv(m: re.Match[str]) -> str:
        body = m.group(1).strip()
        rows = [r.strip() for r in re.split(r"\\\\", body) if r.strip()]
        parsed_rows = []
        for row in rows:
            cols = [c.strip() for c in row.split("&")]
            parsed_rows.append("[" + ", ".join(cols) + "]")
        return "matrix([" + ", ".join(parsed_rows) + "])"

    return pattern.sub(_conv, s)


def latex_to_expr(latex: str) -> str:
    """Convert MathLive / KaTeX LaTeX string into a canonical OpenMath expression."""
    if not latex:
        return ""
    s = latex.strip()
    # Remove decorative sizing and spacing tokens
    s = re.sub(r"\\(?:left|right|big|Big|bigg|Bigg)\b", "", s)
    s = s.replace(r"\,", " ").replace(r"\;", " ").replace(r"\:", " ").replace(r"\!", "")
    s = s.replace(r"\quad", " ").replace(r"\qquad", " ")
    s = s.replace(r"\coloneqq", ":=").replace(r"\assign", ":=")
    s = s.replace(r"\rightarrow", "->").replace(r"\to", "->")
    s = s.replace(r"\le", "<=").replace(r"\leq", "<=").replace(r"\ge", ">=").replace(r"\geq", ">=")
    s = s.replace(r"\neq", "!=").replace(r"\ne", "!=")
    s = s.replace(r"\cdot", "*").replace(r"\times", "*").replace("·", "*").replace("×", "*")
    s = s.replace("−", "-").replace("–", "-")

    # Convert matrices first
    s = _replace_matrices(s)
    # Convert fractions & roots
    s = _replace_fracs(s)
    s = _replace_sqrt(s)

    # Integral: \int_{a}^{b} expr \, dx -> integrate(expr, x, a, b)
    int_pat = re.compile(
        r"\\int_\{([^}]+)\}\^\{([^}]+)\}\s*(.+?)\s*\\?mathrm\{?d\}?([A-Za-z])"
    )
    s = int_pat.sub(r"integrate(\3, \4, \1, \2)", s)
    int_pat2 = re.compile(r"\\int_\{([^}]+)\}\^\{([^}]+)\}\s*(.+?)\s*d([A-Za-z])\b")
    s = int_pat2.sub(r"integrate(\3, \4, \1, \2)", s)

    # Sum: \sum_{i=a}^{b} expr -> summation(expr, i, a, b)
    sum_pat = re.compile(r"\\sum_\{([A-Za-z_]\w*)=([^}]+)\}\^\{([^}]+)\}\s*(.+)")
    s = sum_pat.sub(r"summation(\4, \1, \2, \3)", s)

    # Unwrap \mathrm{...}, \text{...}, \operatorname{...}
    for wrapper in (r"\operatorname", r"\mathrm", r"\text", r"\mathbf", r"\mathit"):
        while wrapper + "{" in s:
            pos = s.find(wrapper + "{")
            b_start = pos + len(wrapper)
            b_end = _find_matching_brace(s, b_start)
            if b_end == -1:
                break
            inner = s[b_start + 1 : b_end]
            s = s[:pos] + inner + s[b_end + 1 :]

    # Standard trig/log functions
    for fn in ("sin", "cos", "tan", "cot", "asin", "acos", "atan", "sinh", "cosh", "tanh", "ln", "log", "exp", "min", "max"):
        s = re.sub(rf"\\{fn}\b", fn, s)

    # Replace Greek commands (longest first)
    for cmd in sorted(LATEX_TO_GREEK.keys(), key=len, reverse=True):
        s = re.sub(re.escape(cmd) + r"(?![A-Za-z])", LATEX_TO_GREEK[cmd], s)

    # Subscripts: x_{max} -> x_max
    s = re.sub(r"_\{([A-Za-zА-Яа-яЁё0-9_]+)\}", r"_\1", s)

    # Exponents: ^{expr} -> **(expr), ^2 -> **2
    while "^{" in s:
        pos = s.find("^{")
        end_b = _find_matching_brace(s, pos + 1)
        if end_b == -1:
            break
        inner = s[pos + 2 : end_b]
        s = s[:pos] + f"**({inner})" + s[end_b + 1 :]
    s = re.sub(r"\^([A-Za-z0-9]+)", r"**\1", s)

    # Replace leftover curly braces with parentheses
    s = s.replace("{", "(").replace("}", ")")
    s = re.sub(r"\s+", " ", s).strip()
    return s


def identifier_to_latex(name: str) -> str:
    """Format an engineering variable identifier (e.g. 'sigma_max', 'σ_adm', 'M_x') into LaTeX."""
    if not name:
        return ""
    if "_" in name:
        base, sub = name.split("_", 1)
        base_tex = _token_to_latex(base)
        sub_tex = sub.replace("_", r"\_")
        if len(sub) > 1 and sub.isalpha():
            return rf"{base_tex}_{{\mathrm{{{sub_tex}}}}}"
        return rf"{base_tex}_{{{sub_tex}}}"
    return _token_to_latex(name)


def _token_to_latex(tok: str) -> str:
    if tok in GREEK_TO_LATEX:
        return GREEK_TO_LATEX[tok]
    # Named greek ASCII identifiers
    ascii_greek = {
        "alpha": r"\alpha",
        "beta": r"\beta",
        "gamma": r"\gamma",
        "delta": r"\delta",
        "epsilon": r"\varepsilon",
        "eta": r"\eta",
        "theta": r"\theta",
        "lambda": r"\lambda",
        "mu": r"\mu",
        "nu": r"\nu",
        "pi": r"\pi",
        "rho": r"\rho",
        "sigma": r"\sigma",
        "tau": r"\tau",
        "phi": r"\varphi",
        "psi": r"\psi",
        "omega": r"\omega",
        "Delta": r"\Delta",
        "Sigma": r"\Sigma",
        "Omega": r"\Omega",
    }
    if tok in ascii_greek:
        return ascii_greek[tok]
    return tok


def expr_to_latex(expr: str) -> str:
    """Lightweight fallback formatter turning a canonical OpenMath expression into clean LaTeX."""
    if not expr:
        return ""
    s = expr.strip()
    op_tex = ""
    if ":=" in s:
        lhs, rhs = s.split(":=", 1)
        return f"{expr_to_latex(lhs)} := {expr_to_latex(rhs)}"
    if "->" in s:
        lhs, rhs = s.split("->", 1)
        return rf"{expr_to_latex(lhs)} \rightarrow {expr_to_latex(rhs)}"
    if "=" in s and not any(x in s for x in ("<=", ">=", "!=", "==")):
        lhs, rhs = s.split("=", 1)
        if not rhs.strip():
            return f"{expr_to_latex(lhs)} ="
        return f"{expr_to_latex(lhs)} = {expr_to_latex(rhs)}"

    # Replace sqrt(...)
    s = re.sub(r"\bsqrt\(([^()]+)\)", r"\\sqrt{\1}", s)
    # Powers
    s = re.sub(r"\*\*([0-9]+)", r"^{\1}", s)
    s = re.sub(r"\*\*\(([^()]+)\)", r"^{\1}", s)
    # Replace * with \cdot
    s = s.replace("*", r" \cdot ")
    # Replace Greek Unicode characters
    for ch, cmd in GREEK_TO_LATEX.items():
        s = s.replace(ch, cmd + " ")
    # Replace subscripts like sigma_max
    def _sub_rep(m: re.Match[str]) -> str:
        return identifier_to_latex(m.group(0))

    s = re.sub(r"\b[A-Za-zΑ-Ωα-ω]+_[A-Za-zА-Яа-яЁё0-9_]+\b", _sub_rep, s)
    return s.strip() + op_tex
