//! Mathcad native program block interpreter (`<-`, `if/else/otherwise`, `for`, `while`,
//! `return`, `break`, `continue`, `try..on error`) with pre-parsed AST, O(1) differential
//! scope restoration, and strict step limits.

use std::collections::BTreeSet;

use crate::engine::canonical::canonicalize_identifier;
use crate::engine::evaluator::{EvalContext, eval_define_index};
use crate::engine::parser::{Expr, parse_expr};
use crate::engine::value::Value;

const MAX_PROGRAM_STEPS: usize = 100_000;

type ParsedExpr = Result<Expr, String>;

#[derive(Clone, Debug)]
enum AssignTarget {
    Var(String),
    Index { name: String, indices: Vec<Expr> },
}

#[derive(Clone, Debug)]
enum ProgStmt {
    LocalAssign {
        target: AssignTarget,
        expr: Result<Expr, String>,
    },
    Expr(Result<Expr, String>),
    Return(Result<Expr, String>),
    Break,
    Continue,
    If {
        cond: Result<Expr, String>,
        then_body: Vec<ProgStmt>,
        else_body: Vec<ProgStmt>,
    },
    For {
        var: String,
        iter_expr: Result<Expr, String>,
        body: Vec<ProgStmt>,
    },
    While {
        cond: Result<Expr, String>,
        body: Vec<ProgStmt>,
    },
    TryOnError {
        try_body: Vec<ProgStmt>,
        error_body: Vec<ProgStmt>,
    },
}

enum ControlFlow {
    None(Value),
    Return(Value),
    Break,
    Continue,
}

fn line_indent(line: &str) -> usize {
    let mut n = 0;
    for ch in line.chars() {
        match ch {
            ' ' => n += 1,
            '\t' => n += 4,
            _ => break,
        }
    }
    n
}

fn parse_assign_target(raw_lhs: &str) -> AssignTarget {
    let trimmed = raw_lhs.trim();
    if let Ok(Expr::Index { target, indices }) = parse_expr(trimmed)
        && let Expr::Ident(arr_name) = *target
    {
        return AssignTarget::Index {
            name: canonicalize_identifier(&arr_name),
            indices,
        };
    }
    AssignTarget::Var(canonicalize_identifier(trimmed))
}

fn collect_modified_vars(stmts: &[ProgStmt], out: &mut BTreeSet<String>) {
    for st in stmts {
        match st {
            ProgStmt::LocalAssign { target, .. } => match target {
                AssignTarget::Var(n) | AssignTarget::Index { name: n, .. } => {
                    out.insert(n.clone());
                }
            },
            ProgStmt::If {
                then_body,
                else_body,
                ..
            } => {
                collect_modified_vars(then_body, out);
                collect_modified_vars(else_body, out);
            }
            ProgStmt::For { var, body, .. } => {
                out.insert(var.clone());
                collect_modified_vars(body, out);
            }
            ProgStmt::While { body, .. } => collect_modified_vars(body, out),
            ProgStmt::TryOnError {
                try_body,
                error_body,
            } => {
                collect_modified_vars(try_body, out);
                collect_modified_vars(error_body, out);
            }
            ProgStmt::Expr(_) | ProgStmt::Return(_) | ProgStmt::Break | ProgStmt::Continue => {}
        }
    }
}

fn parse_program_block(lines: &[(usize, &str)], pos: &mut usize, min_indent: usize) -> Vec<ProgStmt> {
    let mut stmts = Vec::new();
    while *pos < lines.len() {
        let (ind, text) = lines[*pos];
        if ind < min_indent {
            break;
        }
        let low = text.to_ascii_lowercase();
        if low == "else" || low == "otherwise" || low == "on error" {
            break;
        }

        if let Some(rest) = strip_kw(text, "if ") {
            *pos += 1;
            let then_body = parse_child_block(lines, pos, ind);
            let mut else_branches: Vec<(Option<ParsedExpr>, Vec<ProgStmt>)> = Vec::new();
            while *pos < lines.len() {
                let (e_ind, e_txt) = lines[*pos];
                if e_ind != ind {
                    break;
                }
                let e_low = e_txt.to_ascii_lowercase();
                if e_low == "else" || e_low == "otherwise" {
                    *pos += 1;
                    let eb = parse_child_block(lines, pos, ind);
                    else_branches.push((None, eb));
                    break;
                } else if let Some(elif_cond) =
                    strip_kw(e_txt, "else if ").or_else(|| strip_kw(e_txt, "elif "))
                {
                    *pos += 1;
                    let eb = parse_child_block(lines, pos, ind);
                    else_branches.push((Some(parse_expr(elif_cond)), eb));
                } else {
                    break;
                }
            }
            let mut else_body = Vec::new();
            for (cond_opt, body) in else_branches.into_iter().rev() {
                match cond_opt {
                    None => else_body = body,
                    Some(c) => {
                        else_body = vec![ProgStmt::If {
                            cond: c,
                            then_body: body,
                            else_body,
                        }];
                    }
                }
            }
            stmts.push(ProgStmt::If {
                cond: parse_expr(rest),
                then_body,
                else_body,
            });
            continue;
        }

        if let Some(rest) = strip_kw(text, "for ") {
            *pos += 1;
            let body = parse_child_block(lines, pos, ind);
            if let Some((v, it)) = rest.split_once(" in ").or_else(|| rest.split_once('∈')) {
                stmts.push(ProgStmt::For {
                    var: canonicalize_identifier(v.trim()),
                    iter_expr: parse_expr(it.trim()),
                    body,
                });
            }
            continue;
        }

        if let Some(rest) = strip_kw(text, "while ") {
            *pos += 1;
            let body = parse_child_block(lines, pos, ind);
            stmts.push(ProgStmt::While {
                cond: parse_expr(rest),
                body,
            });
            continue;
        }

        if low == "try" {
            *pos += 1;
            let try_body = parse_child_block(lines, pos, ind);
            let mut error_body = Vec::new();
            if *pos < lines.len() {
                let (e_ind, e_txt) = lines[*pos];
                if e_ind == ind && e_txt.eq_ignore_ascii_case("on error") {
                    *pos += 1;
                    error_body = parse_child_block(lines, pos, ind);
                }
            }
            stmts.push(ProgStmt::TryOnError {
                try_body,
                error_body,
            });
            continue;
        }

        *pos += 1;
        if low == "break" {
            stmts.push(ProgStmt::Break);
        } else if low == "continue" {
            stmts.push(ProgStmt::Continue);
        } else if let Some(rest) = strip_kw(text, "return ") {
            stmts.push(ProgStmt::Return(parse_expr(rest)));
        } else if let Some((lhs, rhs)) = text.split_once("<-").or_else(|| text.split_once('←')) {
            stmts.push(ProgStmt::LocalAssign {
                target: parse_assign_target(lhs),
                expr: parse_expr(rhs.trim()),
            });
        } else {
            stmts.push(ProgStmt::Expr(parse_expr(text)));
        }
    }
    stmts
}

fn parse_child_block(lines: &[(usize, &str)], pos: &mut usize, parent_indent: usize) -> Vec<ProgStmt> {
    if *pos < lines.len() && lines[*pos].0 > parent_indent {
        let child_ind = lines[*pos].0;
        parse_program_block(lines, pos, child_ind)
    } else {
        Vec::new()
    }
}

fn strip_kw<'a>(text: &'a str, kw: &str) -> Option<&'a str> {
    if text.len() >= kw.len()
        && text.is_char_boundary(kw.len())
        && text[..kw.len()].eq_ignore_ascii_case(kw)
    {
        Some(text[kw.len()..].trim().trim_end_matches(':'))
    } else {
        None
    }
}

fn exec_block(
    stmts: &[ProgStmt],
    ctx: &mut EvalContext<'_>,
    steps: &mut usize,
) -> Result<ControlFlow, String> {
    let mut last = Value::Real(0.0);
    for st in stmts {
        *steps += 1;
        ctx.tick_op()?;
        if *steps > MAX_PROGRAM_STEPS {
            return Err(format!(
                "Program execution exceeded safety limit of {MAX_PROGRAM_STEPS} steps"
            ));
        }
        match st {
            ProgStmt::LocalAssign { target, expr } => {
                let e = expr.as_ref().map_err(Clone::clone)?;
                match target {
                    AssignTarget::Index { name, indices } => {
                        let v = eval_define_index(name, indices, e, ctx)?;
                        last = v;
                    }
                    AssignTarget::Var(name) => {
                        let v = ctx.eval_expr(e)?;
                        ctx.vars.insert(name.clone(), v.clone());
                        last = v;
                    }
                }
            }
            ProgStmt::Expr(expr) => {
                let e = expr.as_ref().map_err(Clone::clone)?;
                last = ctx.eval_expr(e)?;
            }
            ProgStmt::Return(expr) => {
                let e = expr.as_ref().map_err(Clone::clone)?;
                let v = ctx.eval_expr(e)?;
                return Ok(ControlFlow::Return(v));
            }
            ProgStmt::Break => return Ok(ControlFlow::Break),
            ProgStmt::Continue => return Ok(ControlFlow::Continue),
            ProgStmt::If {
                cond,
                then_body,
                else_body,
            } => {
                let ce = cond.as_ref().map_err(Clone::clone)?;
                let cv = ctx.eval_expr(ce)?;
                let branch = if cv.is_truthy() { then_body } else { else_body };
                match exec_block(branch, ctx, steps)? {
                    ControlFlow::None(v) => last = v,
                    other => return Ok(other),
                }
            }
            ProgStmt::For {
                var,
                iter_expr,
                body,
            } => {
                let ie = iter_expr.as_ref().map_err(Clone::clone)?;
                let iv = ctx.eval_expr(ie)?;
                let items: Vec<Value> = match iv {
                    Value::Matrix { data, dim, .. } => data
                        .into_iter()
                        .map(|z| Value::from_complex_dim(z, dim))
                        .collect(),
                    Value::Nested { data, .. } => data,
                    single => vec![single],
                };
                for item in items {
                    ctx.vars.insert(var.clone(), item);
                    match exec_block(body, ctx, steps)? {
                        ControlFlow::None(v) => last = v,
                        ControlFlow::Return(v) => return Ok(ControlFlow::Return(v)),
                        ControlFlow::Break => break,
                        ControlFlow::Continue => continue,
                    }
                }
            }
            ProgStmt::While { cond, body } => {
                let ce = cond.as_ref().map_err(Clone::clone)?;
                loop {
                    *steps += 1;
                    ctx.tick_op()?;
                    if *steps > MAX_PROGRAM_STEPS {
                        return Err(format!(
                            "While loop exceeded safety limit of {MAX_PROGRAM_STEPS} steps"
                        ));
                    }
                    if !ctx.eval_expr(ce)?.is_truthy() {
                        break;
                    }
                    match exec_block(body, ctx, steps)? {
                        ControlFlow::None(v) => last = v,
                        ControlFlow::Return(v) => return Ok(ControlFlow::Return(v)),
                        ControlFlow::Break => break,
                        ControlFlow::Continue => continue,
                    }
                }
            }
            ProgStmt::TryOnError {
                try_body,
                error_body,
            } => match exec_block(try_body, ctx, steps) {
                Ok(ControlFlow::None(v)) => last = v,
                Ok(other) => return Ok(other),
                Err(_) => match exec_block(error_body, ctx, steps)? {
                    ControlFlow::None(v) => last = v,
                    other => return Ok(other),
                },
            },
        }
    }
    Ok(ControlFlow::None(last))
}

/// Execute a Mathcad program block inside an isolated local scope layered on top of `ctx`.
pub fn execute_program(code: &str, ctx: &mut EvalContext<'_>) -> Result<Value, String> {
    let lines: Vec<(usize, &str)> = code
        .lines()
        .filter_map(|raw| {
            let trimmed = raw.trim();
            if trimmed.is_empty() || trimmed.starts_with('#') || trimmed.starts_with("//") {
                None
            } else {
                Some((line_indent(raw), trimmed))
            }
        })
        .collect();
    if lines.is_empty() {
        return Ok(Value::Real(0.0));
    }
    let mut pos = 0;
    let base_ind = lines[0].0;
    let ast = parse_program_block(&lines, &mut pos, base_ind);

    // Save/restore ONLY variables modified inside the program (eliminates O(N_sheet) BTreeMap cloning!)
    let mut modified = BTreeSet::new();
    collect_modified_vars(&ast, &mut modified);
    let saved: Vec<(String, Option<Value>)> = modified
        .into_iter()
        .map(|k| {
            let prev = ctx.vars.get(&k).cloned();
            (k, prev)
        })
        .collect();

    let mut steps = 0_usize;
    let result = exec_block(&ast, ctx, &mut steps);

    for (k, prev) in saved {
        if let Some(old) = prev {
            ctx.vars.insert(k, old);
        } else {
            ctx.vars.remove(&k);
        }
    }

    match result? {
        ControlFlow::None(v) | ControlFlow::Return(v) => Ok(v),
        ControlFlow::Break | ControlFlow::Continue => Ok(Value::Real(0.0)),
    }
}
