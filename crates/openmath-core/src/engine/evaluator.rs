//! Core expression evaluator, `IncrementalSession`, built-in engineering math library,
//! native `openmath-excel` & `openmath-fem` bridges, and IAPWS-IF97 dispatch.

use std::collections::{BTreeMap, BTreeSet};

use serde::{Deserialize, Serialize};
use serde_json::{Value as JsonValue, json};

use crate::backends::{BackendRegistry, Dimension};
use crate::engine::canonical::canonicalize_identifier;
use crate::engine::dag::DagGraph;
use crate::engine::highprec::{BigFloat, eval_expr_highprec};
use crate::engine::if97::{psat_mpa, tsat_k, water_px, water_td, water_tp, water_tq};
use crate::engine::parser::{BinOp, Expr, Stmt, UnaryOp, parse_expr, parse_statement};
use crate::engine::plots::evaluate_plot_region;
use crate::engine::program::execute_program;
use crate::engine::solve_block::execute_solve_block;
use crate::engine::value::{Complex64, Value};
use crate::model::{EvalResult, Region, WorksheetDoc};

const MAX_CALL_DEPTH: usize = 64;
const MAX_RANGE_LEN: usize = 50_000;
const DEFAULT_MAX_EVAL_OPS: usize = 500_000;

/// User-defined function (`f(x, y) := ...`, program function, or Odesolve interpolator).
#[derive(Clone, Debug)]
pub enum UserFn {
    Expr {
        params: Vec<String>,
        body: Expr,
    },
    Program {
        params: Vec<String>,
        code: String,
    },
    TableInterp {
        ts: Vec<f64>,
        ys: Vec<f64>,
    },
}

/// Evaluation environment holding variables, user functions, `ORIGIN`, and pluggable backends.
pub struct EvalContext<'a> {
    pub vars: BTreeMap<String, Value>,
    pub range_vars: BTreeMap<String, Vec<Value>>,
    pub funcs: BTreeMap<String, UserFn>,
    pub origin: i32,
    pub precision: usize,
    pub backends: &'a BackendRegistry,
    pub depth: usize,
    pub eval_ops: usize,
    pub max_eval_ops: usize,
    pub vectorizing: bool,
}

impl<'a> EvalContext<'a> {
    pub fn new(origin: i32, precision: usize, backends: &'a BackendRegistry) -> Self {
        let mut vars = BTreeMap::new();
        vars.insert("pi".to_owned(), Value::Real(std::f64::consts::PI));
        vars.insert("π".to_owned(), Value::Real(std::f64::consts::PI));
        vars.insert("e".to_owned(), Value::Real(std::f64::consts::E));
        vars.insert("e_const".to_owned(), Value::Real(std::f64::consts::E));
        vars.insert("inf".to_owned(), Value::Real(f64::INFINITY));
        vars.insert(
            "euler_gamma".to_owned(),
            Value::Real(std::f64::consts::EULER_GAMMA),
        );
        vars.insert("ORIGIN".to_owned(), Value::Real(origin as f64));
        // Physical constants in SI
        vars.insert(
            "g_0".to_owned(),
            Value::from_real_dim(9.80665, Dimension([12, 0, -24, 0, 0, 0, 0])),
        );
        vars.insert(
            "g_n".to_owned(),
            Value::from_real_dim(9.80665, Dimension([12, 0, -24, 0, 0, 0, 0])),
        );
        vars.insert(
            "c_0".to_owned(),
            Value::from_real_dim(299_792_458.0, Dimension([12, 0, -12, 0, 0, 0, 0])),
        );
        vars.insert(
            "R_gas".to_owned(),
            Value::from_real_dim(8.314462618, Dimension([24, 12, -24, 0, -12, -12, 0])),
        );
        vars.insert(
            "k_B".to_owned(),
            Value::from_real_dim(1.380649e-23, Dimension([24, 12, -24, 0, -12, 0, 0])),
        );
        vars.insert(
            "h_planck".to_owned(),
            Value::from_real_dim(6.62607015e-34, Dimension([24, 12, -12, 0, 0, 0, 0])),
        );
        vars.insert(
            "N_A".to_owned(),
            Value::from_real_dim(6.02214076e23, Dimension([0, 0, 0, 0, 0, -12, 0])),
        );
        vars.insert(
            "sigma_sb".to_owned(),
            Value::from_real_dim(5.670374419e-8, Dimension([0, 12, -36, 0, -48, 0, 0])),
        );
        Self {
            vars,
            range_vars: BTreeMap::new(),
            funcs: BTreeMap::new(),
            origin,
            precision,
            backends,
            depth: 0,
            eval_ops: 0,
            max_eval_ops: DEFAULT_MAX_EVAL_OPS,
            vectorizing: false,
        }
    }

    #[inline]
    pub fn tick_op(&mut self) -> Result<(), String> {
        self.eval_ops += 1;
        if self.eval_ops > self.max_eval_ops {
            return Err(format!(
                "Evaluation exceeded safety budget of {} operations",
                self.max_eval_ops
            ));
        }
        Ok(())
    }

    pub fn eval_expr(&mut self, expr: &Expr) -> Result<Value, String> {
        self.tick_op()?;
        if self.depth > MAX_CALL_DEPTH {
            return Err("Maximum expression/function recursion depth exceeded".to_owned());
        }
        match expr {
            Expr::Number(n) => Ok(Value::Real(*n)),
            Expr::Imag(im) => Ok(Value::from_complex(Complex64::new(0.0, *im))),
            Expr::Str(s) => Ok(Value::Str(s.clone())),
            Expr::Bool(b) => Ok(Value::Bool(*b)),
            Expr::Ident(name) => self.resolve_ident(name),
            Expr::Unary { op, expr } => self.eval_unary(op, expr),
            Expr::Binary { op, lhs, rhs } => self.eval_binary(op, lhs, rhs),
            Expr::Call { name, args } => self.eval_call(name, args),
            Expr::Index { target, indices } => self.eval_index(target, indices),
            Expr::List(items) => self.eval_list(items),
            Expr::Range { start, second, end } => self.eval_range(start, second.as_deref(), end),
        }
    }

    fn resolve_ident(&self, raw: &str) -> Result<Value, String> {
        let name = canonicalize_identifier(raw);
        if name == "ORIGIN" {
            return Ok(Value::Real(self.origin as f64));
        }
        // User variable shadows unit symbol (Mathcad precedence)
        if let Some(v) = self.vars.get(&name) {
            return Ok(v.clone());
        }
        // Imaginary unit `i` or `j` when not shadowed by a user variable
        if name == "i" || name == "j" {
            return Ok(Value::Complex(0.0, 1.0));
        }
        // Physical unit symbol
        if self.backends.units.is_known_unit_symbol(&name)
            && let Ok(spec) = self.backends.units.parse_unit(&name)
        {
            return Ok(Value::from_real_dim(spec.scale, spec.dim));
        }
        Err(format!("Undefined variable or unit '{name}'"))
    }

    fn eval_unary(&mut self, op: &UnaryOp, inner: &Expr) -> Result<Value, String> {
        let val = self.eval_expr(inner)?;
        match op {
            UnaryOp::Pos => Ok(val),
            UnaryOp::Not => Ok(Value::Bool(!val.is_truthy())),
            UnaryOp::Neg => match val {
                Value::Real(x) => Ok(Value::Real(-x)),
                Value::Complex(re, im) => Ok(Value::from_complex(Complex64::new(-re, -im))),
                Value::Quantity { re, im, dim } => Ok(Value::Quantity {
                    re: -re,
                    im: -im,
                    dim,
                }),
                Value::Matrix {
                    rows,
                    cols,
                    data,
                    dim,
                } => Ok(Value::Matrix {
                    rows,
                    cols,
                    data: data.into_iter().map(Complex64::c_neg).collect(),
                    dim,
                }),
                other => Err(format!("Cannot negate value {other:?}")),
            },
            UnaryOp::Factorial => {
                let n = val
                    .as_real()
                    .ok_or_else(|| "Factorial requires a real dimensionless scalar".to_owned())?;
                if n < 0.0 || n.fract() != 0.0 || n > 170.0 {
                    return Err(format!("Factorial argument out of range: {n}"));
                }
                let mut acc = 1.0_f64;
                for k in 2..=(n as u64) {
                    acc *= k as f64;
                }
                Ok(Value::Real(acc))
            }
        }
    }

    fn eval_binary(&mut self, op: &BinOp, lhs_e: &Expr, rhs_e: &Expr) -> Result<Value, String> {
        // Short-circuit logical ops
        if matches!(op, BinOp::And) {
            let l = self.eval_expr(lhs_e)?;
            if !l.is_truthy() {
                return Ok(Value::Bool(false));
            }
            let r = self.eval_expr(rhs_e)?;
            return Ok(Value::Bool(r.is_truthy()));
        }
        if matches!(op, BinOp::Or) {
            let l = self.eval_expr(lhs_e)?;
            if l.is_truthy() {
                return Ok(Value::Bool(true));
            }
            let r = self.eval_expr(rhs_e)?;
            return Ok(Value::Bool(r.is_truthy()));
        }

        // Affine temperature shorthand: `25 * degC` or `25 degC` -> `(25 + 273.15) K`
        if matches!(op, BinOp::Mul)
            && let Expr::Ident(u_name) = rhs_e
            && matches!(u_name.as_str(), "degC" | "degF")
            && !self.vars.contains_key(u_name)
        {
            let lv = self.eval_expr(lhs_e)?;
            if let Some(num) = lv.as_real() {
                let spec = self.backends.units.parse_unit(u_name)?;
                return Ok(Value::from_real_dim(spec.to_si(num), spec.dim));
            }
        }

        let lv = self.eval_expr(lhs_e)?;
        let rv = self.eval_expr(rhs_e)?;

        // String concatenation & comparison
        if let (Value::Str(a), Value::Str(b)) = (&lv, &rv) {
            return match op {
                BinOp::Add => Ok(Value::Str(format!("{a}{b}"))),
                BinOp::Eq => Ok(Value::Bool(a == b)),
                BinOp::Ne => Ok(Value::Bool(a != b)),
                BinOp::Lt => Ok(Value::Bool(a < b)),
                BinOp::Le => Ok(Value::Bool(a <= b)),
                BinOp::Gt => Ok(Value::Bool(a > b)),
                BinOp::Ge => Ok(Value::Bool(a >= b)),
                _ => Err("Unsupported string binary operation".to_owned()),
            };
        }

        // Matrix operations
        if matches!(lv, Value::Matrix { .. }) || matches!(rv, Value::Matrix { .. }) {
            return self.eval_matrix_binary(op, lv, rv);
        }

        let (lc, ld) = lv
            .as_complex_dim()
            .ok_or_else(|| format!("Invalid left operand for {op:?}"))?;
        let (rc, rd) = rv
            .as_complex_dim()
            .ok_or_else(|| format!("Invalid right operand for {op:?}"))?;

        match op {
            BinOp::Add => {
                let dim = unify_add_dim(lc, ld, rc, rd)?;
                Ok(Value::from_complex_dim(lc.c_add(rc), dim))
            }
            BinOp::Sub => {
                let dim = unify_add_dim(lc, ld, rc, rd)?;
                Ok(Value::from_complex_dim(lc.c_sub(rc), dim))
            }
            BinOp::Mul => {
                let dim = ld.mul_dim(rd);
                Ok(Value::from_complex_dim(lc.c_mul(rc), dim))
            }
            BinOp::Div => {
                let dim = ld.div_dim(rd);
                Ok(Value::from_complex_dim(lc.c_div(rc)?, dim))
            }
            BinOp::Mod => {
                if !lc.is_pure_real() || !rc.is_pure_real() {
                    return Err("Modulo requires real operands".to_owned());
                }
                if rc.re == 0.0 {
                    return Err("Modulo by zero".to_owned());
                }
                let dim = unify_add_dim(lc, ld, rc, rd)?;
                Ok(Value::from_real_dim(lc.re % rc.re, dim))
            }
            BinOp::Pow => {
                if !rd.is_dimensionless() {
                    return Err("Exponent must be dimensionless".to_owned());
                }
                let new_dim = if ld.is_dimensionless() {
                    Dimension::DIMENSIONLESS
                } else {
                    if !rc.is_pure_real() {
                        return Err("Dimensional base cannot take complex exponent".to_owned());
                    }
                    ld.pow_f64(rc.re)
                        .ok_or_else(|| format!("Unsupported fractional dimensional exponent {}", rc.re))?
                };
                Ok(Value::from_complex_dim(lc.pow(rc)?, new_dim))
            }
            BinOp::Eq | BinOp::Ne | BinOp::Lt | BinOp::Le | BinOp::Gt | BinOp::Ge => {
                let _ = unify_add_dim(lc, ld, rc, rd)?;
                match op {
                    BinOp::Eq => Ok(Value::Bool((lc.re - rc.re).abs() <= 1e-12 * 1.0_f64.max(lc.re.abs()).max(rc.re.abs()) && (lc.im - rc.im).abs() <= 1e-12)),
                    BinOp::Ne => Ok(Value::Bool((lc.re - rc.re).abs() > 1e-12 || (lc.im - rc.im).abs() > 1e-12)),
                    _ => {
                        if !lc.is_pure_real() || !rc.is_pure_real() {
                            return Err("Order comparison is undefined for complex numbers".to_owned());
                        }
                        let res = match op {
                            BinOp::Lt => lc.re < rc.re,
                            BinOp::Le => lc.re <= rc.re,
                            BinOp::Gt => lc.re > rc.re,
                            BinOp::Ge => lc.re >= rc.re,
                            _ => unreachable!(),
                        };
                        Ok(Value::Bool(res))
                    }
                }
            }
            BinOp::And | BinOp::Or => unreachable!(),
        }
    }

    fn eval_matrix_binary(&self, op: &BinOp, lv: Value, rv: Value) -> Result<Value, String> {
        match (lv, rv) {
            (
                Value::Matrix {
                    rows: r1,
                    cols: c1,
                    data: d1,
                    dim: dim1,
                },
                Value::Matrix {
                    rows: r2,
                    cols: c2,
                    data: d2,
                    dim: dim2,
                },
            ) => {
                if self.vectorizing {
                    if r1 != r2 || c1 != c2 {
                        return Err(format!("Vectorized shape mismatch: {r1}x{c1} vs {r2}x{c2}"));
                    }
                    let mut out = Vec::with_capacity(d1.len());
                    let out_dim = match op {
                        BinOp::Add | BinOp::Sub | BinOp::Mod => {
                            if dim1 != dim2 {
                                return Err("Incompatible dimensions in vectorized add/sub".to_owned());
                            }
                            dim1
                        }
                        BinOp::Mul => dim1.mul_dim(dim2),
                        BinOp::Div => dim1.div_dim(dim2),
                        _ => Dimension::DIMENSIONLESS,
                    };
                    for (a, b) in d1.into_iter().zip(d2) {
                        let cell = match op {
                            BinOp::Add => a.c_add(b),
                            BinOp::Sub => a.c_sub(b),
                            BinOp::Mul => a.c_mul(b),
                            BinOp::Div => a.c_div(b)?,
                            BinOp::Pow => a.pow(b)?,
                            BinOp::Mod => Complex64::real(a.re % b.re),
                            BinOp::Eq => Complex64::real(if (a.re - b.re).abs() <= 1e-12 && (a.im - b.im).abs() <= 1e-12 { 1.0 } else { 0.0 }),
                            BinOp::Ne => Complex64::real(if (a.re - b.re).abs() > 1e-12 || (a.im - b.im).abs() > 1e-12 { 1.0 } else { 0.0 }),
                            BinOp::Lt => Complex64::real(if a.re < b.re { 1.0 } else { 0.0 }),
                            BinOp::Le => Complex64::real(if a.re <= b.re { 1.0 } else { 0.0 }),
                            BinOp::Gt => Complex64::real(if a.re > b.re { 1.0 } else { 0.0 }),
                            BinOp::Ge => Complex64::real(if a.re >= b.re { 1.0 } else { 0.0 }),
                            _ => return Err(format!("Unsupported vectorized operator {op:?}")),
                        };
                        out.push(cell);
                    }
                    return Ok(Value::Matrix {
                        rows: r1,
                        cols: c1,
                        data: out,
                        dim: out_dim,
                    });
                }
                match op {
                    BinOp::Add | BinOp::Sub => {
                        if r1 != r2 || c1 != c2 {
                            return Err(format!("Matrix shape mismatch: {r1}x{c1} vs {r2}x{c2}"));
                        }
                        if dim1 != dim2 {
                            return Err("Incompatible dimensions in matrix addition".to_owned());
                        }
                        let data = d1
                            .into_iter()
                            .zip(d2)
                            .map(|(a, b)| if matches!(op, BinOp::Add) { a.c_add(b) } else { a.c_sub(b) })
                            .collect();
                        Ok(Value::Matrix {
                            rows: r1,
                            cols: c1,
                            data,
                            dim: dim1,
                        })
                    }
                    BinOp::Mul => {
                        if c1 == r2 {
                            // Standard matrix multiplication
                            let mut out = vec![Complex64::ZERO; r1 * c2];
                            for i in 0..r1 {
                                for j in 0..c2 {
                                    let mut acc = Complex64::ZERO;
                                    for k in 0..c1 {
                                        acc = acc.c_add(d1[i * c1 + k].c_mul(d2[k * c2 + j]));
                                    }
                                    out[i * c2 + j] = acc;
                                }
                            }
                            if r1 == 1 && c2 == 1 {
                                return Ok(Value::from_complex_dim(out[0], dim1.mul_dim(dim2)));
                            }
                            Ok(Value::Matrix {
                                rows: r1,
                                cols: c2,
                                data: out,
                                dim: dim1.mul_dim(dim2),
                            })
                        } else if c1 == 1 && c2 == 1 && r1 == r2 {
                            // Vector dot product (Mathcad convention for two column vectors)
                            let mut acc = Complex64::ZERO;
                            for i in 0..r1 {
                                acc = acc.c_add(d1[i].c_mul(d2[i]));
                            }
                            Ok(Value::from_complex_dim(acc, dim1.mul_dim(dim2)))
                        } else {
                            Err(format!("Matrix multiply shape mismatch: {r1}x{c1} * {r2}x{c2}"))
                        }
                    }
                    _ => Err(format!("Unsupported matrix-matrix operator {op:?}")),
                }
            }
            (
                Value::Matrix {
                    rows,
                    cols,
                    data,
                    dim: mdim,
                },
                scalar,
            ) => {
                let (sc, sdim) = scalar
                    .as_complex_dim()
                    .ok_or_else(|| "Invalid scalar operand for matrix operation".to_owned())?;
                match op {
                    BinOp::Add if self.vectorizing => {
                        let dim = unify_add_dim(Complex64::ONE, mdim, sc, sdim)?;
                        Ok(Value::Matrix {
                            rows,
                            cols,
                            data: data.into_iter().map(|z| z.c_add(sc)).collect(),
                            dim,
                        })
                    }
                    BinOp::Sub if self.vectorizing => {
                        let dim = unify_add_dim(Complex64::ONE, mdim, sc, sdim)?;
                        Ok(Value::Matrix {
                            rows,
                            cols,
                            data: data.into_iter().map(|z| z.c_sub(sc)).collect(),
                            dim,
                        })
                    }
                    BinOp::Mul => Ok(Value::Matrix {
                        rows,
                        cols,
                        data: data.into_iter().map(|z| z.c_mul(sc)).collect(),
                        dim: mdim.mul_dim(sdim),
                    }),
                    BinOp::Div => {
                        let mut out = Vec::with_capacity(data.len());
                        for z in data {
                            out.push(z.c_div(sc)?);
                        }
                        Ok(Value::Matrix {
                            rows,
                            cols,
                            data: out,
                            dim: mdim.div_dim(sdim),
                        })
                    }
                    BinOp::Pow if self.vectorizing => {
                        let mut out = Vec::with_capacity(data.len());
                        for z in data {
                            out.push(z.pow(sc)?);
                        }
                        let new_dim = if mdim.is_dimensionless() {
                            Dimension::DIMENSIONLESS
                        } else {
                            mdim.pow_f64(sc.re).unwrap_or(Dimension::DIMENSIONLESS)
                        };
                        Ok(Value::Matrix {
                            rows,
                            cols,
                            data: out,
                            dim: new_dim,
                        })
                    }
                    BinOp::Pow if sc.is_pure_real() && sc.re == -1.0 && rows == cols => {
                        let mat = matrix_to_real_rows(rows, cols, &data)?;
                        let inv_m = self.backends.num.inv(&mat)?;
                        let inv_dim = mdim
                            .pow_f64(-1.0)
                            .ok_or_else(|| "Cannot invert matrix dimension".to_owned())?;
                        Ok(real_rows_to_matrix(&inv_m, inv_dim))
                    }
                    BinOp::Pow if sc.is_pure_real() && sc.re >= 0.0 && sc.re.fract() == 0.0 && rows == cols => {
                        let k = sc.re.round() as u32;
                        let mut res = vec![Complex64::ZERO; rows * cols];
                        for i in 0..rows {
                            res[i * cols + i] = Complex64::ONE;
                        }
                        let mut base = data;
                        let mut exp = k;
                        while exp > 0 {
                            if exp & 1 == 1 {
                                let mut next = vec![Complex64::ZERO; rows * cols];
                                for i in 0..rows {
                                    for j in 0..cols {
                                        let mut acc = Complex64::ZERO;
                                        for t in 0..cols {
                                            acc = acc.c_add(res[i * cols + t].c_mul(base[t * cols + j]));
                                        }
                                        next[i * cols + j] = acc;
                                    }
                                }
                                res = next;
                            }
                            exp >>= 1;
                            if exp > 0 {
                                let mut next = vec![Complex64::ZERO; rows * cols];
                                for i in 0..rows {
                                    for j in 0..cols {
                                        let mut acc = Complex64::ZERO;
                                        for t in 0..cols {
                                            acc = acc.c_add(base[i * cols + t].c_mul(base[t * cols + j]));
                                        }
                                        next[i * cols + j] = acc;
                                    }
                                }
                                base = next;
                            }
                        }
                        let out_dim = mdim.pow_f64(k as f64).unwrap_or(Dimension::DIMENSIONLESS);
                        Ok(Value::Matrix {
                            rows,
                            cols,
                            data: res,
                            dim: out_dim,
                        })
                    }
                    _ => Err(format!("Unsupported matrix-scalar operator {op:?}")),
                }
            }
            (
                scalar,
                Value::Matrix {
                    rows,
                    cols,
                    data,
                    dim: mdim,
                },
            ) => {
                let (sc, sdim) = scalar
                    .as_complex_dim()
                    .ok_or_else(|| "Invalid scalar operand for matrix operation".to_owned())?;
                match op {
                    BinOp::Add if self.vectorizing => {
                        let dim = unify_add_dim(sc, sdim, Complex64::ONE, mdim)?;
                        Ok(Value::Matrix {
                            rows,
                            cols,
                            data: data.into_iter().map(|z| sc.c_add(z)).collect(),
                            dim,
                        })
                    }
                    BinOp::Sub if self.vectorizing => {
                        let dim = unify_add_dim(sc, sdim, Complex64::ONE, mdim)?;
                        Ok(Value::Matrix {
                            rows,
                            cols,
                            data: data.into_iter().map(|z| sc.c_sub(z)).collect(),
                            dim,
                        })
                    }
                    BinOp::Mul => Ok(Value::Matrix {
                        rows,
                        cols,
                        data: data.into_iter().map(|z| sc.c_mul(z)).collect(),
                        dim: sdim.mul_dim(mdim),
                    }),
                    BinOp::Div if self.vectorizing => {
                        let mut out = Vec::with_capacity(data.len());
                        for z in data {
                            out.push(sc.c_div(z)?);
                        }
                        Ok(Value::Matrix {
                            rows,
                            cols,
                            data: out,
                            dim: sdim.div_dim(mdim),
                        })
                    }
                    BinOp::Pow if self.vectorizing => {
                        let mut out = Vec::with_capacity(data.len());
                        for z in data {
                            out.push(sc.pow(z)?);
                        }
                        Ok(Value::Matrix {
                            rows,
                            cols,
                            data: out,
                            dim: Dimension::DIMENSIONLESS,
                        })
                    }
                    _ => Err(format!("Unsupported scalar-matrix operator {op:?}")),
                }
            }
            _ => unreachable!(),
        }
    }

    fn eval_list(&mut self, items: &[Expr]) -> Result<Value, String> {
        if items.is_empty() {
            return Ok(Value::Matrix {
                rows: 0,
                cols: 0,
                data: Vec::new(),
                dim: Dimension::DIMENSIONLESS,
            });
        }
        // Check 2D list of lists: `[[1, 2], [3, 4]]`
        if items.iter().all(|it| matches!(it, Expr::List(_))) {
            let mut raw_rows: Vec<Vec<Value>> = Vec::with_capacity(items.len());
            let mut cols = 0_usize;
            let mut all_numeric = true;
            for row_e in items {
                if let Expr::List(cells) = row_e {
                    if cols == 0 {
                        cols = cells.len();
                    } else if cells.len() != cols {
                        return Err("Jagged matrix rows are not supported".to_owned());
                    }
                    let mut row_vals = Vec::with_capacity(cells.len());
                    for c in cells {
                        let v = self.eval_expr(c)?;
                        if v.as_complex_dim().is_none() {
                            all_numeric = false;
                        }
                        row_vals.push(v);
                    }
                    raw_rows.push(row_vals);
                }
            }
            if !all_numeric {
                let mut flat = Vec::with_capacity(raw_rows.len() * cols);
                for row in raw_rows {
                    flat.extend(row);
                }
                return Ok(Value::Nested {
                    rows: items.len(),
                    cols,
                    data: flat,
                });
            }
            let mut rows_data: Vec<Vec<(Complex64, Dimension)>> = Vec::with_capacity(raw_rows.len());
            for row in raw_rows {
                let mut rv = Vec::with_capacity(row.len());
                for v in row {
                    rv.push(v.as_complex_dim().expect("verified numeric"));
                }
                rows_data.push(rv);
            }
            let dim = rows_data
                .iter()
                .flatten()
                .find(|(_, d)| !d.is_dimensionless())
                .map(|(_, d)| *d)
                .unwrap_or(Dimension::DIMENSIONLESS);
            let mut flat = Vec::with_capacity(rows_data.len() * cols);
            for row in rows_data {
                for (c, d) in row {
                    if !d.is_dimensionless() && d != dim {
                        return Err("Mixed physical dimensions inside matrix".to_owned());
                    }
                    flat.push(c);
                }
            }
            return Ok(Value::Matrix {
                rows: items.len(),
                cols,
                data: flat,
                dim,
            });
        }

        // 1D column vector (numeric or nested/string)
        let mut raw_vals = Vec::with_capacity(items.len());
        let mut all_numeric = true;
        for it in items {
            let v = self.eval_expr(it)?;
            if v.as_complex_dim().is_none() {
                all_numeric = false;
            }
            raw_vals.push(v);
        }
        if !all_numeric {
            return Ok(Value::Nested {
                rows: raw_vals.len(),
                cols: 1,
                data: raw_vals,
            });
        }
        let vec_vals: Vec<(Complex64, Dimension)> = raw_vals
            .into_iter()
            .map(|v| v.as_complex_dim().expect("verified numeric"))
            .collect();
        let dim = vec_vals
            .iter()
            .find(|(_, d)| !d.is_dimensionless())
            .map(|(_, d)| *d)
            .unwrap_or(Dimension::DIMENSIONLESS);
        let mut flat = Vec::with_capacity(vec_vals.len());
        for (c, d) in vec_vals {
            if !d.is_dimensionless() && d != dim {
                return Err("Mixed physical dimensions inside vector".to_owned());
            }
            flat.push(c);
        }
        Ok(Value::Matrix {
            rows: flat.len(),
            cols: 1,
            data: flat,
            dim,
        })
    }

    fn eval_range(
        &mut self,
        start_e: &Expr,
        second_e: Option<&Expr>,
        end_e: &Expr,
    ) -> Result<Value, String> {
        let (s, sdim) = self
            .eval_expr(start_e)?
            .as_real_si()
            .ok_or_else(|| "Range start must be a real scalar".to_owned())?;
        let (e, edim) = self
            .eval_expr(end_e)?
            .as_real_si()
            .ok_or_else(|| "Range end must be a real scalar".to_owned())?;
        let dim = unify_add_dim(Complex64::real(s), sdim, Complex64::real(e), edim)?;
        let step = if let Some(sec) = second_e {
            let (s2, d2) = self
                .eval_expr(sec)?
                .as_real_si()
                .ok_or_else(|| "Range second value must be a real scalar".to_owned())?;
            let _ = unify_add_dim(Complex64::real(s), dim, Complex64::real(s2), d2)?;
            s2 - s
        } else if e >= s {
            1.0
        } else {
            -1.0
        };
        if step == 0.0 || !step.is_finite() {
            return Err("Range step must be finite and non-zero".to_owned());
        }
        let mut data = Vec::new();
        let mut cur = s;
        let eps = step.abs() * 1e-9;
        while (step > 0.0 && cur <= e + eps) || (step < 0.0 && cur >= e - eps) {
            if data.len() >= MAX_RANGE_LEN {
                return Err(format!("Range exceeds maximum length ({MAX_RANGE_LEN})"));
            }
            data.push(Complex64::real(cur));
            cur += step;
        }
        Ok(Value::Matrix {
            rows: data.len(),
            cols: 1,
            data,
            dim,
        })
    }

    fn eval_index(&mut self, target_e: &Expr, idx_exprs: &[Expr]) -> Result<Value, String> {
        // Evaluate indices first so we can borrow `self.vars` directly for `Expr::Ident` in O(1) without cloning!
        let mut raw_idxs = Vec::with_capacity(idx_exprs.len());
        for ie in idx_exprs {
            let raw_i = self
                .eval_expr(ie)?
                .as_real()
                .ok_or_else(|| "Index must be a real integer".to_owned())?;
            raw_idxs.push(raw_i);
        }

        // Fast zero-copy path when indexing a variable directly (eliminates O(N^2) matrix cloning inside loops!)
        let owned_target: Value;
        let target_ref: &Value = if let Expr::Ident(raw_name) = target_e {
            let cname = canonicalize_identifier(raw_name);
            self.vars
                .get(&cname)
                .ok_or_else(|| format!("Undefined variable or unit '{cname}'"))?
        } else {
            owned_target = self.eval_expr(target_e)?;
            &owned_target
        };

        if let Value::Nested { rows, cols, data } = target_ref {
            if raw_idxs.len() == 1 {
                let raw_i = raw_idxs[0];
                let i = (raw_i.round() as i64) - (self.origin as i64);
                if i < 0 {
                    return Err(format!("Index {raw_i} below ORIGIN {}", self.origin));
                }
                let iu = i as usize;
                if *cols == 1 || *rows == 1 {
                    return data
                        .get(iu)
                        .cloned()
                        .ok_or_else(|| format!("Vector index {raw_i} out of bounds (len {})", data.len()));
                }
                if iu >= *rows {
                    return Err(format!("Row index {raw_i} out of bounds ({rows}x{cols})"));
                }
                return Ok(Value::Nested {
                    rows: 1,
                    cols: *cols,
                    data: data[iu * (*cols)..(iu + 1) * (*cols)].to_vec(),
                });
            }
            if raw_idxs.len() == 2 {
                let raw_r = raw_idxs[0];
                let raw_c = raw_idxs[1];
                let r = (raw_r.round() as i64) - (self.origin as i64);
                let c = (raw_c.round() as i64) - (self.origin as i64);
                if r < 0 || c < 0 || (r as usize) >= *rows || (c as usize) >= *cols {
                    return Err(format!(
                        "Matrix index [{raw_r}, {raw_c}] out of bounds for {rows}x{cols} (ORIGIN={})",
                        self.origin
                    ));
                }
                return Ok(data[(r as usize) * (*cols) + (c as usize)].clone());
            }
            return Err("Only 1D and 2D indexing are supported".to_owned());
        }

        let Value::Matrix {
            rows,
            cols,
            data,
            dim,
        } = target_ref
        else {
            return Err("Indexing requires a vector or matrix".to_owned());
        };
        let (rows, cols, data, dim) = (*rows, *cols, data.as_slice(), *dim);

        if raw_idxs.len() == 1 {
            let raw_i = raw_idxs[0];
            let i = (raw_i.round() as i64) - (self.origin as i64);
            if i < 0 {
                return Err(format!("Index {raw_i} below ORIGIN {}", self.origin));
            }
            let iu = i as usize;
            if cols == 1 {
                let z = *data
                    .get(iu)
                    .ok_or_else(|| format!("Vector index {raw_i} out of bounds (len {rows})"))?;
                return Ok(Value::from_complex_dim(z, dim));
            }
            if rows == 1 {
                let z = *data
                    .get(iu)
                    .ok_or_else(|| format!("Vector index {raw_i} out of bounds (len {cols})"))?;
                return Ok(Value::from_complex_dim(z, dim));
            }
            if iu >= rows {
                return Err(format!("Row index {raw_i} out of bounds ({rows}x{cols})"));
            }
            let row_slice = data[iu * cols..(iu + 1) * cols].to_vec();
            return Ok(Value::Matrix {
                rows: 1,
                cols,
                data: row_slice,
                dim,
            });
        }
        if raw_idxs.len() == 2 {
            let raw_r = raw_idxs[0];
            let raw_c = raw_idxs[1];
            let r = (raw_r.round() as i64) - (self.origin as i64);
            let c = (raw_c.round() as i64) - (self.origin as i64);
            if r < 0 || c < 0 || (r as usize) >= rows || (c as usize) >= cols {
                return Err(format!(
                    "Matrix index [{raw_r}, {raw_c}] out of bounds for {rows}x{cols} (ORIGIN={})",
                    self.origin
                ));
            }
            let z = data[(r as usize) * cols + (c as usize)];
            return Ok(Value::from_complex_dim(z, dim));
        }
        Err("Only 1D and 2D indexing are supported".to_owned())
    }

    fn eval_call(&mut self, raw_name: &str, args: &[Expr]) -> Result<Value, String> {
        let name = canonicalize_identifier(raw_name);

        // Special lazy forms (`if_cond`, `summation`, `mproduct`, `integrate`, `deriv`, `root`, `vectorize`, `__om_unit__`)
        match name.as_str() {
            "if_cond" | "if" => {
                if args.len() != 3 {
                    return Err("if_cond requires 3 arguments (cond, then_val, else_val)".to_owned());
                }
                let cond = self.eval_expr(&args[0])?;
                return if cond.is_truthy() {
                    self.eval_expr(&args[1])
                } else {
                    self.eval_expr(&args[2])
                };
            }
            "__om_unit__" => {
                if let Some(Expr::Str(u)) = args.first() {
                    let spec = self.backends.units.parse_unit(u)?;
                    return Ok(Value::from_real_dim(spec.scale, spec.dim));
                }
                return Err("__om_unit__ expects unit string".to_owned());
            }
            "summation" | "mproduct" => {
                return self.eval_summation_or_product(&name, args);
            }
            "integrate" => {
                return self.eval_integrate(args);
            }
            "deriv" => {
                return self.eval_deriv(args);
            }
            "root" => {
                return self.eval_root(args);
            }
            "vectorize" => {
                if let Some(inner) = args.first() {
                    let prev = self.vectorizing;
                    self.vectorizing = true;
                    let res = self.eval_expr(inner);
                    self.vectorizing = prev;
                    return res;
                }
                return Err("vectorize requires 1 argument".to_owned());
            }
            "matrix" if args.len() == 3 => {
                // Mathcad 3-arg matrix builder: `matrix(rows, cols, f)` -> M[i, j] = f(i + ORIGIN, j + ORIGIN)
                let r_cnt = self
                    .eval_expr(&args[0])?
                    .as_real()
                    .ok_or_else(|| "matrix rows must be integer".to_owned())?
                    .round() as usize;
                let c_cnt = self
                    .eval_expr(&args[1])?
                    .as_real()
                    .ok_or_else(|| "matrix cols must be integer".to_owned())?
                    .round() as usize;
                if r_cnt * c_cnt > MAX_RANGE_LEN {
                    return Err("matrix size exceeds safety limit".to_owned());
                }
                let Expr::Ident(fn_name_raw) = &args[2] else {
                    return Err("matrix(r, c, f) 3rd argument must be function name".to_owned());
                };
                let fn_name = canonicalize_identifier(fn_name_raw);
                let mut data = Vec::with_capacity(r_cnt * c_cnt);
                let mut mat_dim = Dimension::DIMENSIONLESS;
                for ri in 0..r_cnt {
                    for ci in 0..c_cnt {
                        self.tick_op()?;
                        let i_val = Value::Real((ri as i64 + self.origin as i64) as f64);
                        let j_val = Value::Real((ci as i64 + self.origin as i64) as f64);
                        let cell_v = if let Some(ufn) = self.funcs.get(&fn_name).cloned() {
                            self.call_user_fn(&fn_name, &ufn, vec![i_val, j_val])?
                        } else {
                            self.eval_builtin(&fn_name, vec![i_val, j_val])?
                        };
                        let (zc, zd) = cell_v
                            .as_complex_dim()
                            .ok_or_else(|| "matrix builder function must return scalar".to_owned())?;
                        if mat_dim.is_dimensionless() && !zd.is_dimensionless() {
                            mat_dim = zd;
                        }
                        data.push(zc);
                    }
                }
                return Ok(Value::Matrix {
                    rows: r_cnt,
                    cols: c_cnt,
                    data,
                    dim: mat_dim,
                });
            }
            _ => {}
        }

        // User-defined function takes priority over builtins (Mathcad semantics)
        if let Some(ufn) = self.funcs.get(&name).cloned() {
            let mut eval_args = Vec::with_capacity(args.len());
            for a in args {
                eval_args.push(self.eval_expr(a)?);
            }
            if self.vectorizing
                && eval_args.len() == 1
                && let Value::Matrix {
                    rows,
                    cols,
                    data,
                    dim,
                } = &eval_args[0]
            {
                let mut out = Vec::with_capacity(data.len());
                let mut out_dim = Dimension::DIMENSIONLESS;
                for &z in data {
                    self.tick_op()?;
                    let v = self.call_user_fn(&name, &ufn, vec![Value::from_complex_dim(z, *dim)])?;
                    let (zc, zd) = v
                        .as_complex_dim()
                        .ok_or_else(|| "Vectorized call must return scalar".to_owned())?;
                    if out_dim.is_dimensionless() && !zd.is_dimensionless() {
                        out_dim = zd;
                    }
                    out.push(zc);
                }
                return Ok(Value::Matrix {
                    rows: *rows,
                    cols: *cols,
                    data: out,
                    dim: out_dim,
                });
            }
            return self.call_user_fn(&name, &ufn, eval_args);
        }

        // Evaluate arguments eagerly for built-in functions
        let mut vals = Vec::with_capacity(args.len());
        for a in args {
            vals.push(self.eval_expr(a)?);
        }
        // Elementwise vectorization for single-matrix argument on scalar built-ins
        if self.vectorizing
            && vals.len() == 1
            && let Value::Matrix {
                rows,
                cols,
                data,
                dim,
            } = &vals[0]
            && !matches!(
                name.to_ascii_lowercase().as_str(),
                "min"
                    | "max"
                    | "sum"
                    | "sum_vec"
                    | "prod"
                    | "prod_vec"
                    | "mean"
                    | "stdev"
                    | "std"
                    | "var"
                    | "median"
                    | "rows"
                    | "cols"
                    | "length"
                    | "last"
                    | "transpose"
                    | "transp"
                    | "det"
                    | "inv"
                    | "tr"
                    | "trace"
                    | "rank"
                    | "rref"
                    | "eigenvals"
                    | "eigenvecs"
                    | "sort"
                    | "reverse"
                    | "norm"
                    | "norm1"
                    | "norm2"
                    | "norme"
                    | "normi"
                    | "diag"
                    | "matrix"
                    | "polyroots"
            )
        {
            let mut out = Vec::with_capacity(data.len());
            let mut out_dim = Dimension::DIMENSIONLESS;
            for &z in data {
                self.tick_op()?;
                let v = self.eval_builtin(&name, vec![Value::from_complex_dim(z, *dim)])?;
                let (zc, zd) = v
                    .as_complex_dim()
                    .ok_or_else(|| "Vectorized builtin must return scalar".to_owned())?;
                if out_dim.is_dimensionless() && !zd.is_dimensionless() {
                    out_dim = zd;
                }
                out.push(zc);
            }
            return Ok(Value::Matrix {
                rows: *rows,
                cols: *cols,
                data: out,
                dim: out_dim,
            });
        }
        self.eval_builtin(&name, vals)
    }

    pub(crate) fn call_user_fn(
        &mut self,
        name: &str,
        ufn: &UserFn,
        eval_args: Vec<Value>,
    ) -> Result<Value, String> {
        if let UserFn::TableInterp { ts, ys } = ufn {
            if eval_args.len() != 1 {
                return Err(format!("Odesolve function '{name}' expects 1 argument"));
            }
            let (tq, _) = eval_args[0]
                .as_real_si()
                .ok_or_else(|| format!("Odesolve function '{name}' expects real scalar argument"))?;
            if ts.is_empty() || ts.len() != ys.len() {
                return Err(format!("Odesolve function '{name}' has empty solution table"));
            }
            if ts.len() == 1 {
                return Ok(Value::Real(ys[0]));
            }
            // Linear interpolation (handles ascending or descending t)
            let ascending = ts[ts.len() - 1] >= ts[0];
            let mut idx = 0_usize;
            while idx + 2 < ts.len()
                && ((ascending && tq > ts[idx + 1]) || (!ascending && tq < ts[idx + 1]))
            {
                idx += 1;
            }
            let dt = ts[idx + 1] - ts[idx];
            let y = if dt.abs() < 1e-15 {
                ys[idx]
            } else {
                ys[idx] + (ys[idx + 1] - ys[idx]) * (tq - ts[idx]) / dt
            };
            return Ok(Value::Real(y));
        }
        let params = match ufn {
            UserFn::Expr { params, .. } | UserFn::Program { params, .. } => params,
            UserFn::TableInterp { .. } => unreachable!(),
        };
        if eval_args.len() != params.len() {
            return Err(format!(
                "Function '{name}' expects {} arguments, got {}",
                params.len(),
                eval_args.len()
            ));
        }
        let mut saved: Vec<(String, Option<Value>)> = Vec::with_capacity(params.len());
        for (p, v) in params.iter().zip(eval_args) {
            let prev = self.vars.insert(p.clone(), v);
            saved.push((p.clone(), prev));
        }
        self.depth += 1;
        let res = match ufn {
            UserFn::Expr { body, .. } => self.eval_expr(body),
            UserFn::Program { code, .. } => execute_program(code, self),
            UserFn::TableInterp { .. } => unreachable!(),
        };
        self.depth -= 1;
        for (p, prev) in saved {
            if let Some(old) = prev {
                self.vars.insert(p, old);
            } else {
                self.vars.remove(&p);
            }
        }
        res
    }

    fn eval_summation_or_product(&mut self, kind: &str, args: &[Expr]) -> Result<Value, String> {
        if args.len() != 4 && args.len() != 2 {
            return Err(format!(
                "{kind} requires 2 (expr, range_var) or 4 (expr, var, lo, hi) arguments"
            ));
        }
        let Expr::Ident(var_name) = &args[1] else {
            return Err(format!("{kind} 2nd argument must be a loop variable name"));
        };
        let iter_vals: Vec<Value> = if args.len() == 2 {
            if let Some(rv) = self.range_vars.get(var_name).cloned() {
                rv
            } else if let Some(Value::Matrix { data, dim, .. }) = self.vars.get(var_name).cloned() {
                data.into_iter()
                    .map(|z| Value::from_complex_dim(z, dim))
                    .collect()
            } else {
                return Err(format!(
                    "{kind} range variable '{var_name}' is not defined as a range or vector"
                ));
            }
        } else {
            let lo = self
                .eval_expr(&args[2])?
                .as_real()
                .ok_or_else(|| "Lower bound must be real".to_owned())?
                .round() as i64;
            let hi = self
                .eval_expr(&args[3])?
                .as_real()
                .ok_or_else(|| "Upper bound must be real".to_owned())?
                .round() as i64;
            if (hi - lo).abs() > MAX_RANGE_LEN as i64 {
                return Err(format!("{kind} iteration count exceeds limit"));
            }
            (lo..=hi).map(|k| Value::Real(k as f64)).collect()
        };

        let prev = self.vars.get(var_name).cloned();
        let is_sum = kind == "summation";
        let mut acc = if is_sum { Complex64::ZERO } else { Complex64::ONE };
        let mut acc_dim = Dimension::DIMENSIONLESS;
        let mut has_dim = false;

        for val_k in iter_vals {
            self.tick_op()?;
            self.vars.insert(var_name.clone(), val_k);
            let term = self.eval_expr(&args[0])?;
            let (tc, td) = term
                .as_complex_dim()
                .ok_or_else(|| format!("{kind} body must evaluate to a scalar"))?;
            if is_sum {
                if !has_dim {
                    acc_dim = td;
                    has_dim = true;
                } else {
                    acc_dim = unify_add_dim(acc, acc_dim, tc, td)?;
                }
                acc = acc.c_add(tc);
            } else {
                acc = acc.c_mul(tc);
                acc_dim = acc_dim.mul_dim(td);
            }
        }
        if let Some(old) = prev {
            self.vars.insert(var_name.clone(), old);
        } else {
            self.vars.remove(var_name);
        }
        Ok(Value::from_complex_dim(acc, acc_dim))
    }

    fn eval_integrate(&mut self, args: &[Expr]) -> Result<Value, String> {
        if args.len() != 4 {
            return Err("integrate requires 4 arguments (expr, var, a, b)".to_owned());
        }
        let Expr::Ident(var_name) = &args[1] else {
            return Err("integrate 2nd argument must be integration variable".to_owned());
        };
        let (a, adim) = self
            .eval_expr(&args[2])?
            .as_real_si()
            .ok_or_else(|| "Lower integration bound must be real".to_owned())?;
        let (b, bdim) = self
            .eval_expr(&args[3])?
            .as_real_si()
            .ok_or_else(|| "Upper integration bound must be real".to_owned())?;
        let xdim = unify_add_dim(Complex64::real(a), adim, Complex64::real(b), bdim)?;

        if a == b {
            return Ok(Value::from_real_dim(0.0, xdim));
        }

        const GL_X: [f64; 8] = [
            -0.9602898564975363,
            -0.7966664774136267,
            -0.525_532_409_916_329,
            -0.1834346424956498,
            0.1834346424956498,
            0.525_532_409_916_329,
            0.7966664774136267,
            0.9602898564975363,
        ];
        const GL_W: [f64; 8] = [
            0.1012285362903763,
            0.2223810344533745,
            0.3137066458778873,
            0.362_683_783_378_362,
            0.362_683_783_378_362,
            0.3137066458778873,
            0.2223810344533745,
            0.1012285362903763,
        ];

        let prev = self.vars.get(var_name).cloned();
        let mut f_dim = Dimension::DIMENSIONLESS;
        let probe_x = match (a.is_finite(), b.is_finite()) {
            (true, true) => 0.5 * (a + b),
            (true, false) => a + 1.0,
            (false, true) => b - 1.0,
            (false, false) => 0.0,
        };
        self.vars
            .insert(var_name.clone(), Value::from_real_dim(probe_x, xdim));
        if let Ok(v) = self.eval_expr(&args[0])
            && let Some((_, d)) = v.as_real_si()
        {
            f_dim = d;
        }

        // Handle finite and improper infinite limits via smooth rational/tangent substitution
        let (t_lo, t_hi, mode, sign) = match (a.is_finite(), b.is_finite()) {
            (true, true) => (a, b, 0_u8, 1.0_f64),
            (true, false) => {
                if b.is_sign_positive() {
                    (0.0, 1.0, 1_u8, 1.0) // x = a + t / (1 - t), dx = dt / (1 - t)^2
                } else {
                    (0.0, 1.0, 2_u8, -1.0) // integral from a to -inf = -integral(-inf..a)
                }
            }
            (false, true) => {
                if a.is_sign_negative() {
                    (0.0, 1.0, 2_u8, 1.0) // x = b - t / (1 - t), dx = dt / (1 - t)^2
                } else {
                    (0.0, 1.0, 1_u8, -1.0)
                }
            }
            (false, false) => {
                let s = if a.is_sign_negative() && b.is_sign_positive() {
                    1.0
                } else if a.is_sign_positive() && b.is_sign_negative() {
                    -1.0
                } else {
                    0.0
                };
                (-std::f64::consts::FRAC_PI_2, std::f64::consts::FRAC_PI_2, 3_u8, s)
            }
        };

        let panel_schedule: &[usize] = if mode == 0 {
            &[4, 8, 16, 32]
        } else {
            &[8, 16, 32, 64]
        };
        let mut prev_est: Option<f64> = None;
        let mut final_total = 0.0;
        let mut first_err: Option<String> = None;

        'schedule: for &panels in panel_schedule {
            let h = (t_hi - t_lo) / (panels as f64);
            let mut total = 0.0;
            for p in 0..panels {
                let mid = t_lo + (p as f64 + 0.5) * h;
                let half = 0.5 * h;
                let mut sum = 0.0;
                for i in 0..8 {
                    let t = mid + half * GL_X[i];
                    let (x, jac) = match mode {
                        0 => (t, 1.0),
                        1 => {
                            let d = 1.0 - t;
                            let anchor = if a.is_finite() { a } else { b };
                            (anchor + t / d, 1.0 / (d * d))
                        }
                        2 => {
                            let d = 1.0 - t;
                            let anchor = if b.is_finite() { b } else { a };
                            (anchor - t / d, 1.0 / (d * d))
                        }
                        _ => {
                            let c = t.cos();
                            (t.tan(), 1.0 / (c * c))
                        }
                    };
                    self.vars
                        .insert(var_name.clone(), Value::from_real_dim(x, xdim));
                    match self.eval_expr(&args[0]).and_then(|v| {
                        v.as_real_si()
                            .map(|(r, _)| r)
                            .ok_or_else(|| "Integrand must evaluate to a real scalar".to_owned())
                    }) {
                        Ok(fv) => {
                            let contrib = if fv == 0.0 { 0.0 } else { fv * jac };
                            if contrib.is_finite() {
                                sum += GL_W[i] * contrib;
                            }
                        }
                        Err(err) => {
                            first_err = Some(err);
                            break 'schedule;
                        }
                    }
                }
                total += sum * half;
            }
            final_total = total;
            if let Some(prev_v) = prev_est {
                let tol = 1e-9 * total.abs().max(1e-12);
                if (total - prev_v).abs() <= tol {
                    break 'schedule;
                }
            }
            prev_est = Some(total);
        }
        let total = final_total;
        if let Some(old) = prev {
            self.vars.insert(var_name.clone(), old);
        } else {
            self.vars.remove(var_name);
        }
        if let Some(err) = first_err {
            return Err(err);
        }
        Ok(Value::from_real_dim(sign * total, f_dim.mul_dim(xdim)))
    }

    fn eval_deriv(&mut self, args: &[Expr]) -> Result<Value, String> {
        if args.len() < 2 {
            return Err("deriv requires (expr, var[, point])".to_owned());
        }
        let Expr::Ident(var_name) = &args[1] else {
            return Err("deriv 2nd argument must be variable name".to_owned());
        };
        let (x0, xdim) = if args.len() >= 3 {
            self.eval_expr(&args[2])?
                .as_real_si()
                .ok_or_else(|| "Derivative evaluation point must be real".to_owned())?
        } else {
            self.vars
                .get(var_name)
                .and_then(Value::as_real_si)
                .ok_or_else(|| format!("Variable '{var_name}' not defined for derivative"))?
        };
        let h = 1e-6 * x0.abs().max(1.0);
        let prev = self.vars.get(var_name).cloned();
        self.vars
            .insert(var_name.clone(), Value::from_real_dim(x0 + h, xdim));
        let (fp, fdim) = self
            .eval_expr(&args[0])?
            .as_real_si()
            .ok_or_else(|| "Derivative body must be real".to_owned())?;
        self.vars
            .insert(var_name.clone(), Value::from_real_dim(x0 - h, xdim));
        let (fm, _) = self
            .eval_expr(&args[0])?
            .as_real_si()
            .ok_or_else(|| "Derivative body must be real".to_owned())?;
        if let Some(old) = prev {
            self.vars.insert(var_name.clone(), old);
        } else {
            self.vars.remove(var_name);
        }
        Ok(Value::from_real_dim((fp - fm) / (2.0 * h), fdim.div_dim(xdim)))
    }

    fn eval_root(&mut self, args: &[Expr]) -> Result<Value, String> {
        if args.len() < 2 {
            return Err("root requires (expr, var[, a, b])".to_owned());
        }
        let Expr::Ident(var_raw) = &args[1] else {
            return Err("root 2nd argument must be variable name".to_owned());
        };
        let var_name = canonicalize_identifier(var_raw);
        let prev = self.vars.get(&var_name).cloned();

        let cand_res: Result<(f64, Dimension), String> = if args.len() >= 4 {
            let (a_in, ad) = self
                .eval_expr(&args[2])?
                .as_real_si()
                .ok_or_else(|| "root bracket start must be real".to_owned())?;
            let (b_in, bd) = self
                .eval_expr(&args[3])?
                .as_real_si()
                .ok_or_else(|| "root bracket end must be real".to_owned())?;
            let xdim = unify_add_dim(Complex64::real(a_in), ad, Complex64::real(b_in), bd)?;
            let mut a = a_in;
            let mut b = b_in;

            self.vars
                .insert(var_name.clone(), Value::from_real_dim(a, xdim));
            let fa = self
                .eval_expr(&args[0])?
                .as_real_si()
                .ok_or_else(|| "root function must return a pure real scalar".to_owned())?
                .0;
            self.vars
                .insert(var_name.clone(), Value::from_real_dim(b, xdim));
            let fb = self
                .eval_expr(&args[0])?
                .as_real_si()
                .ok_or_else(|| "root function must return a pure real scalar".to_owned())?
                .0;

            if !fa.is_finite() || !fb.is_finite() {
                Err("root bracket endpoints evaluated to non-finite value".to_owned())
            } else if fa * fb > 0.0 {
                Err("root bracket endpoints do not straddle zero".to_owned())
            } else {
                let mut fa_cur = fa;
                let mut mid = 0.5 * (a + b);
                let mut eval_err: Option<String> = None;
                for _ in 0..100 {
                    mid = 0.5 * (a + b);
                    if (b - a).abs() <= 1e-13 * 1.0_f64.max(mid.abs()) {
                        break;
                    }
                    self.vars
                        .insert(var_name.clone(), Value::from_real_dim(mid, xdim));
                    match self.eval_expr(&args[0]) {
                        Ok(val) => {
                            let Some((fm, _)) = val.as_real_si() else {
                                eval_err = Some("root function returned complex value".to_owned());
                                break;
                            };
                            if !fm.is_finite() {
                                eval_err = Some("root hit singularity/pole inside bracket".to_owned());
                                break;
                            }
                            if fm == 0.0 {
                                break;
                            }
                            if fa_cur * fm <= 0.0 {
                                b = mid;
                            } else {
                                a = mid;
                                fa_cur = fm;
                            }
                        }
                        Err(e) => {
                            eval_err = Some(e);
                            break;
                        }
                    }
                }
                if let Some(e) = eval_err {
                    Err(e)
                } else {
                    Ok((mid, xdim))
                }
            }
        } else {
            let (x0, xd) = prev
                .as_ref()
                .and_then(Value::as_real_si)
                .unwrap_or((1.0, Dimension::DIMENSIONLESS));
            // Damped Newton / secant from initial guess `x0`
            let mut x = x0;
            let mut err_opt: Option<String> = None;
            for _ in 0..100 {
                self.tick_op()?;
                self.vars
                    .insert(var_name.clone(), Value::from_real_dim(x, xd));
                let fv_val = match self.eval_expr(&args[0]) {
                    Ok(v) => v,
                    Err(e) => {
                        err_opt = Some(e);
                        break;
                    }
                };
                let Some((fx, _)) = fv_val.as_real_si() else {
                    err_opt = Some("root function must return a pure real scalar".to_owned());
                    break;
                };
                if !fx.is_finite() {
                    err_opt = Some("root function evaluated to non-finite value".to_owned());
                    break;
                }
                if fx.abs() <= 1e-13 {
                    break;
                }
                let h = 1e-7 * x.abs().max(1.0);
                self.vars
                    .insert(var_name.clone(), Value::from_real_dim(x + h, xd));
                let Some((fxh, _)) = self.eval_expr(&args[0]).ok().and_then(|v| v.as_real_si())
                else {
                    break;
                };
                let df = (fxh - fx) / h;
                if !df.is_finite() || df.abs() < 1e-15 {
                    break;
                }
                let step = (fx / df).clamp(-10.0 * x.abs().max(1.0), 10.0 * x.abs().max(1.0));
                x -= step;
                if step.abs() <= 1e-13 * x.abs().max(1.0) {
                    break;
                }
            }
            if let Some(e) = err_opt {
                Err(e)
            } else {
                Ok((x, xd))
            }
        };

        let verified = cand_res.and_then(|(x_star, xdim)| {
            self.verify_real_root(&args[0], &var_name, x_star, xdim)?;
            Ok(Value::from_real_dim(x_star, xdim))
        });

        if let Some(old) = prev {
            self.vars.insert(var_name, old);
        } else {
            self.vars.remove(&var_name);
        }
        verified
    }

    /// Strict mathematical root verifier:
    /// - Rejects poles (`1/(x-0.4)`, `tan(x)`) via residual magnitude + local continuity growth check
    /// - Rejects excluded domain points (`(x-1)^2/(x-1)`) via direct AST denominator-zero check
    /// - Rejects complex-valued functions (`x + 1i`, `x + 1e-16*1i`)
    /// - Rejects underflow / cancellation / strictly positive minima (`exp(-x)`, `exp(-x^2)`,
    ///   `x^2 + 1e-90`, `(10^16 + x^2 + 1) - 10^16`) in 54-digit arbitrary-exponent `BigFloat`
    /// - Preserves genuine simple and even/odd-multiplicity roots (`(x-3)^2`, `(x-3)^3`) and user overrides.
    fn verify_real_root(
        &mut self,
        expr: &Expr,
        var_name: &str,
        x_star: f64,
        xdim: Dimension,
    ) -> Result<(), String> {
        if !x_star.is_finite() {
            return Err("root candidate is non-finite".to_owned());
        }
        // 1. Evaluate UNSIMPLIFIED original AST at `x_star` in f64: must succeed, be finite & pure real!
        self.vars
            .insert(var_name.to_owned(), Value::from_real_dim(x_star, xdim));
        let val0 = self.eval_expr(expr)?;
        let Some((f0, _)) = val0.as_real_si() else {
            return Err("root rejected complex or non-real function value".to_owned());
        };
        if !f0.is_finite() {
            return Err("root candidate lies on a singularity or pole".to_owned());
        }

        // 2. Original domain check: reject if ANY denominator in the original AST vanishes at `x_star`
        // (catches `(x-1)^2/(x-1)` even when bisection stops at `1 + 1e-13`!).
        if self.has_zero_denominator_near(expr, var_name, x_star, xdim) {
            return Err("root candidate lies on an excluded point of the original domain (zero denominator)".to_owned());
        }

        // 3. Continuity / pole rejection: compare `|f(x_star ± h)|` at two scales `h1 > h2`.
        // At a pole (`1/(x-0.4)`, `tan(x)`), `|f|` explodes as `h -> 0` and `|f0|` is huge!
        let scale_x = x_star.abs().max(1.0);
        let h1 = 1e-4 * scale_x;
        let h2 = 1e-7 * scale_x;
        let eval_f64 = |ctx: &mut EvalContext<'_>, xv: f64| -> Option<f64> {
            ctx.vars
                .insert(var_name.to_owned(), Value::from_real_dim(xv, xdim));
            ctx.eval_expr(expr).ok()?.as_real_si().map(|(r, _)| r).filter(|r| r.is_finite())
        };
        let (fp1, fm1) = (eval_f64(self, x_star + h1), eval_f64(self, x_star - h1));
        let (fp2, fm2) = (eval_f64(self, x_star + h2), eval_f64(self, x_star - h2));
        if let (Some(p1), Some(m1), Some(p2), Some(m2)) = (fp1, fm1, fp2, fm2) {
            let max1 = p1.abs().max(m1.abs());
            let max2 = p2.abs().max(m2.abs());
            // Pole signature: magnitude grows sharply as we zoom in (`max2 > 10 * max1`) OR `|f0| > max2 * 10`
            if (max1 > 0.0 && max2 > 20.0 * max1.max(1.0))
                || (f0.abs() > 1e-5 && f0.abs() > 10.0 * max1.max(1.0))
            {
                return Err(format!(
                    "root rejected discontinuity/pole at x={x_star} (|f(x)|={:.3e})",
                    f0.abs()
                ));
            }
        }
        if f0.abs() > 1e-5 {
            return Err(format!(
                "root residual too large (|f({x_star})| = {:.3e})",
                f0.abs()
            ));
        }

        // 4. 54-digit arbitrary-exponent BigFloat verification (catches `exp(-1000)`, `exp(-x^2)`,
        // `x^2 + 1e-90`, `(10^16 + x^2 + 1) - 10^16` while accepting `(x-3)^2`, `(x-3)^3`, user overrides!)
        let x_bf = BigFloat::from_f64(x_star)?;
        let ov0 = vec![(var_name.to_owned(), x_bf)];
        if let Ok(f0_hp) = eval_expr_highprec(expr, self, &ov0, 0) {
            let tol_hp = BigFloat::parse_decimal("1e-5")?;
            if f0_hp.abs().cmp_abs(&tol_hp) == std::cmp::Ordering::Greater {
                return Err(format!(
                    "root rejected in high precision (|f_hp({x_star})| ≈ {:.3e})",
                    f0_hp.to_f64().abs()
                ));
            }
            if f0_hp.is_zero() {
                return Ok(());
            }
            // Check sign change at several neighborhood scales in BigFloat
            for &rel_h in &[1e-9_f64, 1e-6, 1e-4, 1e-2] {
                let h_bf = BigFloat::from_f64(rel_h * scale_x)?;
                let ovp = vec![(var_name.to_owned(), x_bf.add(h_bf))];
                let ovm = vec![(var_name.to_owned(), x_bf.sub(h_bf))];
                if let (Ok(fp), Ok(fm)) = (
                    eval_expr_highprec(expr, self, &ovp, 0),
                    eval_expr_highprec(expr, self, &ovm, 0),
                ) && fp.signum() * fm.signum() < 0
                {
                    // Confirmed continuous sign change (already checked non-pole above!)
                    return Ok(());
                }
            }
            // No sign change: could be a genuine even-multiplicity tangent root like `(x-3)^2`
            // OR a spurious strictly-positive minimum/tail like `exp(-x)`, `exp(-x^2)`, `x^2 + 1e-90`!
            // Step A: require bilateral U-minimum (strictly larger |f| on BOTH sides)
            let h_u = BigFloat::from_f64(1e-5 * scale_x)?;
            let fp_u = eval_expr_highprec(expr, self, &[(var_name.to_owned(), x_bf.add(h_u))], 0)?;
            let fm_u = eval_expr_highprec(expr, self, &[(var_name.to_owned(), x_bf.sub(h_u))], 0)?;
            if !(fp_u.abs().cmp_abs(&f0_hp.abs()) == std::cmp::Ordering::Greater
                && fm_u.abs().cmp_abs(&f0_hp.abs()) == std::cmp::Ordering::Greater)
            {
                return Err(format!(
                    "root rejected monotonic/asymptotic tail with no zero crossing (log10|f| = {})",
                    f0_hp.log10_approx()
                ));
            }
            // Step B: refine stationary minimum `cur_x` using parabolic Newton on f'(x) = 0 in 54-digit BigFloat
            // (converges quadratically to 50+ digits in ~8 steps: `(x-3)^2` hits exact 0 while `x^2 + 1e-90` stays strictly 1e-90!).
            let mut cur_x = x_bf;
            let mut cur_f = f0_hp;
            let two = BigFloat::from_i64(2);
            let mut step_exp = -8_i64;
            for _ in 0..16 {
                if cur_f.is_zero() || cur_f.log10_approx() <= -95 {
                    break;
                }
                let Ok(h_n) = BigFloat::parse_decimal(&format!("1e{step_exp}")) else {
                    break;
                };
                let Ok(fp) = eval_expr_highprec(expr, self, &[(var_name.to_owned(), cur_x.add(h_n))], 0) else {
                    break;
                };
                let Ok(fm) = eval_expr_highprec(expr, self, &[(var_name.to_owned(), cur_x.sub(h_n))], 0) else {
                    break;
                };
                let num = fp.sub(fm).mul(h_n);
                let den = two.mul(fp.add(fm).sub(two.mul(cur_f)));
                if den.is_zero() {
                    break;
                }
                let Ok(dx) = num.div(den) else {
                    break;
                };
                let cand_x = cur_x.sub(dx);
                if let Ok(cand_f) = eval_expr_highprec(expr, self, &[(var_name.to_owned(), cand_x)], 0)
                    && cand_f.abs().cmp_abs(&cur_f.abs()) == std::cmp::Ordering::Less
                {
                    cur_x = cand_x;
                    cur_f = cand_f;
                }
                step_exp = (step_exp - 4).max(-26);
            }
            if cur_f.is_zero() || cur_f.log10_approx() <= -95 {
                return Ok(());
            }
            // Also check exact nearest integer/decimal snap if within 1e-30 (e.g. x = 3.00000...001)
            let snapped = cur_x.round();
            if snapped.sub(cur_x).abs().log10_approx() < -18
                && let Ok(fs) = eval_expr_highprec(expr, self, &[(var_name.to_owned(), snapped)], 0)
                && fs.abs().cmp_abs(&cur_f.abs()) == std::cmp::Ordering::Less
            {
                cur_x = snapped;
                cur_f = fs;
            }
            if cur_f.is_zero() || cur_f.log10_approx() <= -95 {
                return Ok(());
            }
            // Probe at `h_tiny = 10^(floor(log10|cur_f|)/2 - 4)`:
            // For a strictly positive floor `c > 0` (`x^2 + 1e-90`), `f(cur_x + h_tiny) - cur_f ≈ h_tiny^2 << cur_f`!
            let half_exp = (cur_f.log10_approx() / 2) - 4;
            let h_tiny = BigFloat::parse_decimal(&format!("1e{half_exp}"))?;
            let fp_tiny = eval_expr_highprec(expr, self, &[(var_name.to_owned(), cur_x.add(h_tiny))], 0)?;
            let delta_tiny = fp_tiny.sub(cur_f).abs();
            let is_positive_floor = !cur_f.is_zero()
                && cur_f.abs().cmp_abs(&delta_tiny.mul(BigFloat::from_i64(100)))
                    == std::cmp::Ordering::Greater;
            if is_positive_floor || cur_f.log10_approx() > -30 {
                return Err(format!(
                    "root rejected strictly non-zero tangent minimum (log10|f_min| = {})",
                    cur_f.log10_approx()
                ));
            }
        }
        Ok(())
    }

    fn has_zero_denominator_near(
        &mut self,
        expr: &Expr,
        var_name: &str,
        x_star: f64,
        xdim: Dimension,
    ) -> bool {
        match expr {
            Expr::Binary {
                op: BinOp::Div,
                lhs,
                rhs,
            } => {
                self.vars
                    .insert(var_name.to_owned(), Value::from_real_dim(x_star, xdim));
                let d0 = self.eval_expr(rhs).ok().and_then(|v| v.as_real_si()).map(|(r, _)| r);
                let h = 1e-4 * x_star.abs().max(1.0);
                self.vars
                    .insert(var_name.to_owned(), Value::from_real_dim(x_star + h, xdim));
                let dp = self.eval_expr(rhs).ok().and_then(|v| v.as_real_si()).map(|(r, _)| r);
                self.vars
                    .insert(var_name.to_owned(), Value::from_real_dim(x_star - h, xdim));
                let dm = self.eval_expr(rhs).ok().and_then(|v| v.as_real_si()).map(|(r, _)| r);
                if let Some(v0) = d0 {
                    let scale = dp.unwrap_or(0.0).abs().max(dm.unwrap_or(0.0).abs()).max(1e-6);
                    if v0 == 0.0 || v0.abs() <= 1e-9 * scale {
                        return true;
                    }
                    if let (Some(vp), Some(vm)) = (dp, dm)
                        && vp * vm <= 0.0
                        && v0.abs() <= 1e-6 * scale
                    {
                        return true;
                    }
                }
                self.has_zero_denominator_near(lhs, var_name, x_star, xdim)
                    || self.has_zero_denominator_near(rhs, var_name, x_star, xdim)
            }
            Expr::Binary { lhs, rhs, .. } => {
                self.has_zero_denominator_near(lhs, var_name, x_star, xdim)
                    || self.has_zero_denominator_near(rhs, var_name, x_star, xdim)
            }
            Expr::Unary { expr: inner, .. } => {
                self.has_zero_denominator_near(inner, var_name, x_star, xdim)
            }
            Expr::Call { args, .. } => args
                .iter()
                .any(|a| self.has_zero_denominator_near(a, var_name, x_star, xdim)),
            _ => false,
        }
    }

    fn eval_builtin(&mut self, name: &str, args: Vec<Value>) -> Result<Value, String> {
        let low = name.to_ascii_lowercase();
        match low.as_str() {
            // Basic & transcendental scalar/complex math
            "sqrt" => unary_scalar(&args, |z, d| {
                let nd = d
                    .pow_f64(0.5)
                    .ok_or_else(|| "Cannot take square root of this physical dimension".to_owned())?;
                Ok(Value::from_complex_dim(z.sqrt(), nd))
            }),
            "abs" => {
                let v = args.first().ok_or_else(|| "abs expects 1 argument".to_owned())?;
                if let Some((z, d)) = v.as_complex_dim() {
                    Ok(Value::from_real_dim(z.abs(), d))
                } else if let Value::Matrix {
                    rows,
                    cols,
                    data,
                    dim,
                } = v
                {
                    if *rows == *cols && *rows > 1 {
                        // Mathcad `|M|` on a square matrix is `|det(M)|` (or determinant)
                        let mat = matrix_to_real_rows(*rows, *cols, data)?;
                        let d = self.backends.num.det(&mat)?;
                        let out_dim = dim
                            .pow_f64(*rows as f64)
                            .unwrap_or(Dimension::DIMENSIONLESS);
                        Ok(Value::from_real_dim(d.abs(), out_dim))
                    } else {
                        let norm = data.iter().map(|z| z.abs().powi(2)).sum::<f64>().sqrt();
                        Ok(Value::from_real_dim(norm, *dim))
                    }
                } else {
                    Err("abs expects numeric or vector argument".to_owned())
                }
            }
            "re" => unary_scalar(&args, |z, d| Ok(Value::from_real_dim(z.re, d))),
            "im" => unary_scalar(&args, |z, d| Ok(Value::from_real_dim(z.im, d))),
            "conj" => unary_scalar(&args, |z, d| Ok(Value::from_complex_dim(z.conj(), d))),
            "arg" => unary_dimless(&args, |z| Ok(Value::Real(z.arg()))),
            "angle" => {
                if args.len() == 2 {
                    let (x, xd) = args[0]
                        .as_real_si()
                        .ok_or_else(|| "angle(x, y) expects real arguments".to_owned())?;
                    let (y, yd) = args[1]
                        .as_real_si()
                        .ok_or_else(|| "angle(x, y) expects real arguments".to_owned())?;
                    let _ = unify_add_dim(Complex64::real(x), xd, Complex64::real(y), yd)?;
                    let mut a = y.atan2(x);
                    if a < 0.0 {
                        a += 2.0 * std::f64::consts::PI;
                    }
                    Ok(Value::Real(a))
                } else {
                    unary_dimless(&args, |z| Ok(Value::Real(z.arg())))
                }
            }
            "sin" => unary_dimless(&args, |z| Ok(Value::from_complex(z.sin()))),
            "cos" => unary_dimless(&args, |z| Ok(Value::from_complex(z.cos()))),
            "tan" => unary_dimless(&args, |z| Ok(Value::from_complex(z.tan()?))),
            "asin" | "arcsin" => unary_dimless_real(&args, |x| {
                if x.abs() <= 1.0 {
                    Ok(Value::Real(x.asin()))
                } else {
                    // Complex continuation: -i * ln(i*x + sqrt(1 - x^2))
                    let z = Complex64::real(x);
                    let iz = Complex64::new(0.0, 1.0).c_mul(z);
                    let sq = Complex64::ONE.c_sub(z.c_mul(z)).sqrt();
                    let ln_v = iz.c_add(sq).ln()?;
                    Ok(Value::from_complex(Complex64::new(0.0, -1.0).c_mul(ln_v)))
                }
            }),
            "acos" | "arccos" => unary_dimless_real(&args, |x| {
                if x.abs() <= 1.0 {
                    Ok(Value::Real(x.acos()))
                } else {
                    let z = Complex64::real(x);
                    let sq = z.c_mul(z).c_sub(Complex64::ONE).sqrt();
                    let ln_v = z.c_add(sq).ln()?;
                    Ok(Value::from_complex(Complex64::new(0.0, -1.0).c_mul(ln_v)))
                }
            }),
            "atan" | "arctan" => unary_dimless_real(&args, |x| Ok(Value::Real(x.atan()))),
            "atan2" => {
                if args.len() != 2 {
                    return Err("atan2 expects 2 arguments (y, x)".to_owned());
                }
                let (y, yd) = args[0]
                    .as_real_si()
                    .ok_or_else(|| "atan2 requires real arguments".to_owned())?;
                let (x, xd) = args[1]
                    .as_real_si()
                    .ok_or_else(|| "atan2 requires real arguments".to_owned())?;
                let _ = unify_add_dim(Complex64::real(y), yd, Complex64::real(x), xd)?;
                Ok(Value::Real(y.atan2(x)))
            }
            "sinh" => unary_dimless(&args, |z| Ok(Value::from_complex(z.sinh()))),
            "cosh" => unary_dimless(&args, |z| Ok(Value::from_complex(z.cosh()))),
            "tanh" => unary_dimless(&args, |z| Ok(Value::from_complex(z.tanh()?))),
            "asinh" => unary_dimless_real(&args, |x| Ok(Value::Real(x.asinh()))),
            "acosh" => unary_dimless_real(&args, |x| Ok(Value::Real(x.acosh()))),
            "atanh" => unary_dimless_real(&args, |x| Ok(Value::Real(x.atanh()))),
            "exp" => unary_dimless(&args, |z| Ok(Value::from_complex(z.exp()))),
            "ln" => unary_dimless(&args, |z| Ok(Value::from_complex(z.ln()?))),
            "log" | "log10" => {
                if args.len() == 2 {
                    let (z, d1) = args[0]
                        .as_complex_dim()
                        .ok_or_else(|| "log expects numeric argument".to_owned())?;
                    let (b, d2) = args[1]
                        .as_complex_dim()
                        .ok_or_else(|| "log base must be numeric".to_owned())?;
                    if !d1.is_dimensionless() || !d2.is_dimensionless() {
                        return Err("log arguments must be dimensionless".to_owned());
                    }
                    Ok(Value::from_complex(z.ln()?.c_div(b.ln()?)?))
                } else {
                    unary_dimless(&args, |z| {
                        Ok(Value::from_complex(
                            z.ln()?.c_div(Complex64::real(std::f64::consts::LN_10))?,
                        ))
                    })
                }
            }
            "log2" => unary_dimless(&args, |z| {
                Ok(Value::from_complex(
                    z.ln()?.c_div(Complex64::real(std::f64::consts::LN_2))?,
                ))
            }),
            "floor" => unary_scalar(&args, |z, d| Ok(Value::from_real_dim(z.re.floor(), d))),
            "ceil" => unary_scalar(&args, |z, d| Ok(Value::from_real_dim(z.re.ceil(), d))),
            "round" => {
                if args.len() == 2 {
                    let (z, d) = args[0]
                        .as_complex_dim()
                        .ok_or_else(|| "round expects numeric".to_owned())?;
                    let digits = args[1].as_real().unwrap_or(0.0).round() as i32;
                    let factor = 10.0_f64.powi(digits);
                    Ok(Value::from_real_dim((z.re * factor).round() / factor, d))
                } else {
                    unary_scalar(&args, |z, d| Ok(Value::from_real_dim(z.re.round(), d)))
                }
            }
            "sign" => unary_scalar(&args, |z, _| {
                let s = if z.re > 0.0 {
                    1.0
                } else if z.re < 0.0 {
                    -1.0
                } else {
                    0.0
                };
                Ok(Value::Real(s))
            }),
            "mod" => {
                if args.len() != 2 {
                    return Err("mod expects 2 arguments".to_owned());
                }
                let a = args[0].as_real().ok_or_else(|| "mod expects real".to_owned())?;
                let b = args[1].as_real().ok_or_else(|| "mod expects real".to_owned())?;
                if b == 0.0 {
                    return Err("mod by zero".to_owned());
                }
                Ok(Value::Real(a.rem_euclid(b)))
            }
            "factorial" => {
                let n = args
                    .first()
                    .and_then(Value::as_real)
                    .ok_or_else(|| "factorial expects real scalar".to_owned())?;
                if n < 0.0 || n.fract() != 0.0 || n > 170.0 {
                    return Err(format!("factorial out of range: {n}"));
                }
                let mut acc = 1.0_f64;
                for k in 2..=(n as u64) {
                    acc *= k as f64;
                }
                Ok(Value::Real(acc))
            }
            "erf" => unary_dimless_real(&args, |x| Ok(Value::Real(erf_approx(x)))),
            "erfc" => unary_dimless_real(&args, |x| Ok(Value::Real(1.0 - erf_approx(x)))),
            "gamma" => unary_dimless_real(&args, |x| Ok(Value::Real(gamma_lanczos(x)))),

            // Aggregations & statistics
            "min" => aggregate_vals(&args, |vals| vals.iter().copied().fold(f64::INFINITY, f64::min)),
            "max" => aggregate_vals(&args, |vals| vals.iter().copied().fold(f64::NEG_INFINITY, f64::max)),
            "sum" | "sum_vec" => aggregate_vals(&args, |vals| vals.iter().sum()),
            "prod" | "prod_vec" => {
                let (vals, dim) = collect_real_args(&args)?;
                let p: f64 = vals.iter().product();
                let out_dim = dim.pow_f64(vals.len() as f64).unwrap_or(Dimension::DIMENSIONLESS);
                Ok(Value::from_real_dim(p, out_dim))
            }
            "mean" => aggregate_vals(&args, |vals| vals.iter().sum::<f64>() / (vals.len() as f64)),
            "stdev" | "std" => {
                let is_sample = name.starts_with('S');
                let (vals, dim) = collect_real_args(&args)?;
                let n = vals.len();
                if is_sample && n < 2 {
                    return Err("Stdev requires at least 2 elements".to_owned());
                }
                let m = vals.iter().sum::<f64>() / (n as f64);
                let denom = if is_sample { (n - 1) as f64 } else { n as f64 };
                let var = vals.iter().map(|x| (x - m).powi(2)).sum::<f64>() / denom;
                Ok(Value::from_real_dim(var.sqrt(), dim))
            }

            // Ranges & Matrices & Linear Algebra
            "mrange" => {
                if args.len() < 2 {
                    return Err("mrange expects 2 or 3 arguments".to_owned());
                }
                let (s, sd) = args[0]
                    .as_real_si()
                    .ok_or_else(|| "mrange start must be real".to_owned())?;
                let (e, ed) = args[1]
                    .as_real_si()
                    .ok_or_else(|| "mrange end must be real".to_owned())?;
                let dim = unify_add_dim(Complex64::real(s), sd, Complex64::real(e), ed)?;
                let step = if args.len() >= 3 {
                    let (s2, _) = args[2]
                        .as_real_si()
                        .ok_or_else(|| "mrange 2nd step must be real".to_owned())?;
                    s2 - s
                } else if e >= s {
                    1.0
                } else {
                    -1.0
                };
                if step == 0.0 {
                    return Err("mrange step cannot be zero".to_owned());
                }
                let mut data = Vec::new();
                let mut cur = s;
                let eps = step.abs() * 1e-9;
                while (step > 0.0 && cur <= e + eps) || (step < 0.0 && cur >= e - eps) {
                    if data.len() >= MAX_RANGE_LEN {
                        return Err("mrange length limit exceeded".to_owned());
                    }
                    data.push(Complex64::real(cur));
                    cur += step;
                }
                Ok(Value::Matrix {
                    rows: data.len(),
                    cols: 1,
                    data,
                    dim,
                })
            }
            "matrix" => args
                .into_iter()
                .next()
                .ok_or_else(|| "matrix expects 1 list argument".to_owned()),
            "rows" => match args.first() {
                Some(Value::Matrix { rows, .. } | Value::Nested { rows, .. }) => {
                    Ok(Value::Real(*rows as f64))
                }
                Some(v) if v.as_complex_dim().is_some() => Ok(Value::Real(0.0)),
                _ => Err("rows expects a matrix or vector".to_owned()),
            },
            "cols" => match args.first() {
                Some(Value::Matrix { cols, .. } | Value::Nested { cols, .. }) => {
                    Ok(Value::Real(*cols as f64))
                }
                Some(v) if v.as_complex_dim().is_some() => Ok(Value::Real(0.0)),
                _ => Err("cols expects a matrix or vector".to_owned()),
            },
            "length" => match args.first() {
                Some(Value::Matrix { data, .. }) => Ok(Value::Real(data.len() as f64)),
                Some(Value::Nested { data, .. }) => Ok(Value::Real(data.len() as f64)),
                Some(Value::Str(s)) => Ok(Value::Real(s.chars().count() as f64)),
                _ => Err("length expects vector, matrix, or string".to_owned()),
            },
            "identity" | "eye" => {
                let n = args
                    .first()
                    .and_then(Value::as_real)
                    .ok_or_else(|| "identity expects integer size".to_owned())?
                    .round() as usize;
                let mut data = vec![Complex64::ZERO; n * n];
                for i in 0..n {
                    data[i * n + i] = Complex64::ONE;
                }
                Ok(Value::Matrix {
                    rows: n,
                    cols: n,
                    data,
                    dim: Dimension::DIMENSIONLESS,
                })
            }
            "zeros" | "ones" => {
                let r = args
                    .first()
                    .and_then(Value::as_real)
                    .ok_or_else(|| "zeros/ones expects dimensions".to_owned())?
                    .round() as usize;
                let c = args
                    .get(1)
                    .and_then(Value::as_real)
                    .map(|v| v.round() as usize)
                    .unwrap_or(1);
                let fill = if low == "ones" {
                    Complex64::ONE
                } else {
                    Complex64::ZERO
                };
                Ok(Value::Matrix {
                    rows: r,
                    cols: c,
                    data: vec![fill; r * c],
                    dim: Dimension::DIMENSIONLESS,
                })
            }
            "transpose" => {
                let Some(Value::Matrix {
                    rows,
                    cols,
                    data,
                    dim,
                }) = args.into_iter().next()
                else {
                    return Err("transpose expects a matrix".to_owned());
                };
                let mut out = vec![Complex64::ZERO; rows * cols];
                for r in 0..rows {
                    for c in 0..cols {
                        out[c * rows + r] = data[r * cols + c];
                    }
                }
                Ok(Value::Matrix {
                    rows: cols,
                    cols: rows,
                    data: out,
                    dim,
                })
            }
            "det" => {
                let first = args
                    .into_iter()
                    .next()
                    .ok_or_else(|| "det expects 1 argument".to_owned())?;
                if let Some((z, d)) = first.as_complex_dim() {
                    // Mathcad `|x|` vertical bars map to `<ml:determinant>` even for scalars
                    return Ok(Value::from_real_dim(z.abs(), d));
                }
                let Value::Matrix {
                    rows,
                    cols,
                    data,
                    dim,
                } = first
                else {
                    return Err("det expects a square matrix, vector, or scalar".to_owned());
                };
                if rows == 1 || cols == 1 {
                    // Mathcad `|v|` vertical bars on a 1D vector compute Euclidean 2-norm
                    let norm = data.iter().map(|z| z.abs().powi(2)).sum::<f64>().sqrt();
                    return Ok(Value::from_real_dim(norm, dim));
                }
                let mat = matrix_to_real_rows(rows, cols, &data)?;
                let d = self.backends.num.det(&mat)?;
                let out_dim = dim
                    .pow_f64(rows as f64)
                    .unwrap_or(Dimension::DIMENSIONLESS);
                Ok(Value::from_real_dim(d, out_dim))
            }
            "inv" => {
                let Some(Value::Matrix {
                    rows,
                    cols,
                    data,
                    dim,
                }) = args.into_iter().next()
                else {
                    return Err("inv expects a square matrix".to_owned());
                };
                let mat = matrix_to_real_rows(rows, cols, &data)?;
                let inv_m = self.backends.num.inv(&mat)?;
                let out_dim = dim.pow_f64(-1.0).unwrap_or(Dimension::DIMENSIONLESS);
                Ok(real_rows_to_matrix(&inv_m, out_dim))
            }
            "lsolve" => {
                if args.len() != 2 {
                    return Err("lsolve expects 2 arguments (A, b)".to_owned());
                }
                let (
                    Value::Matrix {
                        rows,
                        cols,
                        data: a_data,
                        dim: a_dim,
                    },
                    Value::Matrix {
                        data: b_data,
                        dim: b_dim,
                        ..
                    },
                ) = (&args[0], &args[1])
                else {
                    return Err("lsolve expects (Matrix A, Vector b)".to_owned());
                };
                if b_data.len() != *rows {
                    return Err(format!(
                        "Dimension mismatch in lsolve: matrix is {rows}x{cols}, rhs length is {}",
                        b_data.len()
                    ));
                }
                let solved = solve_linear_system_verified(*rows, *cols, a_data, b_data)?;
                let out_dim = b_dim.div_dim(*a_dim);
                Ok(Value::Matrix {
                    rows: solved.len(),
                    cols: 1,
                    data: solved,
                    dim: out_dim,
                })
            }
            "matcol" | "matrow" => {
                if args.len() != 2 {
                    return Err(format!("{low} expects (M, index)"));
                }
                let Value::Matrix {
                    rows,
                    cols,
                    data,
                    dim,
                } = &args[0]
                else {
                    return Err(format!("{low} expects matrix as 1st argument"));
                };
                let raw_i = args[1]
                    .as_real()
                    .ok_or_else(|| format!("{low} index must be integer"))?;
                let idx = (raw_i.round() as i64) - (self.origin as i64);
                if low == "matcol" {
                    if idx < 0 || (idx as usize) >= *cols {
                        return Err(format!("matcol index {raw_i} out of bounds"));
                    }
                    let c = idx as usize;
                    let col: Vec<Complex64> = (0..*rows).map(|r| data[r * (*cols) + c]).collect();
                    Ok(Value::Matrix {
                        rows: *rows,
                        cols: 1,
                        data: col,
                        dim: *dim,
                    })
                } else {
                    if idx < 0 || (idx as usize) >= *rows {
                        return Err(format!("matrow index {raw_i} out of bounds"));
                    }
                    let r = idx as usize;
                    let row = data[r * (*cols)..(r + 1) * (*cols)].to_vec();
                    Ok(Value::Matrix {
                        rows: 1,
                        cols: *cols,
                        data: row,
                        dim: *dim,
                    })
                }
            }
            "cross" => {
                if args.len() != 2 {
                    return Err("cross expects two 3D vectors".to_owned());
                }
                let (Value::Matrix { data: a, dim: da, .. }, Value::Matrix { data: b, dim: db, .. }) =
                    (&args[0], &args[1])
                else {
                    return Err("cross expects two 3D vectors".to_owned());
                };
                if a.len() != 3 || b.len() != 3 {
                    return Err("cross requires vectors of length 3".to_owned());
                }
                let c0 = a[1].c_mul(b[2]).c_sub(a[2].c_mul(b[1]));
                let c1 = a[2].c_mul(b[0]).c_sub(a[0].c_mul(b[2]));
                let c2 = a[0].c_mul(b[1]).c_sub(a[1].c_mul(b[0]));
                Ok(Value::Matrix {
                    rows: 3,
                    cols: 1,
                    data: vec![c0, c1, c2],
                    dim: da.mul_dim(*db),
                })
            }
            "linterp" => {
                if args.len() != 3 {
                    return Err("linterp expects (vx, vy, x)".to_owned());
                }
                let (Value::Matrix { data: vx, .. }, Value::Matrix { data: vy, dim: ydim, .. }) =
                    (&args[0], &args[1])
                else {
                    return Err("linterp expects vectors vx, vy".to_owned());
                };
                let (xq, _) = args[2]
                    .as_real_si()
                    .ok_or_else(|| "linterp query x must be real".to_owned())?;
                if vx.len() != vy.len() || vx.len() < 2 {
                    return Err("linterp requires equal-length vectors of len >= 2".to_owned());
                }
                let xs: Vec<f64> = vx.iter().map(|z| z.re).collect();
                let ys: Vec<f64> = vy.iter().map(|z| z.re).collect();
                let mut i = 0_usize;
                while i + 2 < xs.len() && xq > xs[i + 1] {
                    i += 1;
                }
                let dx = xs[i + 1] - xs[i];
                if dx == 0.0 {
                    return Ok(Value::from_real_dim(ys[i], *ydim));
                }
                let y = ys[i] + (ys[i + 1] - ys[i]) * (xq - xs[i]) / dx;
                Ok(Value::from_real_dim(y, *ydim))
            }

            // IAPWS-IF97 Water / Steam with phase branch preservation
            "if97_psat" => {
                let (t_k, _) = args
                    .first()
                    .and_then(Value::as_real_si)
                    .ok_or_else(|| "if97_psat expects temperature T [K]".to_owned())?;
                let p_mpa = psat_mpa(t_k)?;
                Ok(Value::Real(p_mpa))
            }
            "if97_tsat" => {
                let (p_val, p_dim) = args
                    .first()
                    .and_then(Value::as_real_si)
                    .ok_or_else(|| "if97_tsat expects pressure p [MPa or Pa]".to_owned())?;
                let p_mpa = if p_dim.is_dimensionless() {
                    p_val
                } else {
                    p_val * 1e-6
                };
                let t = tsat_k(p_mpa)?;
                Ok(Value::Real(t))
            }
            "if97_h" | "if97_htp" | "if97_s" | "if97_stp" | "if97_v" | "if97_vtp"
            | "if97_rho" | "if97_rhotp" | "if97_cp" | "if97_cptp" | "if97_w" | "if97_phase" => {
                if args.len() < 2 {
                    return Err(format!("{low} expects (T [K], p [MPa][, branch])"));
                }
                let (t_k, _) = args[0]
                    .as_real_si()
                    .ok_or_else(|| format!("{low}: T must be real [K]"))?;
                let (p_raw, p_dim) = args[1]
                    .as_real_si()
                    .ok_or_else(|| format!("{low}: p must be real"))?;
                let p_mpa = if p_dim.is_dimensionless() {
                    p_raw
                } else {
                    p_raw * 1e-6
                };
                let branch = match args.get(2) {
                    Some(Value::Str(s)) => Some(s.as_str()),
                    _ => None,
                };
                let st = water_tp(t_k, p_mpa, branch)?;
                match low.as_str() {
                    "if97_h" | "if97_htp" => Ok(Value::Real(st.h)),
                    "if97_s" | "if97_stp" => Ok(Value::Real(st.s)),
                    "if97_v" | "if97_vtp" => Ok(Value::Real(st.v)),
                    "if97_rho" | "if97_rhotp" => Ok(Value::Real(st.rho)),
                    "if97_cp" | "if97_cptp" => Ok(Value::Real(st.cp)),
                    "if97_w" => Ok(Value::Real(st.w)),
                    "if97_phase" => Ok(Value::Str(st.phase_branch.as_str().to_owned())),
                    _ => unreachable!(),
                }
            }
            "if97_px_h" | "if97_px_phase" => {
                if args.len() != 2 {
                    return Err(format!("{low} expects (p_MPa, quality_x)"));
                }
                let (p_raw, p_dim) = args[0]
                    .as_real_si()
                    .ok_or_else(|| "p must be real".to_owned())?;
                let p_mpa = if p_dim.is_dimensionless() {
                    p_raw
                } else {
                    p_raw * 1e-6
                };
                let x = args[1]
                    .as_real()
                    .ok_or_else(|| "quality x must be dimensionless real in [0, 1]".to_owned())?;
                let st = water_px(p_mpa, x)?;
                if low == "if97_px_h" {
                    Ok(Value::Real(st.h))
                } else {
                    Ok(Value::Str(st.phase_branch.as_str().to_owned()))
                }
            }
            "propssi" => eval_props_si(&args),

            // Direct native Rust openmath-excel formula bridge
            "excel_eval" => {
                let Some(Value::Str(payload_json)) = args.first() else {
                    return Err("excel_eval expects a JSON workbook payload string".to_owned());
                };
                let out_json = openmath_excel::json_api::evaluate_workbook_json(payload_json)
                    .map_err(|e| format!("openmath-excel error: {e}"))?;
                Ok(Value::Str(out_json))
            }

            // Direct native Rust openmath-fem sparse 2D/3D static & modal bridge
            "fem_static_2d" => {
                let Some(Value::Str(payload_json)) = args.first() else {
                    return Err("fem_static_2d expects a JSON mesh payload string".to_owned());
                };
                let out_json = openmath_fem::json_api::solve_static_2d_json(payload_json)
                    .map_err(|e| format!("openmath-fem error: {e}"))?;
                Ok(Value::Str(out_json))
            }
            "fem_static_3d" => {
                let Some(Value::Str(payload_json)) = args.first() else {
                    return Err("fem_static_3d expects a JSON 3D mesh payload string".to_owned());
                };
                let out_json = openmath_fem::json_api::solve_static_3d_json(payload_json)
                    .map_err(|e| format!("openmath-fem error: {e}"))?;
                Ok(Value::Str(out_json))
            }
            "fem_modal" => {
                let Some(Value::Str(payload_json)) = args.first() else {
                    return Err("fem_modal expects a JSON modal payload string".to_owned());
                };
                let out_json = openmath_fem::json_api::solve_modal_json(payload_json)
                    .map_err(|e| format!("openmath-fem error: {e}"))?;
                Ok(Value::Str(out_json))
            }

            // Built-in structural / engineering helpers used in examples
            "num2str" => {
                let v = args.first().ok_or_else(|| "num2str expects 1 argument".to_owned())?;
                Ok(Value::Str(v.format_display(1.0, 0.0, self.precision)))
            }
            "concat" => {
                let mut s = String::new();
                for a in args {
                    match a {
                        Value::Str(t) => s.push_str(&t),
                        other => s.push_str(&other.format_display(1.0, 0.0, self.precision)),
                    }
                }
                Ok(Value::Str(s))
            }

            _ => {
                if let Some(res) =
                    crate::engine::builtins::eval_extended_builtin(self, name, &low, args)
                {
                    res
                } else {
                    Err(format!("Unknown function '{name}'"))
                }
            }
        }
    }

    pub(crate) fn value_to_eval_result(&self, val: &Value, target_unit: &str) -> EvalResult {
        if let Value::Error(err) = val {
            return EvalResult {
                ok: false,
                error: Some(err.clone()),
                display_value: format!("Error: {err}"),
                ..Default::default()
            };
        }
        let val_dim = val.dim();
        let trimmed_target = target_unit.trim();
        let (scale, offset, out_unit) = if !trimmed_target.is_empty() {
            match self.backends.units.parse_unit(trimmed_target) {
                Ok(spec) if spec.dim == val_dim => {
                    (spec.scale, spec.offset, trimmed_target.to_owned())
                }
                Ok(spec) => {
                    return EvalResult {
                        ok: false,
                        error: Some(format!(
                            "Incompatible result_unit '{trimmed_target}': dimension mismatch (value is '{}', target is '{}')",
                            val_dim.canonical_si_label(),
                            spec.dim.canonical_si_label()
                        )),
                        ..Default::default()
                    };
                }
                Err(e) => {
                    return EvalResult {
                        ok: false,
                        error: Some(e),
                        ..Default::default()
                    };
                }
            }
        } else if !val_dim.is_dimensionless() {
            (1.0, 0.0, val_dim.canonical_si_label())
        } else {
            (1.0, 0.0, String::new())
        };

        let json_val = val.to_json_with_scale(scale, offset);
        let display = val.format_display(scale, offset, self.precision);
        EvalResult {
            ok: true,
            value: Some(json_val.clone()),
            raw_value: Some(json_val),
            display_value: display,
            unit: out_unit,
            ..Default::default()
        }
    }
}

fn eval_props_si(args: &[Value]) -> Result<Value, String> {
    if args.len() != 6 {
        return Err("PropsSI expects 6 arguments (output, name1, val1, name2, val2, fluid)".to_owned());
    }
    let Value::Str(out_k) = &args[0] else {
        return Err("PropsSI output key must be string".to_owned());
    };
    let Value::Str(k1) = &args[1] else {
        return Err("PropsSI input1 key must be string".to_owned());
    };
    let (v1, _) = args[2]
        .as_real_si()
        .ok_or_else(|| "PropsSI input1 value must be real".to_owned())?;
    let Value::Str(k2) = &args[3] else {
        return Err("PropsSI input2 key must be string".to_owned());
    };
    let (v2, _) = args[4]
        .as_real_si()
        .ok_or_else(|| "PropsSI input2 value must be real".to_owned())?;
    let Value::Str(fluid) = &args[5] else {
        return Err("PropsSI fluid must be string".to_owned());
    };
    let f = fluid.trim().to_ascii_lowercase();
    if !matches!(f.as_str(), "water" | "steam" | "h2o") {
        return Err(format!("Unsupported PropsSI fluid '{fluid}' (supported: Water/Steam)"));
    }

    // Parse (T [K], P [Pa]), (P [Pa], Q), (T [K], Q), or (T [K], D [kg/m^3]) pairs
    let st = match (k1.as_str(), k2.as_str()) {
        ("T", "P") => water_tp(v1, v2 * 1e-6, None)?,
        ("P", "T") => water_tp(v2, v1 * 1e-6, None)?,
        ("P", "Q") => water_px(v1 * 1e-6, v2)?,
        ("Q", "P") => water_px(v2 * 1e-6, v1)?,
        ("T", "Q") => water_tq(v1, v2)?,
        ("Q", "T") => water_tq(v2, v1)?,
        ("T", "D") => water_td(v1, v2)?,
        ("D", "T") => water_td(v2, v1)?,
        _ => return Err(format!("Unsupported PropsSI input pair ({k1}, {k2})")),
    };

    // CoolProp SI units: H [J/kg], S [J/(kg*K)], C [J/(kg*K)], D [kg/m^3], T [K], P [Pa], A [m/s]
    match out_k.as_str() {
        "H" | "Hmass" => Ok(Value::Real(st.h * 1000.0)),
        "S" | "Smass" => Ok(Value::Real(st.s * 1000.0)),
        "C" | "Cpmass" => {
            if !st.cp.is_finite() {
                return Err(
                    "Single-phase isobaric heat capacity Cp is undefined inside the two-phase dome"
                        .to_owned(),
                );
            }
            Ok(Value::Real(st.cp * 1000.0))
        }
        "D" | "Dmass" => Ok(Value::Real(st.rho)),
        "T" => Ok(Value::Real(st.t_k)),
        "P" => Ok(Value::Real(st.p_mpa * 1e6)),
        "A" => {
            if !st.w.is_finite() {
                return Err("Speed of sound is undefined inside the two-phase dome".to_owned());
            }
            Ok(Value::Real(st.w))
        }
        "Phase" => Ok(Value::Str(st.phase_branch.as_str().to_owned())),
        _ => Err(format!("Unsupported PropsSI output '{out_k}'")),
    }
}

pub(crate) fn unify_add_dim(
    lc: Complex64,
    ld: Dimension,
    rc: Complex64,
    rd: Dimension,
) -> Result<Dimension, String> {
    if ld == rd {
        return Ok(ld);
    }
    // Mathcad zero-absorption: `0 + 5 m` == `5 m`
    if lc == Complex64::ZERO && ld.is_dimensionless() {
        return Ok(rd);
    }
    if rc == Complex64::ZERO && rd.is_dimensionless() {
        return Ok(ld);
    }
    Err(format!(
        "Dimensionality mismatch: '{}' vs '{}'",
        ld.canonical_si_label(),
        rd.canonical_si_label()
    ))
}

pub(crate) fn unary_scalar(
    args: &[Value],
    f: impl FnOnce(Complex64, Dimension) -> Result<Value, String>,
) -> Result<Value, String> {
    let v = args.first().ok_or_else(|| "Missing argument".to_owned())?;
    let (z, d) = v
        .as_complex_dim()
        .ok_or_else(|| "Function expects scalar numeric argument".to_owned())?;
    f(z, d)
}

pub(crate) fn unary_dimless(
    args: &[Value],
    f: impl FnOnce(Complex64) -> Result<Value, String>,
) -> Result<Value, String> {
    let v = args.first().ok_or_else(|| "Missing argument".to_owned())?;
    let (z, d) = v
        .as_complex_dim()
        .ok_or_else(|| "Function expects scalar numeric argument".to_owned())?;
    if !d.is_dimensionless() {
        return Err(format!(
            "Function requires dimensionless argument, got '{}'",
            d.canonical_si_label()
        ));
    }
    f(z)
}

pub(crate) fn unary_dimless_real(
    args: &[Value],
    f: impl FnOnce(f64) -> Result<Value, String>,
) -> Result<Value, String> {
    unary_dimless(args, |z| {
        if !z.is_pure_real() {
            return Err("Function requires a real argument".to_owned());
        }
        f(z.re)
    })
}

pub(crate) fn collect_real_args(args: &[Value]) -> Result<(Vec<f64>, Dimension), String> {
    let mut out = Vec::new();
    let mut dim = Dimension::DIMENSIONLESS;
    let mut has_dim = false;
    for a in args {
        match a {
            Value::Matrix {
                data, dim: mdim, ..
            } => {
                if !has_dim {
                    dim = *mdim;
                    has_dim = true;
                } else if dim != *mdim {
                    return Err("Incompatible dimensions in aggregate call".to_owned());
                }
                for z in data {
                    if !z.is_pure_real() {
                        return Err("Aggregate requires real values".to_owned());
                    }
                    out.push(z.re);
                }
            }
            other => {
                let (v, d) = other
                    .as_real_si()
                    .ok_or_else(|| "Aggregate requires real values".to_owned())?;
                if !has_dim {
                    dim = d;
                    has_dim = true;
                } else {
                    dim = unify_add_dim(Complex64::real(1.0), dim, Complex64::real(v), d)?;
                }
                out.push(v);
            }
        }
    }
    if out.is_empty() {
        return Err("Aggregate requires at least 1 value".to_owned());
    }
    Ok((out, dim))
}

fn aggregate_vals(args: &[Value], f: impl FnOnce(&[f64]) -> f64) -> Result<Value, String> {
    let (vals, dim) = collect_real_args(args)?;
    Ok(Value::from_real_dim(f(&vals), dim))
}

pub(crate) fn matrix_to_real_rows(rows: usize, cols: usize, data: &[Complex64]) -> Result<Vec<Vec<f64>>, String> {
    let mut mat = vec![vec![0.0; cols]; rows];
    for r in 0..rows {
        for c in 0..cols {
            let z = data[r * cols + c];
            if !z.is_pure_real() {
                return Err("Matrix operation requires real entries".to_owned());
            }
            mat[r][c] = z.re;
        }
    }
    Ok(mat)
}

pub(crate) fn real_rows_to_matrix(rows: &[Vec<f64>], dim: Dimension) -> Value {
    let r = rows.len();
    let c = rows.first().map_or(0, Vec::len);
    let mut data = Vec::with_capacity(r * c);
    for row in rows {
        for &v in row {
            data.push(Complex64::real(v));
        }
    }
    Value::Matrix {
        rows: r,
        cols: c,
        data,
        dim,
    }
}

fn erf_approx(x: f64) -> f64 {
    // Abramowitz & Stegun 7.1.26 (max error 1.5e-7)
    let sign = if x < 0.0 { -1.0 } else { 1.0 };
    let ax = x.abs();
    let t = 1.0 / (1.0 + 0.3275911 * ax);
    let poly = ((((1.061405429 * t - 1.453152027) * t + 1.421413741) * t - 0.284496736) * t
        + 0.254829592)
        * t;
    sign * (1.0 - poly * (-ax * ax).exp())
}

fn gamma_lanczos(z: f64) -> f64 {
    const P: [f64; 9] = [
        0.999_999_999_999_809_9,
        676.5203681218851,
        -1259.1392167224028,
        771.323_428_777_653_1,
        -176.615_029_162_140_6,
        12.507343278686905,
        -0.13857109526572012,
        9.984_369_578_019_572e-6,
        1.5056327351493116e-7,
    ];
    if z < 0.5 {
        return std::f64::consts::PI / ((std::f64::consts::PI * z).sin() * gamma_lanczos(1.0 - z));
    }
    let z = z - 1.0;
    let mut x = P[0];
    for (i, &p) in P.iter().enumerate().skip(1) {
        x += p / (z + i as f64);
    }
    let t = z + 7.5;
    (2.0 * std::f64::consts::PI).sqrt() * t.powf(z + 0.5) * (-t).exp() * x
}

/// Evaluate a single worksheet region inside `ctx` and return its `EvalResult`.
pub fn evaluate_region_in_ctx(region: &Region, ctx: &mut EvalContext<'_>) -> Option<EvalResult> {
    match region.kind.as_str() {
        "math" => Some(eval_math_region(region, ctx)),
        "program" => Some(eval_program_region(region, ctx)),
        "solve" => Some(execute_solve_block(region, ctx)),
        "plot" => Some(evaluate_plot_region(region, ctx)),
        "table" => Some(eval_table_or_excel_region(region, ctx)),
        "control" => Some(eval_control_region(region, ctx)),
        _ => None,
    }
}

fn eval_math_region(region: &Region, ctx: &mut EvalContext<'_>) -> EvalResult {
    let expr_str = region.expression.trim();
    if expr_str.is_empty() {
        return EvalResult::default();
    }
    match parse_statement(expr_str) {
        Err(err) => EvalResult {
            ok: false,
            error: Some(err.clone()),
            display_value: format!("Error: {err}"),
            ..Default::default()
        },
        Ok(Stmt::DefineVar { name, value }) => {
            let is_range_expr = matches!(&value, Expr::Range { .. })
                || matches!(&value, Expr::Call { name: cn, .. } if cn.eq_ignore_ascii_case("mrange"));
            match ctx.eval_expr(&value) {
                Ok(val) => {
                    let cname = canonicalize_identifier(&name);
                    if cname == "ORIGIN"
                        && let Some(o) = val.as_real()
                    {
                        ctx.origin = o.round() as i32;
                    }
                    if is_range_expr
                        && let Value::Matrix {
                            ref data, dim, ..
                        } = val
                    {
                        let rvals: Vec<Value> = data
                            .iter()
                            .map(|&z| Value::from_complex_dim(z, dim))
                            .collect();
                        ctx.range_vars.insert(cname.clone(), rvals);
                    } else {
                        ctx.range_vars.remove(&cname);
                    }
                    ctx.vars.insert(cname, val.clone());
                    if let Some(alias) = &region.alias
                        && !alias.trim().is_empty()
                    {
                        ctx.vars
                            .insert(canonicalize_identifier(alias), val.clone());
                    }
                    ctx.value_to_eval_result(&val, &region.result_unit)
                }
                Err(err) => EvalResult {
                    ok: false,
                    error: Some(err.clone()),
                    display_value: format!("Error: {err}"),
                    ..Default::default()
                },
            }
        }
        Ok(Stmt::DefineFn { name, params, body }) => {
            let cname = canonicalize_identifier(&name);
            let cparams: Vec<String> = params.into_iter().map(|p| canonicalize_identifier(&p)).collect();
            let sig = format!("{cname}({})", cparams.join(", "));
            ctx.funcs.insert(
                cname,
                UserFn::Expr {
                    params: cparams,
                    body,
                },
            );
            EvalResult {
                ok: true,
                value: Some(JsonValue::String(sig.clone())),
                raw_value: Some(JsonValue::String(sig.clone())),
                display_value: sig,
                ..Default::default()
            }
        }
        Ok(Stmt::DefineIndex {
            name,
            indices,
            value,
        }) => match eval_define_index(&name, &indices, &value, ctx) {
            Ok(val) => ctx.value_to_eval_result(&val, &region.result_unit),
            Err(err) => EvalResult {
                ok: false,
                error: Some(err.clone()),
                display_value: format!("Error: {err}"),
                ..Default::default()
            },
        },
        Ok(Stmt::DefineMatrixDestruct { targets, value }) => match ctx.eval_expr(&value) {
            Ok(val) => match apply_matrix_destruct(&targets, &val, ctx) {
                Ok(()) => ctx.value_to_eval_result(&val, &region.result_unit),
                Err(err) => EvalResult {
                    ok: false,
                    error: Some(err.clone()),
                    display_value: format!("Error: {err}"),
                    ..Default::default()
                },
            },
            Err(err) => EvalResult {
                ok: false,
                error: Some(err.clone()),
                display_value: format!("Error: {err}"),
                ..Default::default()
            },
        },
        Ok(Stmt::Eval(expr)) => match ctx.eval_expr(&expr) {
            Ok(val) => {
                if let Some(alias) = &region.alias
                    && !alias.trim().is_empty()
                {
                    ctx.vars
                        .insert(canonicalize_identifier(alias), val.clone());
                }
                ctx.value_to_eval_result(&val, &region.result_unit)
            }
            Err(err) => EvalResult {
                ok: false,
                error: Some(err.clone()),
                display_value: format!("Error: {err}"),
                ..Default::default()
            },
        },
        Ok(Stmt::Symbolic { expr, .. }) => {
            let sym = ctx
                .backends
                .cas
                .simplify(expr_str)
                .unwrap_or_else(|_| expr_str.to_owned());
            let mut res = match ctx.eval_expr(&expr) {
                Ok(v) => ctx.value_to_eval_result(&v, &region.result_unit),
                Err(_) => EvalResult {
                    ok: true,
                    display_value: sym.clone(),
                    ..Default::default()
                },
            };
            res.symbolic_latex = sym;
            res
        }
    }
}

fn apply_matrix_destruct(
    targets: &[Vec<String>],
    val: &Value,
    ctx: &mut EvalContext<'_>,
) -> Result<(), String> {
    let Value::Matrix {
        rows,
        cols,
        data,
        dim,
    } = val
    else {
        return Err("Matrix destructuring assignment requires a vector or matrix RHS".to_owned());
    };
    let t_rows = targets.len();
    let t_cols = targets.first().map_or(0, Vec::len);
    if *rows == t_rows && *cols == t_cols {
        for (r, trow) in targets.iter().enumerate() {
            for (c, name) in trow.iter().enumerate() {
                let cname = canonicalize_identifier(name);
                ctx.range_vars.remove(&cname);
                ctx.vars
                    .insert(cname, Value::from_complex_dim(data[r * (*cols) + c], *dim));
            }
        }
        return Ok(());
    }
    // Allow 1D vector destructuring regardless of row/col orientation
    let flat_targets: Vec<&String> = targets.iter().flatten().collect();
    if (*rows == 1 || *cols == 1) && flat_targets.len() == data.len() {
        for (i, name) in flat_targets.iter().enumerate() {
            let cname = canonicalize_identifier(name);
            ctx.range_vars.remove(&cname);
            ctx.vars
                .insert(cname, Value::from_complex_dim(data[i], *dim));
        }
        return Ok(());
    }
    Err(format!(
        "Matrix destructuring shape mismatch: LHS is {t_rows}x{t_cols}, RHS is {rows}x{cols}"
    ))
}

/// Complex & rectangular linear system solver with unconditional per-row residual verification
/// at ALL matrix sizes (17x17+, 100x100+, real & complex).
fn solve_linear_system_verified(
    rows: usize,
    cols: usize,
    a_data: &[Complex64],
    b_data: &[Complex64],
) -> Result<Vec<Complex64>, String> {
    if rows == 0 || cols == 0 {
        return Err("lsolve received empty matrix".to_owned());
    }
    if rows < cols {
        return Err(format!(
            "Underdetermined linear system in lsolve ({rows}x{cols})"
        ));
    }
    let x = if rows == cols {
        complex_lu_solve(rows, a_data, b_data)?
    } else {
        // Overdetermined system: solve normal equations (A^H * A) x = A^H * b, then strictly verify every row
        let mut ata = vec![Complex64::ZERO; cols * cols];
        let mut atb = vec![Complex64::ZERO; cols];
        for i in 0..rows {
            for c1 in 0..cols {
                let ah = a_data[i * cols + c1].conj();
                atb[c1] = atb[c1].c_add(ah.c_mul(b_data[i]));
                for c2 in 0..cols {
                    ata[c1 * cols + c2] =
                        ata[c1 * cols + c2].c_add(ah.c_mul(a_data[i * cols + c2]));
                }
            }
        }
        complex_lu_solve(cols, &ata, &atb)?
    };

    // Unconditional per-row residual verification (scales strictly by row i, NEVER by global ||x|| or ||b||)
    for i in 0..rows {
        let mut ax = Complex64::ZERO;
        let mut row_scale = b_data[i].abs();
        for j in 0..cols {
            let term = a_data[i * cols + j].c_mul(x[j]);
            ax = ax.c_add(term);
            row_scale = row_scale.max(term.abs());
        }
        let diff = b_data[i].c_sub(ax).abs();
        if !diff.is_finite() {
            return Err("lsolve produced non-finite solution".to_owned());
        }
        let tol = if row_scale > 1e-12 {
            1e-7 * row_scale
        } else {
            1e-12
        };
        if diff > tol {
            return Err(format!(
                "lsolve system is inconsistent (row {i} residual={diff:.3e}, row_scale={row_scale:.3e})"
            ));
        }
    }
    Ok(x)
}

fn complex_lu_solve(
    n: usize,
    a_flat: &[Complex64],
    b: &[Complex64],
) -> Result<Vec<Complex64>, String> {
    let mut lu = a_flat.to_vec();
    let mut piv: Vec<usize> = (0..n).collect();
    let mat_scale = lu.iter().map(|z| z.abs()).fold(0.0_f64, f64::max);
    if !mat_scale.is_finite() || mat_scale == 0.0 {
        return Err("Matrix is singular (all-zero)".to_owned());
    }
    let piv_tol = 1e-14 * mat_scale;

    for k in 0..n {
        let mut max_row = k;
        let mut max_val = lu[k * n + k].abs();
        for i in (k + 1)..n {
            let v = lu[i * n + k].abs();
            if v > max_val {
                max_val = v;
                max_row = i;
            }
        }
        if !max_val.is_finite() || max_val <= piv_tol {
            return Err("Matrix is singular or rank-deficient in lsolve".to_owned());
        }
        if max_row != k {
            for j in 0..n {
                lu.swap(k * n + j, max_row * n + j);
            }
            piv.swap(k, max_row);
        }
        let pivot = lu[k * n + k];
        for i in (k + 1)..n {
            let factor = lu[i * n + k].c_div(pivot)?;
            lu[i * n + k] = factor;
            for j in (k + 1)..n {
                let upd = factor.c_mul(lu[k * n + j]);
                lu[i * n + j] = lu[i * n + j].c_sub(upd);
            }
        }
    }

    let solve_with_lu = |rhs: &[Complex64]| -> Result<Vec<Complex64>, String> {
        let mut y = vec![Complex64::ZERO; n];
        for i in 0..n {
            let mut sum = rhs[piv[i]];
            for j in 0..i {
                sum = sum.c_sub(lu[i * n + j].c_mul(y[j]));
            }
            y[i] = sum;
        }
        let mut x = vec![Complex64::ZERO; n];
        for i in (0..n).rev() {
            let mut sum = y[i];
            for j in (i + 1)..n {
                sum = sum.c_sub(lu[i * n + j].c_mul(x[j]));
            }
            x[i] = sum.c_div(lu[i * n + i])?;
        }
        Ok(x)
    };

    let mut x = solve_with_lu(b)?;
    // One step of iterative refinement
    let mut r = vec![Complex64::ZERO; n];
    for i in 0..n {
        let mut ax = Complex64::ZERO;
        for j in 0..n {
            ax = ax.c_add(a_flat[i * n + j].c_mul(x[j]));
        }
        r[i] = b[i].c_sub(ax);
    }
    if let Ok(dx) = solve_with_lu(&r)
        && dx.iter().all(|z| z.is_finite())
    {
        for i in 0..n {
            x[i] = x[i].c_add(dx[i]);
        }
    }
    Ok(x)
}

fn collect_range_vars_ordered(expr: &Expr, range_vars: &BTreeMap<String, Vec<Value>>, out: &mut Vec<String>) {
    let mut refs = BTreeSet::new();
    let empty = BTreeSet::new();
    expr.collect_refs(&empty, &mut refs);
    for sym in refs {
        if range_vars.contains_key(&sym) && !out.contains(&sym) {
            out.push(sym);
        }
    }
}

fn assign_single_index_in_place(
    cname: &str,
    idx_exprs: &[Expr],
    val_expr: &Expr,
    ctx: &mut EvalContext<'_>,
) -> Result<(), String> {
    let rhs = ctx.eval_expr(val_expr)?;
    let mut idxs = Vec::with_capacity(idx_exprs.len());
    for ie in idx_exprs {
        let raw_i = ctx
            .eval_expr(ie)?
            .as_real()
            .ok_or_else(|| "Index must be real integer".to_owned())?;
        let z = (raw_i.round() as i64) - (ctx.origin as i64);
        if z < 0 {
            return Err(format!("Index {raw_i} below ORIGIN {}", ctx.origin));
        }
        idxs.push(z as usize);
    }
    let (r, c) = match idxs.as_slice() {
        [i] => (*i, 0_usize),
        [i, j] => (*i, *j),
        _ => return Err("Only 1D/2D indexed assignment is supported".to_owned()),
    };

    // Nested / string / matrix-element array path
    let rhs_is_scalar = rhs.as_complex_dim().is_some();
    let existing_is_nested = matches!(ctx.vars.get(cname), Some(Value::Nested { .. }));
    if !rhs_is_scalar || existing_is_nested {
        // Promote existing numeric Matrix to Nested if needed
        if let Some(Value::Matrix {
            rows,
            cols,
            data,
            dim,
        }) = ctx.vars.get(cname).cloned()
        {
            let promoted: Vec<Value> = data
                .into_iter()
                .map(|z| Value::from_complex_dim(z, dim))
                .collect();
            ctx.vars.insert(
                cname.to_owned(),
                Value::Nested {
                    rows,
                    cols,
                    data: promoted,
                },
            );
        }
        if !matches!(ctx.vars.get(cname), Some(Value::Nested { .. })) {
            let init_rows = r + 1;
            let init_cols = c + 1;
            let mut data = vec![Value::Real(0.0); init_rows * init_cols];
            data[r * init_cols + c] = rhs;
            ctx.vars.insert(
                cname.to_owned(),
                Value::Nested {
                    rows: init_rows,
                    cols: init_cols,
                    data,
                },
            );
            return Ok(());
        }
        if let Some(Value::Nested { rows, cols, data }) = ctx.vars.get_mut(cname) {
            let new_rows = (*rows).max(r + 1);
            let new_cols = (*cols).max(c + 1);
            if new_cols == *cols {
                if new_rows > *rows {
                    data.resize(new_rows * (*cols), Value::Real(0.0));
                    *rows = new_rows;
                }
            } else {
                let mut resized = vec![Value::Real(0.0); new_rows * new_cols];
                for ri in 0..*rows {
                    for ci in 0..*cols {
                        resized[ri * new_cols + ci] = data[ri * (*cols) + ci].clone();
                    }
                }
                *rows = new_rows;
                *cols = new_cols;
                *data = resized;
            }
            data[r * (*cols) + c] = rhs;
        }
        return Ok(());
    }

    let (rc, rdim) = rhs.as_complex_dim().expect("verified numeric");
    if !matches!(ctx.vars.get(cname), Some(Value::Matrix { .. })) {
        let init_rows = r + 1;
        let init_cols = c + 1;
        if init_rows.saturating_mul(init_cols) > MAX_RANGE_LEN * 4 {
            return Err("Indexed matrix size exceeds safety limit".to_owned());
        }
        let mut data = vec![Complex64::ZERO; init_rows * init_cols];
        data[r * init_cols + c] = rc;
        ctx.vars.insert(
            cname.to_owned(),
            Value::Matrix {
                rows: init_rows,
                cols: init_cols,
                data,
                dim: rdim,
            },
        );
        return Ok(());
    }

    if let Some(Value::Matrix {
        rows,
        cols,
        data,
        dim,
    }) = ctx.vars.get_mut(cname)
    {
        let new_rows = (*rows).max(r + 1);
        let new_cols = (*cols).max(c + 1);
        if new_rows.saturating_mul(new_cols) > MAX_RANGE_LEN * 4 {
            return Err("Indexed matrix size exceeds safety limit".to_owned());
        }
        if new_cols == *cols {
            // Fast O(1)-amortized in-place resize when only rows grow (all 1D vectors & row appends!)
            if new_rows > *rows {
                data.resize(new_rows * (*cols), Complex64::ZERO);
                *rows = new_rows;
            }
        } else {
            let mut resized = vec![Complex64::ZERO; new_rows * new_cols];
            for ri in 0..*rows {
                for ci in 0..*cols {
                    resized[ri * new_cols + ci] = data[ri * (*cols) + ci];
                }
            }
            *rows = new_rows;
            *cols = new_cols;
            *data = resized;
        }
        if dim.is_dimensionless() && !rdim.is_dimensionless() {
            *dim = rdim;
        }
        data[r * (*cols) + c] = rc;
    }
    Ok(())
}

pub(crate) fn eval_define_index(
    raw_name: &str,
    idx_exprs: &[Expr],
    val_expr: &Expr,
    ctx: &mut EvalContext<'_>,
) -> Result<Value, String> {
    let cname = canonicalize_identifier(raw_name);
    let mut rvars: Vec<String> = Vec::new();
    for ie in idx_exprs {
        collect_range_vars_ordered(ie, &ctx.range_vars, &mut rvars);
    }

    if rvars.is_empty() {
        assign_single_index_in_place(&cname, idx_exprs, val_expr, ctx)?;
        return Ok(ctx.vars.get(&cname).cloned().unwrap_or(Value::Real(0.0)));
    }

    // Iterate over 1 or 2 range variables in declaration order (in-place O(N) without cloning!)
    if rvars.len() == 1 {
        let rv_name = rvars[0].clone();
        let vals = ctx.range_vars.get(&rv_name).cloned().unwrap_or_default();
        let saved = ctx.vars.get(&rv_name).cloned();
        let mut loop_res = Ok(());
        for v in vals {
            if let Err(e) = ctx.tick_op() {
                loop_res = Err(e);
                break;
            }
            ctx.vars.insert(rv_name.clone(), v);
            if let Err(e) = assign_single_index_in_place(&cname, idx_exprs, val_expr, ctx) {
                loop_res = Err(e);
                break;
            }
        }
        if let Some(old) = saved {
            ctx.vars.insert(rv_name, old);
        } else {
            ctx.vars.remove(&rv_name);
        }
        loop_res?;
        return Ok(ctx.vars.get(&cname).cloned().unwrap_or(Value::Real(0.0)));
    }

    // 2D range assignment: M[i, j] := expr(i, j)
    let rv1 = rvars[0].clone();
    let rv2 = rvars[1].clone();
    let vals1 = ctx.range_vars.get(&rv1).cloned().unwrap_or_default();
    let vals2 = ctx.range_vars.get(&rv2).cloned().unwrap_or_default();
    let saved1 = ctx.vars.get(&rv1).cloned();
    let saved2 = ctx.vars.get(&rv2).cloned();
    let mut loop_res = Ok(());
    'outer: for v1 in &vals1 {
        ctx.vars.insert(rv1.clone(), v1.clone());
        for v2 in &vals2 {
            if let Err(e) = ctx.tick_op() {
                loop_res = Err(e);
                break 'outer;
            }
            ctx.vars.insert(rv2.clone(), v2.clone());
            if let Err(e) = assign_single_index_in_place(&cname, idx_exprs, val_expr, ctx) {
                loop_res = Err(e);
                break 'outer;
            }
        }
    }
    if let Some(old) = saved1 {
        ctx.vars.insert(rv1, old);
    } else {
        ctx.vars.remove(&rv1);
    }
    if let Some(old) = saved2 {
        ctx.vars.insert(rv2, old);
    } else {
        ctx.vars.remove(&rv2);
    }
    loop_res?;
    Ok(ctx.vars.get(&cname).cloned().unwrap_or(Value::Real(0.0)))
}

fn eval_program_region(region: &Region, ctx: &mut EvalContext<'_>) -> EvalResult {
    let tgt = region.program_target.trim();
    // Function program: `f(x, y)`
    if let Some(lp) = tgt.find('(')
        && tgt.ends_with(')')
    {
        let fname = canonicalize_identifier(&tgt[..lp]);
        let params: Vec<String> = tgt[lp + 1..tgt.len() - 1]
            .split(',')
            .map(str::trim)
            .filter(|s| !s.is_empty())
            .map(canonicalize_identifier)
            .collect();
        let sig = format!("{fname}({})", params.join(", "));
        ctx.funcs.insert(
            fname,
            UserFn::Program {
                params,
                code: region.program_code.clone(),
            },
        );
        return EvalResult {
            ok: true,
            value: Some(JsonValue::String(sig.clone())),
            raw_value: Some(JsonValue::String(sig.clone())),
            display_value: sig,
            ..Default::default()
        };
    }

    match execute_program(&region.program_code, ctx) {
        Ok(val) => {
            if !tgt.is_empty() {
                ctx.vars.insert(canonicalize_identifier(tgt), val.clone());
            }
            ctx.value_to_eval_result(&val, &region.program_result_unit)
        }
        Err(err) => EvalResult {
            ok: false,
            error: Some(err.clone()),
            display_value: format!("Error: {err}"),
            ..Default::default()
        },
    }
}

fn eval_table_or_excel_region(region: &Region, ctx: &mut EvalContext<'_>) -> EvalResult {
    // Embedded ExcelComponent evaluated natively via `openmath-excel` (ironcalc_base)
    if !region.excel_inputs.is_empty() || !region.excel_outputs.is_empty() {
        let mut cells_json = Vec::new();
        for (r_idx, row) in region.rows.iter().enumerate() {
            for (c_idx, cell) in row.iter().enumerate() {
                let col_letter = col_index_to_excel(c_idx);
                let addr = format!("{col_letter}{}", r_idx + 1);
                if let Some(s) = cell.as_str() {
                    if let Some(formula) = s.strip_prefix('=') {
                        cells_json.push(json!({
                            "address": addr,
                            "value": { "type": "blank" },
                            "formula": formula
                        }));
                    } else {
                        cells_json.push(json!({
                            "address": addr,
                            "value": { "type": "text", "value": s }
                        }));
                    }
                } else if let Some(n) = cell.as_f64() {
                    cells_json.push(json!({
                        "address": addr,
                        "value": { "type": "number", "value": n }
                    }));
                } else if let Some(b) = cell.as_bool() {
                    cells_json.push(json!({
                        "address": addr,
                        "value": { "type": "boolean", "value": b }
                    }));
                }
            }
        }

        // Inject Excel inputs from worksheet context
        for inp in &region.excel_inputs {
            let Some(cell_addr) = inp.get("cell").filter(|s| !s.trim().is_empty()) else {
                continue;
            };
            let Some(expr_s) = inp.get("expr").filter(|s| !s.trim().is_empty()) else {
                continue;
            };
            if let Ok(e) = parse_expr(expr_s)
                && let Ok(v) = ctx.eval_expr(&e)
                && let Some((num, _)) = v.as_real_si()
            {
                cells_json.push(json!({
                    "address": cell_addr.trim().to_ascii_uppercase(),
                    "value": { "type": "number", "value": num }
                }));
            }
        }

        let payload = json!({
            "sheets": [{
                "name": "Sheet1",
                "cells": cells_json
            }]
        });
        match openmath_excel::json_api::evaluate_workbook_json(&payload.to_string()) {
            Ok(resp_str) => {
                if let Ok(parsed) = serde_json::from_str::<JsonValue>(&resp_str)
                    && let Some(sheet0) = parsed.get("cells").and_then(|c| c.get(0))
                {
                    let mut bound_outputs = serde_json::Map::new();
                    for out in &region.excel_outputs {
                        let out_name = out.get("name").map(String::as_str).unwrap_or("").trim();
                        let cell_ref = out
                            .get("cell_range")
                            .or_else(|| out.get("cell"))
                            .map(String::as_str)
                            .unwrap_or("")
                            .trim()
                            .to_ascii_uppercase();
                        if !out_name.is_empty()
                            && !cell_ref.is_empty()
                            && let Some(cell_obj) = sheet0.get(&cell_ref)
                        {
                            let ctype = cell_obj.get("type").and_then(|v| v.as_str()).unwrap_or("");
                            let val_opt = match ctype {
                                "number" => cell_obj
                                    .get("value")
                                    .and_then(|v| v.as_f64())
                                    .map(Value::Real),
                                "boolean" => cell_obj
                                    .get("value")
                                    .and_then(|v| v.as_bool())
                                    .map(Value::Bool),
                                "text" => cell_obj
                                    .get("value")
                                    .and_then(|v| v.as_str())
                                    .map(|s| Value::Str(s.to_owned())),
                                _ => None,
                            };
                            if let Some(v) = val_opt {
                                ctx.vars.insert(canonicalize_identifier(out_name), v.clone());
                                bound_outputs.insert(
                                    out_name.to_owned(),
                                    v.to_json_with_scale(1.0, 0.0),
                                );
                            }
                        }
                    }
                    let summary = JsonValue::Object(bound_outputs);
                    return EvalResult {
                        ok: true,
                        value: Some(summary.clone()),
                        raw_value: Some(summary.clone()),
                        display_value: summary.to_string(),
                        ..Default::default()
                    };
                }
            }
            Err(err) => {
                return EvalResult {
                    ok: false,
                    error: Some(format!("ExcelComponent error: {err}")),
                    ..Default::default()
                };
            }
        }
    }

    // Standard numeric table bound as matrix variable `table_name`
    if !region.table_name.trim().is_empty() && !region.rows.is_empty() {
        let rows = region.rows.len();
        let cols = region.rows[0].len();
        let mut data = Vec::with_capacity(rows * cols);
        for r in &region.rows {
            for c in 0..cols {
                let n = r
                    .get(c)
                    .and_then(|v| v.as_f64().or_else(|| v.as_str().and_then(|s| s.parse().ok())))
                    .unwrap_or(0.0);
                data.push(Complex64::real(n));
            }
        }
        let mat = Value::Matrix {
            rows,
            cols,
            data,
            dim: Dimension::DIMENSIONLESS,
        };
        ctx.vars
            .insert(canonicalize_identifier(&region.table_name), mat.clone());
        return ctx.value_to_eval_result(&mat, "");
    }
    EvalResult::default()
}

fn col_index_to_excel(mut col: usize) -> String {
    let mut out = String::new();
    loop {
        let rem = col % 26;
        out.insert(0, (b'A' + rem as u8) as char);
        if col < 26 {
            break;
        }
        col = col / 26 - 1;
    }
    out
}

fn eval_control_region(region: &Region, ctx: &mut EvalContext<'_>) -> EvalResult {
    let var = canonicalize_identifier(&region.control_var);
    let val = if let Some(n) = region.control_value.as_f64() {
        if !region.control_unit.trim().is_empty()
            && let Ok(spec) = ctx.backends.units.parse_unit(&region.control_unit)
        {
            Value::from_real_dim(spec.to_si(n), spec.dim)
        } else {
            Value::Real(n)
        }
    } else if let Some(b) = region.control_value.as_bool() {
        Value::Bool(b)
    } else if let Some(s) = region.control_value.as_str() {
        Value::Str(s.to_owned())
    } else {
        Value::Real(0.0)
    };
    if !var.is_empty() {
        ctx.vars.insert(var, val.clone());
    }
    ctx.value_to_eval_result(&val, &region.control_unit)
}

/// Evaluate an entire `WorksheetDoc` top-to-bottom using default backends.
pub fn evaluate_worksheet(doc: &WorksheetDoc) -> WorksheetDoc {
    let backends = BackendRegistry::default();
    evaluate_worksheet_with_backends(doc, &backends)
}

/// Evaluate an entire `WorksheetDoc` top-to-bottom with custom pluggable backends.
pub fn evaluate_worksheet_with_backends(
    doc: &WorksheetDoc,
    backends: &BackendRegistry,
) -> WorksheetDoc {
    let mut out = doc.clone();
    let order = out.sorted_region_indices();
    let mut ctx = EvalContext::new(
        out.page_settings.origin,
        out.page_settings.precision.clamp(1, 15),
        backends,
    );

    // Pass 1: global_define regions
    for &idx in &order {
        if out.regions[idx].kind == "math" && out.regions[idx].operator == "global_define" {
            ctx.eval_ops = 0;
            let res = evaluate_region_in_ctx(&out.regions[idx], &mut ctx);
            out.regions[idx].result = res;
        }
    }
    // Pass 2: all remaining regions in page/y/x order
    for &idx in &order {
        if out.regions[idx].kind == "math" && out.regions[idx].operator == "global_define" {
            continue;
        }
        ctx.eval_ops = 0;
        let res = evaluate_region_in_ctx(&out.regions[idx], &mut ctx);
        out.regions[idx].result = res;
    }
    out
}

/// Statistics returned by an incremental recalculation step.
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct IncrementalStepStats {
    pub total_regions: usize,
    pub recalculated_regions: usize,
    pub cached_regions: usize,
    pub recalculated_ids: Vec<String>,
}

type EnvSnapshot = (BTreeMap<String, Value>, BTreeMap<String, UserFn>, i32);

/// Stateful reactive session supporting DAG-driven incremental recalculation with
/// exact 1-to-1 parity against full evaluation.
pub struct IncrementalSession {
    doc: WorksheetDoc,
    dag: DagGraph,
    backends: BackendRegistry,
    /// Snapshot of variable/function environment right BEFORE each region index in `eval_order`.
    env_before: BTreeMap<String, EnvSnapshot>,
    /// Cached `EvalResult` per region id.
    cached_results: BTreeMap<String, Option<EvalResult>>,
}

impl IncrementalSession {
    pub fn new(doc: WorksheetDoc) -> Self {
        Self::with_backends(doc, BackendRegistry::default())
    }

    pub fn with_backends(doc: WorksheetDoc, backends: BackendRegistry) -> Self {
        let mut session = Self {
            dag: DagGraph::build(&doc),
            doc,
            backends,
            env_before: BTreeMap::new(),
            cached_results: BTreeMap::new(),
        };
        session.full_recalculate();
        session
    }

    pub fn doc(&self) -> &WorksheetDoc {
        &self.doc
    }

    pub fn dag(&self) -> &DagGraph {
        &self.dag
    }

    /// Perform a full top-to-bottom evaluation and populate per-region environment checkpoints.
    pub fn full_recalculate(&mut self) -> IncrementalStepStats {
        self.dag = DagGraph::build(&self.doc);
        self.env_before.clear();
        self.cached_results.clear();

        let order = self.doc.sorted_region_indices();
        let mut ctx = EvalContext::new(
            self.doc.page_settings.origin,
            self.doc.page_settings.precision.clamp(1, 15),
            &self.backends,
        );
        // Pass 1: global defines
        for &idx in &order {
            if self.doc.regions[idx].kind == "math"
                && self.doc.regions[idx].operator == "global_define"
            {
                let res = evaluate_region_in_ctx(&self.doc.regions[idx], &mut ctx);
                self.doc.regions[idx].result = res.clone();
                self.cached_results
                    .insert(self.doc.regions[idx].id.clone(), res);
            }
        }
        // Pass 2: normal regions with checkpoints
        let mut recalc_ids = Vec::with_capacity(order.len());
        for &idx in &order {
            let rid = self.doc.regions[idx].id.clone();
            self.env_before
                .insert(rid.clone(), (ctx.vars.clone(), ctx.funcs.clone(), ctx.origin));
            if self.doc.regions[idx].kind == "math"
                && self.doc.regions[idx].operator == "global_define"
            {
                recalc_ids.push(rid);
                continue;
            }
            let res = evaluate_region_in_ctx(&self.doc.regions[idx], &mut ctx);
            self.doc.regions[idx].result = res.clone();
            self.cached_results.insert(rid.clone(), res);
            recalc_ids.push(rid);
        }

        IncrementalStepStats {
            total_regions: order.len(),
            recalculated_regions: recalc_ids.len(),
            cached_regions: 0,
            recalculated_ids: recalc_ids,
        }
    }

    /// Update a region's expression and incrementally recalculate ONLY affected DAG nodes
    /// (preserving 100% parity with full recalculation).
    pub fn update_region_expression(
        &mut self,
        region_id: &str,
        new_expression: &str,
    ) -> Result<IncrementalStepStats, String> {
        let pos = self
            .doc
            .regions
            .iter()
            .position(|r| r.id == region_id)
            .ok_or_else(|| format!("Region '{region_id}' not found"))?;
        self.doc.regions[pos].expression = new_expression.to_owned();

        // If a global_define or ORIGIN changed, fall back cleanly to full recalculation
        if self.doc.regions[pos].operator == "global_define"
            || new_expression.contains("ORIGIN")
        {
            return Ok(self.full_recalculate());
        }

        let old_dag = self.dag.clone();
        self.dag = DagGraph::build(&self.doc);
        let mut dirty_set: BTreeSet<String> = old_dag
            .affected_region_ids(&[region_id.to_owned()])
            .into_iter()
            .collect();
        for id in self.dag.affected_region_ids(&[region_id.to_owned()]) {
            dirty_set.insert(id);
        }

        let order = self.doc.sorted_region_indices();
        let first_dirty_pos = order
            .iter()
            .position(|&idx| dirty_set.contains(&self.doc.regions[idx].id));
        let Some(start_pos) = first_dirty_pos else {
            return Ok(IncrementalStepStats {
                total_regions: order.len(),
                recalculated_regions: 0,
                cached_regions: order.len(),
                recalculated_ids: Vec::new(),
            });
        };

        let start_rid = self.doc.regions[order[start_pos]].id.clone();
        let Some((snap_vars, snap_funcs, snap_origin)) = self.env_before.get(&start_rid).cloned()
        else {
            return Ok(self.full_recalculate());
        };

        let mut ctx = EvalContext::new(
            snap_origin,
            self.doc.page_settings.precision.clamp(1, 15),
            &self.backends,
        );
        ctx.vars = snap_vars;
        ctx.funcs = snap_funcs;

        let mut recalculated_ids = Vec::new();
        for &idx in &order[start_pos..] {
            let rid = self.doc.regions[idx].id.clone();
            if dirty_set.contains(&rid) {
                self.env_before
                    .insert(rid.clone(), (ctx.vars.clone(), ctx.funcs.clone(), ctx.origin));
                let res = evaluate_region_in_ctx(&self.doc.regions[idx], &mut ctx);
                self.doc.regions[idx].result = res.clone();
                self.cached_results.insert(rid.clone(), res);
                recalculated_ids.push(rid);
            } else {
                // Independent node downstream: preserve cached result without re-evaluating
                // while carrying forward its previously defined symbols from the next checkpoint
                // if needed. To guarantee 100% parity when unrelated symbols are referenced later
                // by a dirty node, merge any non-dirty symbols already known in `env_before`.
                if let Some(next_idx) = order.get(
                    order
                        .iter()
                        .position(|&x| x == idx)
                        .unwrap_or(order.len())
                        + 1,
                ) {
                    let next_rid = &self.doc.regions[*next_idx].id;
                    if let Some((nv, nf, _)) = self.env_before.get(next_rid)
                        && let Some(node) = self.dag.nodes.get(&rid)
                    {
                        for sym in &node.defines {
                            if let Some(v) = nv.get(sym) {
                                ctx.vars.insert(sym.clone(), v.clone());
                            }
                            if let Some(f) = nf.get(sym) {
                                ctx.funcs.insert(sym.clone(), f.clone());
                            }
                        }
                    }
                }
                if let Some(cached) = self.cached_results.get(&rid) {
                    self.doc.regions[idx].result = cached.clone();
                }
            }
        }

        let recalc_cnt = recalculated_ids.len();
        Ok(IncrementalStepStats {
            total_regions: order.len(),
            recalculated_regions: recalc_cnt,
            cached_regions: order.len().saturating_sub(recalc_cnt),
            recalculated_ids,
        })
    }
}
