//! Dependency DAG for OpenMath worksheets and incremental recalculation.

use std::collections::{BTreeMap, BTreeSet, VecDeque};

use serde::{Deserialize, Serialize};

use crate::engine::canonical::canonicalize_identifier;
use crate::engine::parser::{Stmt, parse_expr, parse_statement};
use crate::model::{Region, WorksheetDoc};

/// Dependency metadata for a single worksheet region.
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct RegionDeps {
    pub id: String,
    pub defines: BTreeSet<String>,
    pub references: BTreeSet<String>,
    pub depends_on: BTreeSet<String>,
    pub dependents: BTreeSet<String>,
}

/// Directed Acyclic Graph of region dependencies in worksheet evaluation order.
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct DagGraph {
    pub eval_order: Vec<String>,
    pub nodes: BTreeMap<String, RegionDeps>,
    pub cycles: Vec<Vec<String>>,
}

impl DagGraph {
    /// Build a dependency DAG from a `WorksheetDoc` respecting Mathcad top-to-bottom order
    /// and canonical Unicode identifiers.
    pub fn build(doc: &WorksheetDoc) -> Self {
        let sorted_indices = doc.sorted_region_indices();
        let mut eval_order = Vec::with_capacity(sorted_indices.len());
        let mut nodes: BTreeMap<String, RegionDeps> = BTreeMap::new();
        // Track most recent defining region for each canonical variable/function symbol
        let mut last_def_by_sym: BTreeMap<String, String> = BTreeMap::new();

        // First pass: global_define symbols are visible everywhere
        for &idx in &sorted_indices {
            let r = &doc.regions[idx];
            if r.kind == "math" && r.operator == "global_define" {
                let (defs, _) = extract_region_symbols(r);
                for sym in defs {
                    last_def_by_sym.insert(sym, r.id.clone());
                }
            }
        }

        // Second pass: top-to-bottom dependencies
        for &idx in &sorted_indices {
            let r = &doc.regions[idx];
            eval_order.push(r.id.clone());
            let (defs, refs) = extract_region_symbols(r);
            let mut depends_on = BTreeSet::new();
            for sym in &refs {
                if let Some(def_rid) = last_def_by_sym.get(sym)
                    && def_rid != &r.id
                {
                    depends_on.insert(def_rid.clone());
                }
            }
            for sym in &defs {
                last_def_by_sym.insert(sym.clone(), r.id.clone());
            }
            nodes.insert(
                r.id.clone(),
                RegionDeps {
                    id: r.id.clone(),
                    defines: defs,
                    references: refs,
                    depends_on,
                    dependents: BTreeSet::new(),
                },
            );
        }

        // Populate reverse edges (`dependents`)
        let edges: Vec<(String, String)> = nodes
            .iter()
            .flat_map(|(rid, info)| {
                info.depends_on
                    .iter()
                    .map(move |dep| (dep.clone(), rid.clone()))
            })
            .collect();
        for (dep, child) in edges {
            if let Some(dep_node) = nodes.get_mut(&dep) {
                dep_node.dependents.insert(child);
            }
        }

        let cycles = detect_cycles(&nodes);
        Self {
            eval_order,
            nodes,
            cycles,
        }
    }

    /// Compute the exact closure of regions affected when `changed_ids` are modified,
    /// returned in worksheet evaluation order.
    pub fn affected_region_ids(&self, changed_ids: &[String]) -> Vec<String> {
        let mut dirty: BTreeSet<String> = BTreeSet::new();
        let mut queue: VecDeque<String> = VecDeque::new();
        for cid in changed_ids {
            if self.nodes.contains_key(cid) && dirty.insert(cid.clone()) {
                queue.push_back(cid.clone());
            }
        }
        while let Some(cur) = queue.pop_front() {
            if let Some(node) = self.nodes.get(&cur) {
                for dep in &node.dependents {
                    if dirty.insert(dep.clone()) {
                        queue.push_back(dep.clone());
                    }
                }
            }
        }
        self.eval_order
            .iter()
            .filter(|id| dirty.contains(*id))
            .cloned()
            .collect()
    }
}

fn extract_region_symbols(r: &Region) -> (BTreeSet<String>, BTreeSet<String>) {
    let mut defs = BTreeSet::new();
    let mut refs = BTreeSet::new();
    let empty = BTreeSet::new();

    match r.kind.as_str() {
        "math" => {
            if let Ok(stmt) = parse_statement(&r.expression) {
                match stmt {
                    Stmt::DefineVar { name, value } => {
                        defs.insert(canonicalize_identifier(&name));
                        value.collect_refs(&empty, &mut refs);
                    }
                    Stmt::DefineFn { name, params, body } => {
                        defs.insert(canonicalize_identifier(&name));
                        let bound: BTreeSet<String> =
                            params.into_iter().map(|p| canonicalize_identifier(&p)).collect();
                        body.collect_refs(&bound, &mut refs);
                    }
                    Stmt::DefineIndex {
                        name,
                        indices,
                        value,
                    } => {
                        let cname = canonicalize_identifier(&name);
                        defs.insert(cname.clone());
                        refs.insert(cname);
                        for idx in indices {
                            idx.collect_refs(&empty, &mut refs);
                        }
                        value.collect_refs(&empty, &mut refs);
                    }
                    Stmt::DefineMatrixDestruct { targets, value } => {
                        for row in targets {
                            for name in row {
                                defs.insert(canonicalize_identifier(&name));
                            }
                        }
                        value.collect_refs(&empty, &mut refs);
                    }
                    Stmt::Eval(expr) | Stmt::Symbolic { expr, .. } => {
                        expr.collect_refs(&empty, &mut refs);
                    }
                }
            }
            if let Some(alias) = &r.alias
                && !alias.trim().is_empty()
            {
                defs.insert(canonicalize_identifier(alias));
            }
        }
        "program" => {
            let tgt = r.program_target.trim();
            if !tgt.is_empty() {
                if let Some(lp) = tgt.find('(') {
                    defs.insert(canonicalize_identifier(&tgt[..lp]));
                } else {
                    defs.insert(canonicalize_identifier(tgt));
                }
            }
            for line in r.program_code.lines() {
                let t = line.trim();
                if t.is_empty() || t.starts_with('#') {
                    continue;
                }
                let expr_part = if let Some((_, rhs)) = t.split_once("<-").or_else(|| t.split_once('←'))
                {
                    rhs.trim()
                } else if let Some(rest) = t.strip_prefix("return ") {
                    rest.trim()
                } else if let Some(rest) = t.strip_prefix("if ") {
                    rest.trim()
                } else if let Some(rest) = t.strip_prefix("while ") {
                    rest.trim()
                } else {
                    t
                };
                if let Ok(e) = parse_expr(expr_part) {
                    e.collect_refs(&empty, &mut refs);
                }
            }
        }
        "solve" => {
            if !r.solve_target.trim().is_empty() {
                defs.insert(canonicalize_identifier(&r.solve_target));
            }
            for t in &r.targets {
                defs.insert(canonicalize_identifier(t));
            }
            for g in r.guesses.values() {
                if let Ok(e) = parse_expr(g) {
                    e.collect_refs(&empty, &mut refs);
                }
            }
            let bound: BTreeSet<String> = r
                .targets
                .iter()
                .chain(r.guesses.keys())
                .map(|s| canonicalize_identifier(s))
                .collect();
            for c in &r.constraints {
                if let Ok(e) = parse_expr(c) {
                    e.collect_refs(&bound, &mut refs);
                }
            }
            if !r.objective.trim().is_empty()
                && let Ok(e) = parse_expr(&r.objective)
            {
                e.collect_refs(&bound, &mut refs);
            }
        }
        "table" => {
            if !r.table_name.trim().is_empty() {
                defs.insert(canonicalize_identifier(&r.table_name));
            }
            for inp in &r.excel_inputs {
                if let Some(expr) = inp.get("expr")
                    && let Ok(e) = parse_expr(expr)
                {
                    e.collect_refs(&empty, &mut refs);
                }
            }
            for out in &r.excel_outputs {
                if let Some(name) = out.get("name")
                    && !name.trim().is_empty()
                {
                    defs.insert(canonicalize_identifier(name));
                }
            }
        }
        "control" if !r.control_var.trim().is_empty() => {
            defs.insert(canonicalize_identifier(&r.control_var));
        }
        _ => {}
    }

    (defs, refs)
}

fn detect_cycles(nodes: &BTreeMap<String, RegionDeps>) -> Vec<Vec<String>> {
    let mut state: BTreeMap<&str, u8> = BTreeMap::new(); // 0=unvisited, 1=visiting, 2=done
    let mut stack: Vec<String> = Vec::new();
    let mut cycles: Vec<Vec<String>> = Vec::new();

    fn dfs<'a>(
        u: &'a str,
        nodes: &'a BTreeMap<String, RegionDeps>,
        state: &mut BTreeMap<&'a str, u8>,
        stack: &mut Vec<String>,
        cycles: &mut Vec<Vec<String>>,
    ) {
        state.insert(u, 1);
        stack.push(u.to_owned());
        if let Some(info) = nodes.get(u) {
            for dep in &info.depends_on {
                let st = *state.get(dep.as_str()).unwrap_or(&0);
                if st == 0 {
                    dfs(dep.as_str(), nodes, state, stack, cycles);
                } else if st == 1
                    && let Some(pos) = stack.iter().position(|s| s == dep)
                {
                    cycles.push(stack[pos..].to_vec());
                }
            }
        }
        stack.pop();
        state.insert(u, 2);
    }

    for id in nodes.keys() {
        if *state.get(id.as_str()).unwrap_or(&0) == 0 {
            dfs(id.as_str(), nodes, &mut state, &mut stack, &mut cycles);
        }
    }
    cycles
}
