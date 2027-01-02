use std::fmt;

/// Error type returned by all `openmath-units` parsing, dimensional, and arithmetic operations.
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum UnitError {
    /// Unit symbol was not found in the registry.
    UnknownUnit(String),
    /// Operation attempted between incompatible physical dimensions.
    IncompatibleDimensions {
        left: String,
        right: String,
        context: String,
    },
    /// Physically invalid operation involving an affine/offset unit (e.g. `20 °C + 20 °C` or `T_C / K`).
    OffsetUnitOperation(String),
    /// Syntax or token error while parsing a unit or engineering expression.
    ParseError(String),
    /// Division by zero.
    DivisionByZero,
    /// Encountered `NaN` or `±Inf` value where a finite real number is required.
    NonFiniteValue(String),
    /// Rational dimension exponent overflowed `i16` bounds or had a zero denominator.
    ExponentOverflow(String),
    /// Array or matrix shape mismatch.
    ShapeMismatch(String),
    /// Security / anti-DoS limit exceeded (length, nesting depth, token count, or array size).
    LimitExceeded(String),
    /// Invalid user unit definition.
    InvalidDefinition(String),
}

impl fmt::Display for UnitError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::UnknownUnit(u) => write!(f, "unknown unit: '{u}'"),
            Self::IncompatibleDimensions {
                left,
                right,
                context,
            } => write!(
                f,
                "incompatible dimensions ({context}): [{left}] vs [{right}]"
            ),
            Self::OffsetUnitOperation(msg) => write!(f, "invalid offset unit operation: {msg}"),
            Self::ParseError(msg) => write!(f, "unit parse error: {msg}"),
            Self::DivisionByZero => write!(f, "division by zero"),
            Self::NonFiniteValue(msg) => write!(f, "non-finite value: {msg}"),
            Self::ExponentOverflow(msg) => write!(f, "rational exponent overflow: {msg}"),
            Self::ShapeMismatch(msg) => write!(f, "array shape mismatch: {msg}"),
            Self::LimitExceeded(msg) => write!(f, "limit exceeded: {msg}"),
            Self::InvalidDefinition(msg) => write!(f, "invalid unit definition: {msg}"),
        }
    }
}

impl std::error::Error for UnitError {}
