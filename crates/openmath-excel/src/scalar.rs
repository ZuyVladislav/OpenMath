//! Eager scalar arithmetic. Conditional calls, arrays and dynamic references
//! stay in the general evaluator so an untaken branch cannot create a cycle.
use crate::{Address, Limits, Location, Sheet, Value, sources::Sources, validate_formula_with_limits};
use ironcalc_base::expressions::{
    lexer::util::{MarkedToken, get_tokens},
    token::{OpProduct, OpSum, TokenType},
};
use petgraph::{algo::kosaraju_scc, graph::DiGraph};
use std::collections::HashMap;

#[derive(Clone, Copy)]
enum Op {
    Literal(f64),
    Ref(Location),
    Add,
    Sub,
    Mul,
    Div,
    Pow,
    Negative,
    Percent,
}

struct Pratt<'a, 'b> {
    tokens: &'a [MarkedToken],
    pos: usize,
    code: Vec<Op>,
    scope: usize,
    sources: &'a Sources<'b>,
}

impl Pratt<'_, '_> {
    fn parse(&mut self, min: u8, depth: usize) -> Option<()> {
        if depth > 64 {
            return None;
        }
        let first = &self.tokens.get(self.pos)?.token;
        self.pos += 1;
        match first {
            TokenType::Number(v) if v.is_finite() => self.code.push(Op::Literal(*v)),
            TokenType::Reference {
                sheet, row, column, ..
            } => {
                let index = self.sources.sheet(self.scope, sheet.as_deref())?;
                self.code
                    .push(Op::Ref((index, Address::new(*row as u32, *column as u32)?)));
            }
            TokenType::LeftParenthesis => {
                self.parse(0, depth + 1)?;
                if !matches!(
                    self.tokens.get(self.pos)?.token,
                    TokenType::RightParenthesis
                ) {
                    return None;
                }
                self.pos += 1;
            }
            TokenType::Addition(op) => {
                self.parse(50, depth + 1)?;
                if matches!(op, OpSum::Minus) {
                    self.code.push(Op::Negative);
                }
            }
            _ => return None,
        }
        while let Some(tok) = self.tokens.get(self.pos) {
            let (strength, op) = match tok.token {
                TokenType::Addition(OpSum::Add) => (10, Op::Add),
                TokenType::Addition(OpSum::Minus) => (10, Op::Sub),
                TokenType::Product(OpProduct::Times) => (20, Op::Mul),
                TokenType::Product(OpProduct::Divide) => (20, Op::Div),
                TokenType::Power => (30, Op::Pow),
                TokenType::Percent => (40, Op::Percent),
                _ => break,
            };
            if strength < min {
                break;
            }
            self.pos += 1;
            if !matches!(op, Op::Percent) {
                self.parse(strength + 1, depth + 1)?;
            }
            self.code.push(op);
        }
        Some(())
    }
}

fn compile(source: &str, scope: usize, sources: &Sources<'_>, limits: Limits) -> Option<Vec<Op>> {
    let source = source.strip_prefix('=').unwrap_or(source).trim();
    if source.len() > limits.max_formula_len {
        return None;
    }
    if let Ok(addr) = source.parse::<Address>() {
        return Some(vec![Op::Ref((scope, addr))]);
    }
    if source.len() > 4096 || source.contains(['"', ',', ';', ':', '[', '{', '&']) {
        return None;
    }
    validate_formula_with_limits(source, limits).ok()?;
    let resolved = sources.qualified(source, None, Some(scope), limits)?;
    if !crate::reference::valid_columns(&resolved) {
        return None;
    }
    let tokens = get_tokens(&resolved);
    if tokens.len() > 256 {
        return None;
    }
    let mut parser = Pratt {
        tokens: &tokens,
        pos: 0,
        code: Vec::new(),
        scope,
        sources,
    };
    parser.parse(0, 0)?;
    (parser.pos == tokens.len()).then_some(parser.code)
}

pub(crate) fn arithmetic(expr: &str, scope: usize, sources: &Sources<'_>) -> Option<Value> {
    run(
        &compile(expr, scope, sources, Limits::default())?,
        sources,
        &HashMap::new(),
    )
}

fn run(code: &[Op], sources: &Sources<'_>, done: &HashMap<Location, Value>) -> Option<Value> {
    evaluate_ops(code, sources, done, None)
}

fn evaluate_ops(
    code: &[Op],
    sources: &Sources<'_>,
    done: &HashMap<Location, Value>,
    trial: Option<&HashMap<Location, Value>>,
) -> Option<Value> {
    let mut stack = Vec::<f64>::with_capacity(8);
    for &op in code {
        let v = match op {
            Op::Literal(v) => v,
            Op::Ref(k) => {
                let value = trial
                    .and_then(|m| m.get(&k))
                    .or_else(|| done.get(&k))
                    .or_else(|| sources.constant(k.0, k.1))?;
                match value {
                    Value::Number(v) => *v,
                    Value::Error(_) => return Some(value.clone()),
                    _ => return None,
                }
            }
            Op::Negative => -stack.pop()?,
            Op::Percent => stack.pop()? / 100.,
            _ => {
                let right = stack.pop()?;
                let left = stack.pop()?;
                match op {
                    Op::Add => left + right,
                    Op::Sub => left - right,
                    Op::Mul => left * right,
                    Op::Div if right == 0. => return Some(Value::Error("#DIV/0!".into())),
                    Op::Div => left / right,
                    Op::Pow if left == 0. && right == 0. => {
                        return Some(Value::Error("#NUM!".into()));
                    }
                    Op::Pow if left == 0. && right < 0. => {
                        return Some(Value::Error("#DIV/0!".into()));
                    }
                    Op::Pow => left.powf(right),
                    _ => return None,
                }
            }
        };
        if !v.is_finite() {
            return Some(Value::Error("#NUM!".into()));
        }
        stack.push(v);
    }
    if stack.len() != 1 {
        return None;
    }
    stack.pop().map(Value::Number)
}

fn verify_iteration_cache(
    graph: &DiGraph<(Location, Vec<Op>), ()>,
    component: &[petgraph::graph::NodeIndex],
    sources: &Sources<'_>,
    done: &HashMap<Location, Value>,
    saved: &HashMap<Location, f64>,
    delta: f64,
) -> Option<f64> {
    let mut trial = HashMap::with_capacity(component.len());
    for &id in component {
        let key = graph[id].0;
        let Value::Number(actual) = done.get(&key)? else {
            return None;
        };
        let cached = *saved.get(&key)?;
        if (cached - actual).abs() > delta {
            return None;
        }
        trial.insert(key, Value::Number(cached));
    }
    let mut residual = 0.0_f64;
    for &id in component {
        let (key, code) = &graph[id];
        let Value::Number(next) = evaluate_ops(code, sources, done, Some(&trial))? else {
            return None;
        };
        residual = residual.max((next - saved.get(key)?).abs());
    }
    (residual <= delta).then_some(residual)
}

fn iterate(
    graph: &DiGraph<(Location, Vec<Op>), ()>,
    component: &mut [petgraph::graph::NodeIndex],
    sources: &Sources<'_>,
    done: &mut HashMap<Location, Value>,
    config: crate::Iteration,
    budget: &mut usize,
) -> bool {
    if component.len() > 4096 || config.count == 0 || !config.delta.is_finite() || config.delta < 0.
    {
        return false;
    }
    let cost: usize = component.iter().map(|&id| graph[id].1.len()).sum();
    component.sort_unstable_by_key(|&id| graph[id].0);
    for &id in component.iter() {
        done.insert(graph[id].0, Value::Number(0.));
    }
    for _ in 0..config.count.min(10_000) {
        let Some(left) = budget.checked_sub(cost) else {
            return false;
        };
        *budget = left;
        let mut largest = 0.0_f64;
        for &id in component.iter() {
            let (key, code) = &graph[id];
            let Some(Value::Number(next)) = run(code, sources, done) else {
                return false;
            };
            let Some(Value::Number(prev)) = done.insert(*key, Value::Number(next)) else {
                return false;
            };
            largest = largest.max((next - prev).abs());
        }
        if largest <= config.delta {
            return true;
        }
    }
    false
}

pub(crate) fn resolve(
    sheets: &[Sheet<'_>],
    sources: &Sources<'_>,
    iteration: Option<crate::Iteration>,
    limits: Limits,
    result: &mut crate::Evaluation,
) -> anyhow::Result<HashMap<Location, Value>> {
    let mut graph = DiGraph::<(Location, Vec<Op>), ()>::new();
    let mut ids = HashMap::new();
    let mut saved = HashMap::new();
    let mut size = 0usize;
    let mut keep_formulas = false;
    for (index, sheet) in sheets.iter().enumerate() {
        for cell in &sheet.cells {
            let Some(expr) = cell.formula else { continue };
            if cell.array.is_some() {
                continue;
            }
            if expr.contains('(') {
                let name = expr.to_ascii_uppercase();
                keep_formulas |= name.contains("ISFORMULA(") || name.contains("FORMULATEXT(");
            }
            if let Some(code) = compile(expr, index, sources, limits) {
                size += code.len();
                if size > 4_000_000 {
                    return Ok(HashMap::new());
                }
                let key = (index, cell.address);
                if iteration.is_some()
                    && let Value::Number(v) = cell.value
                    && v.is_finite()
                {
                    saved.insert(key, *v);
                }
                ids.insert(key, graph.add_node((key, code)));
            }
        }
    }
    for id in graph.node_indices() {
        for index in 0..graph[id].1.len() {
            if let Op::Ref(dep) = graph[id].1[index]
                && let Some(&next) = ids.get(&dep)
            {
                graph.add_edge(id, next, ());
            }
        }
    }
    let mut done = HashMap::new();
    let mut depths: HashMap<petgraph::graph::NodeIndex, usize> = HashMap::new();
    let mut budget = 8_000_000_usize;
    for mut component in kosaraju_scc(&graph) {
        let first = component[0];
        if component.len() > 1 || graph.contains_edge(first, first) {
            if let Some(config) = iteration
                && iterate(
                    &graph,
                    &mut component,
                    sources,
                    &mut done,
                    config,
                    &mut budget,
                )
            {
                result.iterated_cells += component.len();
                if let Some(residual) =
                    verify_iteration_cache(&graph, &component, sources, &done, &saved, config.delta)
                {
                    for &id in &component {
                        result
                            .verified_iteration_cache
                            .insert(graph[id].0, residual);
                    }
                }
                continue;
            }
            // Count ONLY cells genuinely participating in an SCC cycle (never external dependent cells).
            result.circular_cells += component.len();
            for id in component {
                done.insert(graph[id].0, Value::Error("#CIRC!".into()));
            }
        } else {
            let max_dep_depth = graph
                .neighbors(first)
                .map(|nb| depths.get(&nb).copied().unwrap_or(0))
                .max()
                .unwrap_or(0);
            let node_depth = max_dep_depth + 1;
            if node_depth > limits.max_eval_depth {
                anyhow::bail!(
                    "evaluation depth limit exceeded ({node_depth} > {})",
                    limits.max_eval_depth
                );
            }
            depths.insert(first, node_depth);
            if !keep_formulas && let Some(v) = run(&graph[first].1, sources, &done) {
                done.insert(graph[first].0, v);
            }
        }
    }
    Ok(done)
}
