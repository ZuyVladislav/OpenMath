import type { Region } from "./types";

const KEYWORDS = new Set([
  "sin", "cos", "tan", "asin", "acos", "atan", "atan2", "sinh", "cosh", "tanh",
  "sqrt", "abs", "exp", "ln", "log", "log10", "log2", "floor", "ceil", "round",
  "min", "max", "sum", "mean", "std", "var", "median", "length", "rows", "cols",
  "matrix", "transpose", "det", "inv", "lsolve", "stack", "augment", "submatrix",
  "mrange", "vectorize", "summation", "product", "integrate", "diff", "solve",
  "if", "else", "elif", "for", "while", "return", "break", "continue", "in",
  "and", "or", "not", "true", "false", "True", "False", "pi", "e", "inf",
  "linterp", "cspline", "pspline", "lspline", "interp", "polyroots", "root",
  "find", "minimize", "maximize", "minerr", "odesolve",
  "mm", "cm", "dm", "m", "km", "um", "nm", "s", "ms", "min", "h", "hour", "hr",
  "kg", "g", "mg", "t", "N", "kN", "MN", "Pa", "kPa", "MPa", "GPa", "bar", "atm",
  "J", "kJ", "MJ", "W", "kW", "MW", "Hz", "kHz", "MHz", "deg", "rad", "rpm",
  "V", "kV", "mV", "A", "mA", "ohm", "F", "uF", "H", "L", "mL", "K", "degC",
]);

const IDENT_RE = /[A-Za-zА-Яа-яЁёΑ-Ωα-ω_][A-Za-zА-Яа-яЁёΑ-Ωα-ω0-9_]*/g;
const STR_RE = /"[^"]*"|'[^']*'/g;
const UNIT_WRAP_RE = /__om_unit__\("[^"]*"\)/g;

function extractIdents(src: string, knownDefs?: Set<string>): string[] {
  if (!src) return [];
  const cleaned = src.replace(UNIT_WRAP_RE, " ").replace(STR_RE, " ");
  const out: string[] = [];
  let m: RegExpExecArray | null;
  IDENT_RE.lastIndex = 0;
  while ((m = IDENT_RE.exec(cleaned)) !== null) {
    const tok = m[0];
    if (!KEYWORDS.has(tok) || (knownDefs && knownDefs.has(tok))) out.push(tok);
  }
  return out;
}

export interface RegionIO {
  defines: string[];
  uses: string[];
}

export function getRegionIO(r: Region, knownDefs?: Set<string>): RegionIO {
  const defines = new Set<string>();
  const uses = new Set<string>();

  if (r.kind === "math" && r.expression) {
    const raw = r.expression.split("->", 1)[0];
    if (raw.includes(":=")) {
      const [lhs, rhs] = raw.split(":=", 2);
      const lhsTrim = lhs.trim();
      const fnMatch = lhsTrim.match(/^([A-Za-zА-Яа-яЁёΑ-Ωα-ω_][A-Za-zА-Яа-яЁёΑ-Ωα-ω0-9_]*)\s*\(([^)]*)\)$/);
      const params = new Set<string>();
      if (fnMatch) {
        defines.add(fnMatch[1]);
        fnMatch[2].split(",").forEach((p) => {
          const pn = p.trim();
          if (pn) params.add(pn);
        });
      } else {
        const nameMatch = lhsTrim.match(/^([A-Za-zА-Яа-яЁёΑ-Ωα-ω_][A-Za-zА-Яа-яЁёΑ-Ωα-ω0-9_]*)/);
        if (nameMatch) defines.add(nameMatch[1]);
      }
      for (const tok of extractIdents(rhs || "", knownDefs)) {
        if (!params.has(tok)) uses.add(tok);
      }
    } else {
      for (const tok of extractIdents(raw, knownDefs)) {
        uses.add(tok);
      }
    }
  } else if (r.kind === "table") {
    if (r.table_name) defines.add(r.table_name.trim());
    for (const h of r.headers || []) {
      const ht = h.trim();
      if (ht) defines.add(ht);
    }
  } else if (r.kind === "plot") {
    const pvars = new Set<string>([r.plot_var || "x", r.plot_var_y || "y"]);
    for (const ex of [...(r.plot_exprs || []), ...(r.plot_secondary_exprs || [])]) {
      for (const tok of extractIdents(ex, knownDefs)) {
        if (!pvars.has(tok)) uses.add(tok);
      }
    }
  } else if (r.kind === "solve") {
    if (r.solve_target && r.solve_target.trim()) defines.add(r.solve_target.trim());
    else if (r.alias && r.alias_role !== "input" && r.alias_role !== "output") defines.add(r.alias.trim());
    const sf = (r.solve_func_name || "").trim();
    if (sf === "matrix" || sf.startsWith("matrix(")) {
      for (const p of r.solve_func_params || []) {
        for (const tok of extractIdents(p, knownDefs)) {
          if (tok !== "matrix") defines.add(tok);
        }
      }
    } else if (sf) {
      defines.add(sf);
    }
    for (const t of r.targets || []) defines.add(t.trim());
    for (const c of r.constraints || []) {
      for (const tok of extractIdents(c, knownDefs)) {
        if (!defines.has(tok)) uses.add(tok);
      }
    }
    if (r.objective) {
      for (const tok of extractIdents(r.objective, knownDefs)) {
        if (!defines.has(tok)) uses.add(tok);
      }
    }
  } else if (r.kind === "program") {
    if (r.program_target) {
      const rawPt = r.program_target.trim();
      if (rawPt.startsWith("matrix(") && rawPt.endsWith(")")) {
        for (const tok of extractIdents(rawPt, knownDefs)) {
          if (tok !== "matrix") defines.add(tok);
        }
      } else {
        const pt = rawPt.split("(", 1)[0].split("[", 1)[0].replace(/^[()]+|[()]+$/g, "").trim();
        if (pt) defines.add(pt);
        if (rawPt.includes("[")) {
          for (const tok of extractIdents(rawPt.slice(rawPt.indexOf("[")), knownDefs)) {
            uses.add(tok);
          }
        }
      }
    }
    for (const tok of extractIdents(r.program_code || "", knownDefs)) {
      if (!defines.has(tok)) uses.add(tok);
    }
  }

  // Remove self-references from uses
  for (const d of defines) uses.delete(d);
  return { defines: [...defines], uses: [...uses] };
}

export interface DependencyChain {
  upstreamIds: Set<string>;
  downstreamIds: Set<string>;
}

/**
 * Compute full transitive upstream (precedents) and downstream (dependents)
 * region IDs for the selected region on a worksheet.
 */
export function getDependencyChain(regions: Region[], selectedId: string | null): DependencyChain {
  const upstreamIds = new Set<string>();
  const downstreamIds = new Set<string>();
  if (!selectedId) return { upstreamIds, downstreamIds };

  const ioMap = new Map<string, RegionIO>();
  const defToRegions = new Map<string, string[]>();
  const useToRegions = new Map<string, string[]>();

  // First pass: collect all explicitly defined symbols on the worksheet so user variables
  // sharing a short name with a unit (e.g. `L`, `A`, `V`, `m`, `h`, `g`, `t`) are still tracked.
  const allDefs = new Set<string>();
  for (const r of regions) {
    const io = getRegionIO(r);
    for (const d of io.defines) allDefs.add(d);
  }

  for (const r of regions) {
    const io = getRegionIO(r, allDefs);
    ioMap.set(r.id, io);
    for (const d of io.defines) {
      const arr = defToRegions.get(d);
      if (arr) arr.push(r.id);
      else defToRegions.set(d, [r.id]);
    }
    for (const u of io.uses) {
      const arr = useToRegions.get(u);
      if (arr) arr.push(r.id);
      else useToRegions.set(u, [r.id]);
    }
  }

  // BFS upstream
  const qUp: string[] = [selectedId];
  const seenUp = new Set<string>([selectedId]);
  while (qUp.length > 0) {
    const cur = qUp.shift()!;
    const io = ioMap.get(cur);
    if (!io) continue;
    for (const sym of io.uses) {
      for (const predId of defToRegions.get(sym) || []) {
        if (!seenUp.has(predId)) {
          seenUp.add(predId);
          upstreamIds.add(predId);
          qUp.push(predId);
        }
      }
    }
  }

  // BFS downstream
  const qDown: string[] = [selectedId];
  const seenDown = new Set<string>([selectedId]);
  while (qDown.length > 0) {
    const cur = qDown.shift()!;
    const io = ioMap.get(cur);
    if (!io) continue;
    for (const sym of io.defines) {
      for (const nextId of useToRegions.get(sym) || []) {
        if (!seenDown.has(nextId)) {
          seenDown.add(nextId);
          downstreamIds.add(nextId);
          qDown.push(nextId);
        }
      }
    }
  }

  return { upstreamIds, downstreamIds };
}
