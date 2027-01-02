//! Layer 2: Pure Rust canonical expression parser, DAG dependency graph, incremental
//! evaluator, Solve Blocks, native Excel/FEM/IF97 bridges, and fail-closed Design Checks.

pub mod builtins;
pub mod canonical;
pub mod checks;
pub mod dag;
pub mod evaluator;
pub mod highprec;
pub mod if97;
pub mod parser;
pub mod plots;
pub mod program;
pub mod solve_block;
pub mod value;

pub use canonical::{canonicalize_expression_unicode, canonicalize_identifier};
pub use checks::{DesignCheck, DesignChecksReport, classify_string_verdict, extract_design_checks};
pub use dag::{DagGraph, RegionDeps};
pub use evaluator::{
    EvalContext, IncrementalSession, IncrementalStepStats, evaluate_worksheet,
    evaluate_worksheet_with_backends,
};
pub use if97::{
    If97State, PhaseBranch, psat_mpa, region3_state, tsat_k, water_px, water_td, water_tp, water_tq,
};
pub use parser::{BinOp, Expr, Stmt, UnaryOp, parse_expr, parse_statement};
pub use value::{Complex64, Value};
