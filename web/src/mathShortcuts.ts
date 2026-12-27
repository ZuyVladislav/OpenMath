/**
 * Ultra-fast (< 1 ms) Mathcad Prime compatible keyboard UX utilities:
 * - Ctrl+G Greek letter conversion (`a` -> `\alpha` / `α`, `s` -> `\sigma` / `σ`, ...)
 * - Pre-indexed function, unit, and worksheet-variable autocomplete
 * - Zero external dependencies, Apache-2.0
 */

export interface GreekMapping {
  latex: string;
  unicode: string;
  name: string;
}

export const MATHCAD_GREEK_MAP: Record<string, GreekMapping> = {
  a: { latex: "\\alpha", unicode: "α", name: "alpha" },
  b: { latex: "\\beta", unicode: "β", name: "beta" },
  g: { latex: "\\gamma", unicode: "γ", name: "gamma" },
  G: { latex: "\\Gamma", unicode: "Γ", name: "Gamma" },
  d: { latex: "\\delta", unicode: "δ", name: "delta" },
  D: { latex: "\\Delta", unicode: "Δ", name: "Delta" },
  e: { latex: "\\varepsilon", unicode: "ε", name: "epsilon" },
  z: { latex: "\\zeta", unicode: "ζ", name: "zeta" },
  h: { latex: "\\eta", unicode: "η", name: "eta" },
  q: { latex: "\\theta", unicode: "θ", name: "theta" },
  Q: { latex: "\\Theta", unicode: "Θ", name: "Theta" },
  i: { latex: "\\iota", unicode: "ι", name: "iota" },
  k: { latex: "\\kappa", unicode: "κ", name: "kappa" },
  l: { latex: "\\lambda", unicode: "λ", name: "lambda" },
  L: { latex: "\\Lambda", unicode: "Λ", name: "Lambda" },
  m: { latex: "\\mu", unicode: "μ", name: "mu" },
  n: { latex: "\\nu", unicode: "ν", name: "nu" },
  x: { latex: "\\xi", unicode: "ξ", name: "xi" },
  X: { latex: "\\Xi", unicode: "Ξ", name: "Xi" },
  p: { latex: "\\pi", unicode: "π", name: "pi" },
  P: { latex: "\\Pi", unicode: "Π", name: "Pi" },
  r: { latex: "\\rho", unicode: "ρ", name: "rho" },
  s: { latex: "\\sigma", unicode: "σ", name: "sigma" },
  S: { latex: "\\Sigma", unicode: "Σ", name: "Sigma" },
  t: { latex: "\\tau", unicode: "τ", name: "tau" },
  u: { latex: "\\upsilon", unicode: "υ", name: "upsilon" },
  f: { latex: "\\varphi", unicode: "φ", name: "phi" },
  F: { latex: "\\Phi", unicode: "Φ", name: "Phi" },
  c: { latex: "\\chi", unicode: "χ", name: "chi" },
  y: { latex: "\\psi", unicode: "ψ", name: "psi" },
  Y: { latex: "\\Psi", unicode: "Ψ", name: "Psi" },
  w: { latex: "\\omega", unicode: "ω", name: "omega" },
  W: { latex: "\\Omega", unicode: "Ω", name: "Omega" },
};

export interface MathSuggestion {
  label: string;
  insertText: string;
  insertLatex: string;
  kind: "fn" | "unit" | "var" | "greek";
  hint: string;
}

const BUILTIN_FUNCTIONS: Array<[string, string]> = [
  ["sin", "sin(x)"],
  ["cos", "cos(x)"],
  ["tan", "tan(x)"],
  ["asin", "asin(x)"],
  ["acos", "acos(x)"],
  ["atan", "atan(x)"],
  ["atan2", "atan2(y, x)"],
  ["sinh", "sinh(x)"],
  ["cosh", "cosh(x)"],
  ["tanh", "tanh(x)"],
  ["sqrt", "sqrt(x)"],
  ["abs", "abs(x)"],
  ["exp", "exp(x)"],
  ["ln", "ln(x)"],
  ["log", "log(x, base)"],
  ["log10", "log10(x)"],
  ["ceil", "ceil(x)"],
  ["floor", "floor(x)"],
  ["round", "round(x, n)"],
  ["mod", "mod(a, b)"],
  ["sign", "sign(x)"],
  ["min", "min(A)"],
  ["max", "max(A)"],
  ["mean", "mean(v)"],
  ["median", "median(v)"],
  ["std", "std(v)"],
  ["stdev", "stdev(v)"],
  ["var", "var(v)"],
  ["sum", "sum(v)"],
  ["length", "length(v)"],
  ["rows", "rows(M)"],
  ["cols", "cols(M)"],
  ["det", "det(M)"],
  ["inv", "inv(M)"],
  ["transpose", "transpose(M)"],
  ["eigenvals", "eigenvals(M)"],
  ["eigenvecs", "eigenvecs(M)"],
  ["lsolve", "lsolve(A, b)"],
  ["matrix", "matrix([[a, b], [c, d]])"],
  ["vector", "vector(a, b, c)"],
  ["stack", "stack(A, B)"],
  ["augment", "augment(A, B)"],
  ["submatrix", "submatrix(M, r0, r1, c0, c1)"],
  ["identity", "identity(n)"],
  ["mrange", "mrange(start, stop, step)"],
  ["linspace", "linspace(a, b, n)"],
  ["interp", "interp(vs, vx, vy, x)"],
  ["linterp", "linterp(vx, vy, x)"],
  ["cspline", "cspline(vx, vy)"],
  ["polyroots", "polyroots(v)"],
  ["root", "root(f(x), x)"],
  ["Find", "Find(x)"],
  ["Minimize", "Minimize(f, x)"],
  ["Maximize", "Maximize(f, x)"],
  ["rkfixed", "rkfixed(y0, a, b, n, D)"],
  ["Odesolve", "Odesolve(y, b)"],
  ["fft", "fft(v)"],
  ["ifft", "ifft(v)"],
  ["slope", "slope(vx, vy)"],
  ["intercept", "intercept(vx, vy)"],
  ["corr", "corr(vx, vy)"],
  ["gost_steel", "gost_steel(grade, prop)"],
  ["gost_ibeam", "gost_ibeam(name, prop)"],
  ["gost_channel", "gost_channel(name, prop)"],
  ["gost_pipe", "gost_pipe(name, prop)"],
  ["beam_deflection", "beam_deflection(q, L, E, I)"],
  ["von_mises", "von_mises(sx, sy, txy)"],
  ["euler_buckling", "euler_buckling(E, I, L, mu)"],
  ["READEXCEL", 'READEXCEL("file.xlsx", "Sheet1", "A1:C5")'],
  ["READCSV", 'READCSV("file.csv")'],
  ["WRITEEXCEL", 'WRITEEXCEL("out.xlsx", M)'],
  ["WRITECSV", 'WRITECSV("out.csv", M)'],
];

const BUILTIN_UNITS: Array<[string, string]> = [
  ["mm", "длина"],
  ["cm", "длина"],
  ["m", "длина"],
  ["km", "длина"],
  ["in", "дюйм"],
  ["ft", "фут"],
  ["mm^2", "площадь"],
  ["cm^2", "площадь"],
  ["m^2", "площадь"],
  ["cm^3", "объем/момент сопр."],
  ["cm^4", "момент инерции"],
  ["mm^4", "момент инерции"],
  ["m^4", "момент инерции"],
  ["N", "сила"],
  ["kN", "сила"],
  ["MN", "сила"],
  ["kgf", "сила"],
  ["lbf", "сила"],
  ["Pa", "давление/напряж."],
  ["kPa", "давление/напряж."],
  ["MPa", "давление/напряж."],
  ["GPa", "модуль упругости"],
  ["bar", "давление"],
  ["psi", "давление"],
  ["ksi", "давление"],
  ["N*m", "момент"],
  ["kN*m", "момент"],
  ["kN/m", "распред. нагрузка"],
  ["N/mm", "жесткость"],
  ["kg", "масса"],
  ["g", "масса"],
  ["t", "масса"],
  ["s", "время"],
  ["ms", "время"],
  ["min", "время"],
  ["h", "время"],
  ["Hz", "частота"],
  ["kHz", "частота"],
  ["MHz", "частота"],
  ["rpm", "обороты"],
  ["deg", "угол"],
  ["rad", "угол"],
  ["W", "мощность"],
  ["kW", "мощность"],
  ["MW", "мощность"],
  ["J", "энергия"],
  ["kJ", "энергия"],
  ["MJ", "энергия"],
  ["K", "температура"],
  ["degC", "температура"],
  ["kg/m^3", "плотность"],
  ["m/s", "скорость"],
  ["m/s^2", "ускорение"],
];

const STATIC_INDEX: MathSuggestion[] = [
  ...BUILTIN_FUNCTIONS.map(([name, sig]) => ({
    label: name,
    insertText: `${name}(`,
    insertLatex: `\\mathrm{${name}}\\left(\\placeholder{}\\right)`,
    kind: "fn" as const,
    hint: sig,
  })),
  ...BUILTIN_UNITS.map(([u, desc]) => ({
    label: u,
    insertText: u,
    insertLatex: `\\,\\mathrm{${u.replace("^", "^{")}${u.includes("^") ? "}" : ""}}`,
    kind: "unit" as const,
    hint: desc,
  })),
  ...Object.entries(MATHCAD_GREEK_MAP).map(([key, gm]) => ({
    label: `${gm.unicode} (${gm.name})`,
    insertText: gm.unicode,
    insertLatex: gm.latex,
    kind: "greek" as const,
    hint: `${key} + Ctrl+G`,
  })),
];

const STATIC_LOWER = STATIC_INDEX.map((item) => ({
  item,
  lower: item.label.toLowerCase(),
  hintLower: item.hint.toLowerCase(),
}));

/** Extract trailing identifier token directly before caret (supports Cyrillic & Latin). */
export function extractTrailingToken(src: string): string {
  const m = src.match(/([A-Za-zА-Яа-яΑ-Ωα-ω_][A-Za-zА-Яа-яΑ-Ωα-ω0-9_^]*)$/);
  return m ? m[1] : "";
}

/** Rank suggestions in < 1 ms without allocations or regex compilation in the hot loop. */
export function searchMathSuggestions(
  prefix: string,
  worksheetVars: string[] = [],
  limit = 8
): MathSuggestion[] {
  const q = (prefix || "").trim().toLowerCase();
  const exact: MathSuggestion[] = [];
  const starts: MathSuggestion[] = [];
  const contains: MathSuggestion[] = [];
  const seen = new Set<string>();

  for (const v of worksheetVars) {
    if (!v || seen.has(v)) continue;
    const vl = v.toLowerCase();
    if (q && !vl.includes(q)) continue;
    seen.add(v);
    const sug: MathSuggestion = {
      label: v,
      insertText: v,
      insertLatex: v,
      kind: "var",
      hint: "переменная листа",
    };
    if (!q || vl === q) exact.push(sug);
    else if (vl.startsWith(q)) starts.push(sug);
    else contains.push(sug);
  }

  for (let i = 0; i < STATIC_LOWER.length; i += 1) {
    const entry = STATIC_LOWER[i];
    if (seen.has(entry.item.label)) continue;
    if (!q) {
      if (entry.item.kind === "fn" && starts.length < limit) {
        starts.push(entry.item);
        seen.add(entry.item.label);
      }
      continue;
    }
    if (entry.lower === q) {
      exact.push(entry.item);
      seen.add(entry.item.label);
    } else if (entry.lower.startsWith(q)) {
      starts.push(entry.item);
      seen.add(entry.item.label);
    } else if (entry.lower.includes(q) || entry.hintLower.includes(q)) {
      contains.push(entry.item);
      seen.add(entry.item.label);
    }
    if (exact.length + starts.length >= limit * 2) break;
  }

  return [...exact, ...starts, ...contains].slice(0, limit);
}

/** Convert single trailing Latin letter into its Mathcad Greek mapping (Ctrl+G). */
export function resolveGreekShortcut(ch: string): GreekMapping | null {
  return MATHCAD_GREEK_MAP[ch] ?? null;
}

export const MATRIX_2X2_LATEX = "\\begin{pmatrix}\\placeholder{} & \\placeholder{} \\\\ \\placeholder{} & \\placeholder{}\\end{pmatrix}";
