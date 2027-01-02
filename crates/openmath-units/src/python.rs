use std::sync::Arc;

use pyo3::{
    exceptions::{PyValueError, PyZeroDivisionError},
    prelude::*,
    types::PyDict,
};

use crate::{
    Quantity as CoreQuantity, QuantityArray as CoreQuantityArray, Rational, Unit as CoreUnit,
    UnitError, UnitRegistry as CoreUnitRegistry, global_registry,
};

fn map_err(err: UnitError) -> PyErr {
    match err {
        UnitError::DivisionByZero => PyZeroDivisionError::new_err(err.to_string()),
        other => PyValueError::new_err(other.to_string()),
    }
}

fn unit_to_pydict<'py>(py: Python<'py>, unit: &CoreUnit) -> PyResult<Bound<'py, PyDict>> {
    let dict = PyDict::new(py);
    dict.set_item("symbol", unit.symbol_str())?;
    dict.set_item("scale", unit.scale)?;
    dict.set_item("offset", unit.offset)?;
    dict.set_item("is_offset", unit.is_offset())?;
    dict.set_item("is_delta", unit.is_delta())?;
    dict.set_item("is_dimensionless", unit.is_dimensionless())?;
    dict.set_item("signature", unit.dim.signature())?;
    dict.set_item("full_signature", unit.dim.full_signature())?;
    dict.set_item("si_unit", unit.coherent_si().symbol_str())?;
    let si_exps: Vec<(i16, i16)> = unit.dim.si.iter().map(|r| (r.num(), r.den())).collect();
    dict.set_item("si_exponents", si_exps)?;
    dict.set_item("angle_exponent", (unit.dim.angle.num(), unit.dim.angle.den()))?;
    Ok(dict)
}

#[pyclass(name = "Quantity", module = "openmath_units")]
#[derive(Clone)]
pub struct PyQuantity {
    inner: CoreQuantity,
}

#[pymethods]
impl PyQuantity {
    #[new]
    #[pyo3(signature = (value, unit = "1"))]
    fn new(value: f64, unit: &str) -> PyResult<Self> {
        let u = global_registry().parse_unit(unit).map_err(map_err)?;
        let q = CoreQuantity::new(value, u).map_err(map_err)?;
        Ok(Self { inner: q })
    }

    #[getter]
    fn value(&self) -> f64 {
        self.inner.value
    }

    #[getter]
    fn unit(&self) -> String {
        self.inner.unit.symbol_str().to_owned()
    }

    #[getter]
    fn dimension_signature(&self) -> String {
        self.inner.unit.dim.signature()
    }

    #[getter]
    fn is_dimensionless(&self) -> bool {
        self.inner.is_dimensionless()
    }

    #[getter]
    fn is_offset(&self) -> bool {
        self.inner.is_offset()
    }

    #[getter]
    fn is_delta(&self) -> bool {
        self.inner.unit.is_delta()
    }

    fn to(&self, target_unit: &str) -> PyResult<Self> {
        let dst = global_registry().parse_unit(target_unit).map_err(map_err)?;
        let q = self.inner.convert_to(&dst).map_err(map_err)?;
        Ok(Self { inner: q })
    }

    fn to_si(&self) -> PyResult<Self> {
        let q = self.inner.to_si().map_err(map_err)?;
        Ok(Self { inner: q })
    }

    fn sqrt(&self) -> PyResult<Self> {
        let q = self.inner.sqrt().map_err(map_err)?;
        Ok(Self { inner: q })
    }

    fn cbrt(&self) -> PyResult<Self> {
        let q = self.inner.cbrt().map_err(map_err)?;
        Ok(Self { inner: q })
    }

    fn __add__(&self, other: &Self) -> PyResult<Self> {
        Ok(Self {
            inner: self.inner.add(&other.inner).map_err(map_err)?,
        })
    }

    fn __sub__(&self, other: &Self) -> PyResult<Self> {
        Ok(Self {
            inner: self.inner.sub(&other.inner).map_err(map_err)?,
        })
    }

    fn __mul__(&self, other: &Bound<'_, PyAny>) -> PyResult<Self> {
        if let Ok(rhs) = other.extract::<PyRef<'_, Self>>() {
            return Ok(Self {
                inner: self.inner.mul(&rhs.inner).map_err(map_err)?,
            });
        }
        if let Ok(scalar) = other.extract::<f64>() {
            return Ok(Self {
                inner: self.inner.scale(scalar).map_err(map_err)?,
            });
        }
        Err(PyValueError::new_err(
            "Quantity multiplication expects a Quantity or float",
        ))
    }

    fn __rmul__(&self, scalar: f64) -> PyResult<Self> {
        Ok(Self {
            inner: self.inner.scale(scalar).map_err(map_err)?,
        })
    }

    fn __truediv__(&self, other: &Bound<'_, PyAny>) -> PyResult<Self> {
        if let Ok(rhs) = other.extract::<PyRef<'_, Self>>() {
            return Ok(Self {
                inner: self.inner.div(&rhs.inner).map_err(map_err)?,
            });
        }
        if let Ok(scalar) = other.extract::<f64>() {
            let rhs = CoreQuantity::dimensionless(scalar).map_err(map_err)?;
            return Ok(Self {
                inner: self.inner.div(&rhs).map_err(map_err)?,
            });
        }
        Err(PyValueError::new_err(
            "Quantity division expects a Quantity or float",
        ))
    }

    fn __rtruediv__(&self, scalar: f64) -> PyResult<Self> {
        let lhs = CoreQuantity::dimensionless(scalar).map_err(map_err)?;
        Ok(Self {
            inner: lhs.div(&self.inner).map_err(map_err)?,
        })
    }

    fn __pow__(&self, exponent: f64, modulo: Option<i64>) -> PyResult<Self> {
        if modulo.is_some() {
            return Err(PyValueError::new_err("modular power is not supported"));
        }
        let rat = Rational::from_f64_approx(exponent).map_err(map_err)?;
        Ok(Self {
            inner: self.inner.pow(rat).map_err(map_err)?,
        })
    }

    fn __neg__(&self) -> PyResult<Self> {
        Ok(Self {
            inner: self.inner.neg().map_err(map_err)?,
        })
    }

    fn __abs__(&self) -> PyResult<Self> {
        Ok(Self {
            inner: self.inner.abs().map_err(map_err)?,
        })
    }

    fn __str__(&self) -> String {
        self.inner.to_string()
    }

    fn __repr__(&self) -> String {
        format!(
            "Quantity({}, '{}')",
            self.inner.value,
            self.inner.unit.symbol_str()
        )
    }
}

#[pyclass(name = "QuantityArray", module = "openmath_units")]
#[derive(Clone)]
pub struct PyQuantityArray {
    inner: Arc<CoreQuantityArray>,
}

#[pymethods]
impl PyQuantityArray {
    #[new]
    #[pyo3(signature = (values, unit = "1", shape = None))]
    fn new(values: Vec<f64>, unit: &str, shape: Option<Vec<usize>>) -> PyResult<Self> {
        let u = global_registry().parse_unit(unit).map_err(map_err)?;
        let shp = shape.unwrap_or_else(|| vec![values.len()]);
        let arr = CoreQuantityArray::new(values, shp, u).map_err(map_err)?;
        Ok(Self {
            inner: Arc::new(arr),
        })
    }

    #[getter]
    fn shape(&self) -> Vec<usize> {
        self.inner.shape().to_vec()
    }

    #[getter]
    fn unit(&self) -> String {
        self.inner.unit().symbol_str().to_owned()
    }

    #[getter]
    fn dimension_signature(&self) -> String {
        self.inner.unit().dim.signature()
    }

    fn values(&self) -> Vec<f64> {
        self.inner.data().to_vec()
    }

    fn __len__(&self) -> usize {
        self.inner.len()
    }

    fn to(&self, py: Python<'_>, target_unit: &str) -> PyResult<Self> {
        let dst = global_registry().parse_unit(target_unit).map_err(map_err)?;
        let src = Arc::clone(&self.inner);
        let converted = py.detach(move || src.convert_to(&dst)).map_err(map_err)?;
        Ok(Self {
            inner: Arc::new(converted),
        })
    }

    fn to_si(&self, py: Python<'_>) -> PyResult<Self> {
        let src = Arc::clone(&self.inner);
        let converted = py.detach(move || src.to_si()).map_err(map_err)?;
        Ok(Self {
            inner: Arc::new(converted),
        })
    }

    fn add(&self, py: Python<'_>, other: &Self) -> PyResult<Self> {
        let a = Arc::clone(&self.inner);
        let b = Arc::clone(&other.inner);
        let out = py.detach(move || a.add(&b)).map_err(map_err)?;
        Ok(Self {
            inner: Arc::new(out),
        })
    }

    fn sub(&self, py: Python<'_>, other: &Self) -> PyResult<Self> {
        let a = Arc::clone(&self.inner);
        let b = Arc::clone(&other.inner);
        let out = py.detach(move || a.sub(&b)).map_err(map_err)?;
        Ok(Self {
            inner: Arc::new(out),
        })
    }

    fn mul(&self, py: Python<'_>, other: &Self) -> PyResult<Self> {
        let a = Arc::clone(&self.inner);
        let b = Arc::clone(&other.inner);
        let out = py.detach(move || a.mul_elem(&b)).map_err(map_err)?;
        Ok(Self {
            inner: Arc::new(out),
        })
    }

    fn div(&self, py: Python<'_>, other: &Self) -> PyResult<Self> {
        let a = Arc::clone(&self.inner);
        let b = Arc::clone(&other.inner);
        let out = py.detach(move || a.div_elem(&b)).map_err(map_err)?;
        Ok(Self {
            inner: Arc::new(out),
        })
    }

    fn scale(&self, py: Python<'_>, factor: f64) -> PyResult<Self> {
        let a = Arc::clone(&self.inner);
        let out = py.detach(move || a.scale(factor)).map_err(map_err)?;
        Ok(Self {
            inner: Arc::new(out),
        })
    }

    fn dot(&self, py: Python<'_>, other: &Self) -> PyResult<PyQuantity> {
        let a = Arc::clone(&self.inner);
        let b = Arc::clone(&other.inner);
        let out = py.detach(move || a.dot(&b)).map_err(map_err)?;
        Ok(PyQuantity { inner: out })
    }

    fn matmul(&self, py: Python<'_>, other: &Self) -> PyResult<Self> {
        let a = Arc::clone(&self.inner);
        let b = Arc::clone(&other.inner);
        let out = py.detach(move || a.matmul(&b)).map_err(map_err)?;
        Ok(Self {
            inner: Arc::new(out),
        })
    }

    fn transpose(&self, py: Python<'_>) -> PyResult<Self> {
        let a = Arc::clone(&self.inner);
        let out = py.detach(move || a.transpose()).map_err(map_err)?;
        Ok(Self {
            inner: Arc::new(out),
        })
    }

    fn sum(&self) -> PyResult<PyQuantity> {
        Ok(PyQuantity {
            inner: self.inner.sum().map_err(map_err)?,
        })
    }

    fn mean(&self) -> PyResult<PyQuantity> {
        Ok(PyQuantity {
            inner: self.inner.mean().map_err(map_err)?,
        })
    }

    fn __repr__(&self) -> String {
        format!(
            "QuantityArray(shape={:?}, unit='{}')",
            self.inner.shape(),
            self.inner.unit().symbol_str()
        )
    }
}

#[pyclass(name = "UnitRegistry", module = "openmath_units")]
pub struct PyUnitRegistry {
    inner: CoreUnitRegistry,
}

#[pymethods]
impl PyUnitRegistry {
    #[new]
    fn new() -> Self {
        Self {
            inner: CoreUnitRegistry::new(),
        }
    }

    fn unit_count(&self) -> usize {
        self.inner.unit_count()
    }

    fn define_unit(&mut self, name: &str, expr: &str) -> PyResult<String> {
        let u = self.inner.define_unit(name, expr).map_err(map_err)?;
        Ok(u.symbol_str().to_owned())
    }

    fn define_base_unit(&mut self, name: &str) -> PyResult<String> {
        let u = self.inner.define_base_unit(name).map_err(map_err)?;
        Ok(u.symbol_str().to_owned())
    }

    fn parse_unit<'py>(&self, py: Python<'py>, expr: &str) -> PyResult<Bound<'py, PyDict>> {
        let u = self.inner.parse_unit(expr).map_err(map_err)?;
        unit_to_pydict(py, &u)
    }

    fn convert(&self, value: f64, from_unit: &str, to_unit: &str) -> PyResult<f64> {
        self.inner.convert(value, from_unit, to_unit).map_err(map_err)
    }

    #[pyo3(signature = (expr, target_unit = None))]
    fn eval_expr(&self, expr: &str, target_unit: Option<&str>) -> PyResult<PyQuantity> {
        let q = match target_unit {
            Some(target) if !target.trim().is_empty() => {
                self.inner.eval_expr_to(expr, target).map_err(map_err)?
            }
            _ => self.inner.eval_expr(expr).map_err(map_err)?,
        };
        Ok(PyQuantity { inner: q })
    }

    fn convert_batch(
        &self,
        py: Python<'_>,
        values: Vec<f64>,
        from_unit: &str,
        to_unit: &str,
    ) -> PyResult<Vec<f64>> {
        let src = self.inner.parse_unit(from_unit).map_err(map_err)?;
        let dst = self.inner.parse_unit(to_unit).map_err(map_err)?;
        py.detach(move || {
            let arr = CoreQuantityArray::vector(values, src)?;
            Ok::<Vec<f64>, UnitError>(arr.convert_to(&dst)?.into_data())
        })
        .map_err(map_err)
    }

    fn is_compatible(&self, unit_a: &str, unit_b: &str) -> PyResult<bool> {
        self.inner.is_compatible(unit_a, unit_b).map_err(map_err)
    }

    fn dimension_signature(&self, unit_expr: &str) -> PyResult<String> {
        self.inner.dimension_signature(unit_expr).map_err(map_err)
    }

    fn to_si(&self, value: f64, unit_expr: &str) -> PyResult<(f64, String)> {
        self.inner.to_si(value, unit_expr).map_err(map_err)
    }
}

#[pyo3::pymodule]
mod openmath_units {
    use super::*;

    #[pymodule_export]
    use super::{PyQuantity, PyQuantityArray, PyUnitRegistry};

    #[pyfunction]
    fn engine_info() -> String {
        crate::engine_info_json()
    }

    #[pyfunction]
    fn parse_unit<'py>(py: Python<'py>, expr: &str) -> PyResult<Bound<'py, PyDict>> {
        let u = global_registry().parse_unit(expr).map_err(map_err)?;
        unit_to_pydict(py, &u)
    }

    #[pyfunction]
    fn convert(value: f64, from_unit: &str, to_unit: &str) -> PyResult<f64> {
        global_registry()
            .convert(value, from_unit, to_unit)
            .map_err(map_err)
    }

    #[pyfunction]
    #[pyo3(signature = (expr, target_unit = None))]
    fn eval_unit_expr(expr: &str, target_unit: Option<&str>) -> PyResult<PyQuantity> {
        let reg = global_registry();
        let q = match target_unit {
            Some(target) if !target.trim().is_empty() => {
                reg.eval_expr_to(expr, target).map_err(map_err)?
            }
            _ => reg.eval_expr(expr).map_err(map_err)?,
        };
        Ok(PyQuantity { inner: q })
    }

    #[pyfunction]
    fn convert_batch(
        py: Python<'_>,
        values: Vec<f64>,
        from_unit: &str,
        to_unit: &str,
    ) -> PyResult<Vec<f64>> {
        let from_owned = from_unit.to_owned();
        let to_owned = to_unit.to_owned();
        py.detach(move || global_registry().convert_batch(&values, &from_owned, &to_owned))
            .map_err(map_err)
    }

    #[pyfunction]
    fn batch_convert_array(
        py: Python<'_>,
        values: Vec<f64>,
        shape: Vec<usize>,
        from_unit: &str,
        to_unit: &str,
    ) -> PyResult<PyQuantityArray> {
        let reg = global_registry();
        let src = reg.parse_unit(from_unit).map_err(map_err)?;
        let dst = reg.parse_unit(to_unit).map_err(map_err)?;
        let converted = py
            .detach(move || {
                let arr = CoreQuantityArray::new(values, shape, src)?;
                arr.convert_to(&dst)
            })
            .map_err(map_err)?;
        Ok(PyQuantityArray {
            inner: Arc::new(converted),
        })
    }

    #[pyfunction]
    fn parse_units_batch(py: Python<'_>, exprs: Vec<String>) -> PyResult<Vec<(f64, String)>> {
        py.detach(move || {
            let reg = global_registry();
            let mut out = Vec::with_capacity(exprs.len());
            for expr in &exprs {
                let u = reg.parse_unit(expr)?;
                out.push((u.scale, u.dim.signature()));
            }
            Ok::<Vec<(f64, String)>, UnitError>(out)
        })
        .map_err(map_err)
    }

    #[pyfunction]
    fn is_compatible(unit_a: &str, unit_b: &str) -> PyResult<bool> {
        global_registry()
            .is_compatible(unit_a, unit_b)
            .map_err(map_err)
    }

    #[pyfunction]
    fn dimension_signature(unit_expr: &str) -> PyResult<String> {
        global_registry()
            .dimension_signature(unit_expr)
            .map_err(map_err)
    }

    #[pyfunction]
    fn to_si(value: f64, unit_expr: &str) -> PyResult<(f64, String)> {
        global_registry().to_si(value, unit_expr).map_err(map_err)
    }

    #[pyfunction]
    #[pyo3(signature = (left, left_unit, op, right, right_unit, target_unit = None))]
    fn eval_batch_arith(
        py: Python<'_>,
        left: Vec<f64>,
        left_unit: &str,
        op: &str,
        right: Vec<f64>,
        right_unit: &str,
        target_unit: Option<&str>,
    ) -> PyResult<(Vec<f64>, String)> {
        let reg = global_registry();
        let lu = reg.parse_unit(left_unit).map_err(map_err)?;
        let ru = reg.parse_unit(right_unit).map_err(map_err)?;
        let target = match target_unit {
            Some(t) if !t.trim().is_empty() => Some(reg.parse_unit(t).map_err(map_err)?),
            _ => None,
        };
        let op_owned = op.to_owned();
        py.detach(move || {
            let a = CoreQuantityArray::vector(left, lu)?;
            let b = CoreQuantityArray::vector(right, ru)?;
            let mut out = match op_owned.as_str() {
                "+" | "add" => a.add(&b)?,
                "-" | "sub" => a.sub(&b)?,
                "*" | "mul" => a.mul_elem(&b)?,
                "/" | "div" => a.div_elem(&b)?,
                _ => {
                    return Err(UnitError::ParseError(format!(
                        "unsupported batch operator '{op_owned}'"
                    )));
                }
            };
            if let Some(t) = target {
                out = out.convert_to(&t)?;
            }
            let sym = out.unit().symbol_str().to_owned();
            Ok::<(Vec<f64>, String), UnitError>((out.into_data(), sym))
        })
        .map_err(map_err)
    }

    #[pyfunction]
    #[pyo3(signature = (a, a_shape, a_unit, b, b_shape, b_unit, target_unit = None))]
    #[allow(clippy::too_many_arguments)]
    fn matmul_units(
        py: Python<'_>,
        a: Vec<f64>,
        a_shape: (usize, usize),
        a_unit: &str,
        b: Vec<f64>,
        b_shape: (usize, usize),
        b_unit: &str,
        target_unit: Option<&str>,
    ) -> PyResult<(Vec<f64>, (usize, usize), String)> {
        let reg = global_registry();
        let au = reg.parse_unit(a_unit).map_err(map_err)?;
        let bu = reg.parse_unit(b_unit).map_err(map_err)?;
        let target = match target_unit {
            Some(t) if !t.trim().is_empty() => Some(reg.parse_unit(t).map_err(map_err)?),
            _ => None,
        };
        py.detach(move || {
            let ma = CoreQuantityArray::matrix(a, a_shape.0, a_shape.1, au)?;
            let mb = CoreQuantityArray::matrix(b, b_shape.0, b_shape.1, bu)?;
            let mut mc = ma.matmul(&mb)?;
            if let Some(t) = target {
                mc = mc.convert_to(&t)?;
            }
            let shp = (mc.shape()[0], mc.shape()[1]);
            let sym = mc.unit().symbol_str().to_owned();
            Ok::<(Vec<f64>, (usize, usize), String), UnitError>((mc.into_data(), shp, sym))
        })
        .map_err(map_err)
    }
}
