use std::fmt;

/// Errors produced by the OpenMath symbolic CAS engine.
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum CasError {
    ParseError(String),
    LimitExceeded(String),
    DomainError(String),
    DivisionByZero(String),
    Divergent(String),
    MatrixError(String),
    Unsupported(String),
    InvalidInput(String),
}

impl fmt::Display for CasError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::ParseError(msg) => write!(f, "CAS parse error: {msg}"),
            Self::LimitExceeded(msg) => write!(f, "CAS resource limit exceeded: {msg}"),
            Self::DomainError(msg) => write!(f, "CAS domain error: {msg}"),
            Self::DivisionByZero(msg) => write!(f, "CAS division by zero: {msg}"),
            Self::Divergent(msg) => write!(f, "CAS transform or integral diverges: {msg}"),
            Self::MatrixError(msg) => write!(f, "CAS matrix error: {msg}"),
            Self::Unsupported(msg) => write!(f, "CAS unsupported operation: {msg}"),
            Self::InvalidInput(msg) => write!(f, "CAS invalid input: {msg}"),
        }
    }
}

impl std::error::Error for CasError {}

/// Hard security and DoS-protection limits for untrusted symbolic inputs.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct CasLimits {
    pub max_input_len: usize,
    pub max_depth: usize,
    pub max_nodes: usize,
    pub max_const_exp: i64,
    pub max_expand_degree: usize,
    pub max_expand_terms: usize,
    pub max_series_order: usize,
    pub max_matrix_dim: usize,
    pub max_rat_bits: u64,
}

impl Default for CasLimits {
    fn default() -> Self {
        Self {
            max_input_len: 16_384,
            max_depth: 64,
            max_nodes: 4_096,
            max_const_exp: 10_000,
            max_expand_degree: 64,
            max_expand_terms: 2_048,
            max_series_order: 32,
            max_matrix_dim: 16,
            max_rat_bits: 16_384,
        }
    }
}

pub type CasResult<T> = Result<T, CasError>;
