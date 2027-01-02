use pyo3::{exceptions::PyValueError, prelude::*};

use crate::{Address, copy_formula, invariant_formula, json_api, r1c1_formula};

#[pyo3::pymodule]
mod openmath_excel {
    use super::*;

    #[pyfunction]
    fn engine_info() -> PyResult<String> {
        json_api::engine_info_json().map_err(|e| PyValueError::new_err(format!("{e:#}")))
    }

    #[pyfunction]
    fn evaluate_workbook_json(py: Python<'_>, payload_json: &str) -> PyResult<String> {
        let owned = payload_json.to_owned();
        py.detach(|| json_api::evaluate_workbook_json(&owned))
            .map_err(|e| PyValueError::new_err(format!("{e:#}")))
    }

    #[pyfunction]
    fn r1c1_to_a1(formula: &str, row: u32, col: u32) -> PyResult<String> {
        let anchor = Address::new(row, col)
            .ok_or_else(|| PyValueError::new_err("anchor cell outside worksheet bounds"))?;
        r1c1_formula(formula, anchor).map_err(|e| PyValueError::new_err(format!("{e:#}")))
    }

    #[pyfunction]
    fn copy_formula_a1(formula: &str, from_addr: &str, to_addr: &str) -> PyResult<String> {
        let from: Address = from_addr
            .parse()
            .map_err(|e| PyValueError::new_err(format!("{e:#}")))?;
        let to: Address = to_addr
            .parse()
            .map_err(|e| PyValueError::new_err(format!("{e:#}")))?;
        Ok(copy_formula(formula, from, to))
    }

    #[pyfunction]
    fn normalize_formula(formula: &str) -> String {
        invariant_formula(formula).into_owned()
    }

    #[pyfunction]
    #[pyo3(signature=(value_json, format_code, locale="en-US", date_1904=false))]
    fn format_value(
        value_json: &str,
        format_code: &str,
        locale: &str,
        date_1904: bool,
    ) -> PyResult<String> {
        json_api::format_value_json(value_json, format_code, locale, date_1904)
            .map_err(|e| PyValueError::new_err(format!("{e:#}")))
    }

    #[pyfunction]
    #[pyo3(signature=(value_json, builtin_id, locale="en-US", date_1904=false))]
    fn format_builtin(
        value_json: &str,
        builtin_id: u32,
        locale: &str,
        date_1904: bool,
    ) -> PyResult<String> {
        json_api::format_builtin_json(value_json, builtin_id, locale, date_1904)
            .map_err(|e| PyValueError::new_err(format!("{e:#}")))
    }

    #[pyfunction]
    #[pyo3(signature=(table_json, selector, row=None, col=None))]
    fn resolve_table_address(
        table_json: &str,
        selector: &str,
        row: Option<u32>,
        col: Option<u32>,
    ) -> PyResult<String> {
        json_api::resolve_table_address_json(table_json, selector, row, col)
            .map_err(|e| PyValueError::new_err(format!("{e:#}")))
    }
}
