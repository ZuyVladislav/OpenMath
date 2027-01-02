use pyo3::{
    exceptions::PyValueError,
    prelude::*,
    types::{PyBytes, PyDict},
};

use crate::{
    FemError, FemLimits, MassType, ModalSolution, PlaneMode, SolverMethod, StaticSolution2D,
    StaticSolution3D, json_api, solve_modal_quad4, solve_modal_tet4, solve_modal_tri3,
    solve_static_quad4, solve_static_tet4, solve_static_tri3,
};

fn decode_f64_le(raw: &[u8], label: &str) -> Result<Vec<f64>, FemError> {
    let (chunks, rem) = raw.as_chunks::<8>();
    if !rem.is_empty() {
        return Err(FemError::InvalidInput(format!(
            "{label} byte buffer length {} is not a multiple of 8",
            raw.len()
        )));
    }
    Ok(chunks.iter().map(|&arr| f64::from_le_bytes(arr)).collect())
}

fn decode_u32_le(raw: &[u8], label: &str) -> Result<Vec<usize>, FemError> {
    let (chunks, rem) = raw.as_chunks::<4>();
    if !rem.is_empty() {
        return Err(FemError::InvalidInput(format!(
            "{label} byte buffer length {} is not a multiple of 4",
            raw.len()
        )));
    }
    Ok(chunks
        .iter()
        .map(|&arr| u32::from_le_bytes(arr) as usize)
        .collect())
}

fn encode_f64_le(vals: &[f64]) -> Vec<u8> {
    let mut buf = Vec::with_capacity(vals.len() * 8);
    for &v in vals {
        buf.extend_from_slice(&v.to_le_bytes());
    }
    buf
}

fn encode_arr3_le(vals: &[[f64; 3]]) -> Vec<u8> {
    let mut buf = Vec::with_capacity(vals.len() * 24);
    for a in vals {
        for &v in a {
            buf.extend_from_slice(&v.to_le_bytes());
        }
    }
    buf
}

fn encode_arr6_le(vals: &[[f64; 6]]) -> Vec<u8> {
    let mut buf = Vec::with_capacity(vals.len() * 48);
    for a in vals {
        for &v in a {
            buf.extend_from_slice(&v.to_le_bytes());
        }
    }
    buf
}

fn pack_static_2d(py: Python<'_>, sol: &StaticSolution2D) -> PyResult<Py<PyDict>> {
    let d = PyDict::new(py);
    d.set_item("element_type", sol.element_type)?;
    d.set_item("mode", sol.mode.as_str())?;
    d.set_item("n_nodes", sol.n_nodes)?;
    d.set_item("n_elems", sol.n_elems)?;
    d.set_item("n_free_dofs", sol.n_free_dofs)?;
    d.set_item("nnz", sol.nnz)?;
    d.set_item("ux", PyBytes::new(py, &encode_f64_le(&sol.ux)))?;
    d.set_item("uy", PyBytes::new(py, &encode_f64_le(&sol.uy)))?;
    d.set_item("u_max", sol.u_max)?;
    d.set_item("elem_eps", PyBytes::new(py, &encode_arr3_le(&sol.elem_eps)))?;
    d.set_item("elem_sigma", PyBytes::new(py, &encode_arr3_le(&sol.elem_sigma)))?;
    d.set_item("elem_vm", PyBytes::new(py, &encode_f64_le(&sol.elem_vm)))?;
    d.set_item("nodal_eps", PyBytes::new(py, &encode_arr3_le(&sol.nodal_eps)))?;
    d.set_item("nodal_sigma", PyBytes::new(py, &encode_arr3_le(&sol.nodal_sigma)))?;
    d.set_item("nodal_vm", PyBytes::new(py, &encode_f64_le(&sol.nodal_vm)))?;
    d.set_item("vm_max", sol.vm_max)?;
    d.set_item("solver", sol.solver)?;
    d.set_item("iterations", sol.iterations)?;
    d.set_item("rel_residual", sol.rel_residual)?;
    Ok(d.unbind())
}

fn pack_static_3d(py: Python<'_>, sol: &StaticSolution3D) -> PyResult<Py<PyDict>> {
    let d = PyDict::new(py);
    d.set_item("element_type", sol.element_type)?;
    d.set_item("n_nodes", sol.n_nodes)?;
    d.set_item("n_elems", sol.n_elems)?;
    d.set_item("n_free_dofs", sol.n_free_dofs)?;
    d.set_item("nnz", sol.nnz)?;
    d.set_item("ux", PyBytes::new(py, &encode_f64_le(&sol.ux)))?;
    d.set_item("uy", PyBytes::new(py, &encode_f64_le(&sol.uy)))?;
    d.set_item("uz", PyBytes::new(py, &encode_f64_le(&sol.uz)))?;
    d.set_item("u_max", sol.u_max)?;
    d.set_item("elem_eps", PyBytes::new(py, &encode_arr6_le(&sol.elem_eps)))?;
    d.set_item("elem_sigma", PyBytes::new(py, &encode_arr6_le(&sol.elem_sigma)))?;
    d.set_item("elem_vm", PyBytes::new(py, &encode_f64_le(&sol.elem_vm)))?;
    d.set_item("nodal_eps", PyBytes::new(py, &encode_arr6_le(&sol.nodal_eps)))?;
    d.set_item("nodal_sigma", PyBytes::new(py, &encode_arr6_le(&sol.nodal_sigma)))?;
    d.set_item("nodal_vm", PyBytes::new(py, &encode_f64_le(&sol.nodal_vm)))?;
    d.set_item("vm_max", sol.vm_max)?;
    d.set_item("solver", sol.solver)?;
    d.set_item("iterations", sol.iterations)?;
    d.set_item("rel_residual", sol.rel_residual)?;
    Ok(d.unbind())
}

fn pack_modal(py: Python<'_>, sol: &ModalSolution) -> PyResult<Py<PyDict>> {
    let d = PyDict::new(py);
    d.set_item("element_type", sol.element_type)?;
    d.set_item("dim", sol.dim)?;
    d.set_item("mass_type", sol.mass_type.as_str())?;
    d.set_item("n_nodes", sol.n_nodes)?;
    d.set_item("n_elems", sol.n_elems)?;
    d.set_item("n_free_dofs", sol.n_free_dofs)?;
    d.set_item("nnz", sol.nnz)?;
    d.set_item("eigenvalues", PyBytes::new(py, &encode_f64_le(&sol.eigenvalues)))?;
    d.set_item("omega_rad_s", PyBytes::new(py, &encode_f64_le(&sol.omega_rad_s)))?;
    d.set_item("freqs_hz", PyBytes::new(py, &encode_f64_le(&sol.freqs_hz)))?;
    d.set_item("periods_s", PyBytes::new(py, &encode_f64_le(&sol.periods_s)))?;

    let mut flat_modes = Vec::with_capacity(sol.modes.len() * sol.dim * sol.n_nodes);
    for m in &sol.modes {
        flat_modes.extend_from_slice(m);
    }
    d.set_item("modes_flat", PyBytes::new(py, &encode_f64_le(&flat_modes)))?;
    d.set_item("n_modes", sol.modes.len())?;
    d.set_item("max_eigen_residual", sol.max_eigen_residual)?;
    d.set_item("iterations", sol.iterations)?;
    d.set_item("solver", sol.solver)?;
    Ok(d.unbind())
}

#[pyo3::pymodule]
mod openmath_fem {
    use super::*;

    #[pyfunction]
    fn engine_info() -> PyResult<String> {
        json_api::engine_info_json().map_err(|e| PyValueError::new_err(e.to_string()))
    }

    #[pyfunction]
    fn solve_static_2d_json(py: Python<'_>, payload_json: &str) -> PyResult<String> {
        let owned = payload_json.to_owned();
        py.detach(|| json_api::solve_static_2d_json(&owned))
            .map_err(|e| PyValueError::new_err(e.to_string()))
    }

    #[pyfunction]
    fn solve_static_3d_json(py: Python<'_>, payload_json: &str) -> PyResult<String> {
        let owned = payload_json.to_owned();
        py.detach(|| json_api::solve_static_3d_json(&owned))
            .map_err(|e| PyValueError::new_err(e.to_string()))
    }

    #[pyfunction]
    fn solve_modal_json(py: Python<'_>, payload_json: &str) -> PyResult<String> {
        let owned = payload_json.to_owned();
        py.detach(|| json_api::solve_modal_json(&owned))
            .map_err(|e| PyValueError::new_err(e.to_string()))
    }

    /// High-throughput packed binary FFI for 2D `TRI3` or `QUAD4` static elasticity.
    #[pyfunction]
    #[pyo3(signature=(element_type, nodes_f64_le, elems_u32_le, e_mod, nu, thickness, fixed_dofs_u32_le, loads_f64_le, mode="stress", solver="auto", tol=1e-10))]
    #[allow(clippy::too_many_arguments)]
    fn solve_static_2d_bytes(
        py: Python<'_>,
        element_type: &str,
        nodes_f64_le: &[u8],
        elems_u32_le: &[u8],
        e_mod: f64,
        nu: f64,
        thickness: f64,
        fixed_dofs_u32_le: &[u8],
        loads_f64_le: &[u8],
        mode: &str,
        solver: &str,
        tol: f64,
    ) -> PyResult<Py<PyDict>> {
        let lim_pre = FemLimits::default();
        if nodes_f64_le.len() > lim_pre.max_nodes * 2 * 8
            || elems_u32_le.len() > lim_pre.max_elements * 4 * 4
            || fixed_dofs_u32_le.len() > lim_pre.max_dofs * 4
            || loads_f64_le.len() > lim_pre.max_dofs * 8
        {
            return Err(PyValueError::new_err(
                FemError::LimitExceeded("2D FEM binary buffer exceeds FemLimits".to_owned()).to_string(),
            ));
        }
        let elem_kind = element_type.trim().to_ascii_uppercase();
        let mode_str = mode.to_owned();
        let solver_str = solver.to_owned();
        let nodes_bytes = nodes_f64_le.to_vec();
        let elems_bytes = elems_u32_le.to_vec();
        let fixed_bytes = fixed_dofs_u32_le.to_vec();
        let loads_bytes = loads_f64_le.to_vec();

        let sol = py
            .detach(move || -> Result<StaticSolution2D, FemError> {
                let raw_nodes = decode_f64_le(&nodes_bytes, "nodes")?;
                let (node_chunks, node_rem) = raw_nodes.as_chunks::<2>();
                if !node_rem.is_empty() {
                    return Err(FemError::InvalidInput(
                        "2D nodes buffer length must be even".to_owned(),
                    ));
                }
                let nodes: Vec<[f64; 2]> = node_chunks.to_vec();
                let raw_elems = decode_u32_le(&elems_bytes, "elements")?;
                let fixed = decode_u32_le(&fixed_bytes, "fixed_dofs")?;
                let loads = decode_f64_le(&loads_bytes, "loads")?;
                let pmode = PlaneMode::parse(&mode_str)?;
                let smethod = SolverMethod::parse(&solver_str)?;
                let limits = FemLimits::default();

                match elem_kind.as_str() {
                    "TRI3" => {
                        let (e_chunks, e_rem) = raw_elems.as_chunks::<3>();
                        if !e_rem.is_empty() {
                            return Err(FemError::InvalidInput(
                                "TRI3 elements buffer length must be divisible by 3".to_owned(),
                            ));
                        }
                        solve_static_tri3(
                            &nodes, e_chunks, e_mod, nu, thickness, pmode, &fixed, &loads, smethod,
                            tol, &limits,
                        )
                    }
                    "QUAD4" => {
                        let (e_chunks, e_rem) = raw_elems.as_chunks::<4>();
                        if !e_rem.is_empty() {
                            return Err(FemError::InvalidInput(
                                "QUAD4 elements buffer length must be divisible by 4".to_owned(),
                            ));
                        }
                        solve_static_quad4(
                            &nodes, e_chunks, e_mod, nu, thickness, pmode, &fixed, &loads, smethod,
                            tol, &limits,
                        )
                    }
                    other => Err(FemError::InvalidInput(format!(
                        "Unsupported 2D element_type '{other}' (expected 'TRI3' or 'QUAD4')"
                    ))),
                }
            })
            .map_err(|e| PyValueError::new_err(e.to_string()))?;

        pack_static_2d(py, &sol)
    }

    /// High-throughput packed binary FFI for 3D `TET4` static elasticity.
    #[pyfunction]
    #[pyo3(signature=(nodes_f64_le, elems_u32_le, e_mod, nu, fixed_dofs_u32_le, loads_f64_le, solver="auto", tol=1e-10))]
    #[allow(clippy::too_many_arguments)]
    fn solve_static_3d_bytes(
        py: Python<'_>,
        nodes_f64_le: &[u8],
        elems_u32_le: &[u8],
        e_mod: f64,
        nu: f64,
        fixed_dofs_u32_le: &[u8],
        loads_f64_le: &[u8],
        solver: &str,
        tol: f64,
    ) -> PyResult<Py<PyDict>> {
        let lim_pre = FemLimits::default();
        if nodes_f64_le.len() > lim_pre.max_nodes * 3 * 8
            || elems_u32_le.len() > lim_pre.max_elements * 4 * 4
            || fixed_dofs_u32_le.len() > lim_pre.max_dofs * 4
            || loads_f64_le.len() > lim_pre.max_dofs * 8
        {
            return Err(PyValueError::new_err(
                FemError::LimitExceeded("3D FEM binary buffer exceeds FemLimits".to_owned()).to_string(),
            ));
        }
        let solver_str = solver.to_owned();
        let nodes_bytes = nodes_f64_le.to_vec();
        let elems_bytes = elems_u32_le.to_vec();
        let fixed_bytes = fixed_dofs_u32_le.to_vec();
        let loads_bytes = loads_f64_le.to_vec();

        let sol = py
            .detach(move || -> Result<StaticSolution3D, FemError> {
                let raw_nodes = decode_f64_le(&nodes_bytes, "nodes")?;
                let (node_chunks, node_rem) = raw_nodes.as_chunks::<3>();
                if !node_rem.is_empty() {
                    return Err(FemError::InvalidInput(
                        "3D nodes buffer length must be divisible by 3".to_owned(),
                    ));
                }
                let raw_elems = decode_u32_le(&elems_bytes, "elements")?;
                let (elem_chunks, elem_rem) = raw_elems.as_chunks::<4>();
                if !elem_rem.is_empty() {
                    return Err(FemError::InvalidInput(
                        "TET4 elements buffer length must be divisible by 4".to_owned(),
                    ));
                }
                let fixed = decode_u32_le(&fixed_bytes, "fixed_dofs")?;
                let loads = decode_f64_le(&loads_bytes, "loads")?;
                let smethod = SolverMethod::parse(&solver_str)?;
                let limits = FemLimits::default();

                solve_static_tet4(
                    node_chunks, elem_chunks, e_mod, nu, &fixed, &loads, smethod, tol, &limits,
                )
            })
            .map_err(|e| PyValueError::new_err(e.to_string()))?;

        pack_static_3d(py, &sol)
    }

    /// High-throughput packed binary FFI for 2D/3D modal analysis (`TRI3`, `QUAD4`, `TET4`).
    #[pyfunction]
    #[pyo3(signature=(element_type, nodes_f64_le, elems_u32_le, e_mod, nu, rho, fixed_dofs_u32_le, n_modes=5, thickness=1.0, mode="stress", mass_type="consistent", added_mass_nodes_u32_le=None, added_mass_vals_f64_le=None))]
    #[allow(clippy::too_many_arguments)]
    fn solve_modal_bytes(
        py: Python<'_>,
        element_type: &str,
        nodes_f64_le: &[u8],
        elems_u32_le: &[u8],
        e_mod: f64,
        nu: f64,
        rho: f64,
        fixed_dofs_u32_le: &[u8],
        n_modes: usize,
        thickness: f64,
        mode: &str,
        mass_type: &str,
        added_mass_nodes_u32_le: Option<&[u8]>,
        added_mass_vals_f64_le: Option<&[u8]>,
    ) -> PyResult<Py<PyDict>> {
        let lim_pre = FemLimits::default();
        let am_nodes_len = added_mass_nodes_u32_le.map_or(0, |b| b.len());
        let am_vals_len = added_mass_vals_f64_le.map_or(0, |b| b.len());
        if nodes_f64_le.len() > lim_pre.max_nodes * 3 * 8
            || elems_u32_le.len() > lim_pre.max_elements * 4 * 4
            || fixed_dofs_u32_le.len() > lim_pre.max_dofs * 4
            || am_nodes_len > lim_pre.max_nodes * 4
            || am_vals_len > lim_pre.max_nodes * 8
        {
            return Err(PyValueError::new_err(
                FemError::LimitExceeded("Modal FEM binary buffer exceeds FemLimits".to_owned()).to_string(),
            ));
        }
        let elem_kind = element_type.trim().to_ascii_uppercase();
        let mode_str = mode.to_owned();
        let mass_str = mass_type.to_owned();
        let nodes_bytes = nodes_f64_le.to_vec();
        let elems_bytes = elems_u32_le.to_vec();
        let fixed_bytes = fixed_dofs_u32_le.to_vec();
        let am_nodes_bytes = added_mass_nodes_u32_le.unwrap_or(&[]).to_vec();
        let am_vals_bytes = added_mass_vals_f64_le.unwrap_or(&[]).to_vec();

        let sol = py
            .detach(move || -> Result<ModalSolution, FemError> {
                let raw_nodes = decode_f64_le(&nodes_bytes, "nodes")?;
                let raw_elems = decode_u32_le(&elems_bytes, "elements")?;
                let fixed = decode_u32_le(&fixed_bytes, "fixed_dofs")?;
                let am_nodes = decode_u32_le(&am_nodes_bytes, "added_mass_nodes")?;
                let am_vals = decode_f64_le(&am_vals_bytes, "added_mass_vals")?;
                if am_nodes.len() != am_vals.len() {
                    return Err(FemError::InvalidInput(
                        "added_mass_nodes and added_mass_vals length mismatch".to_owned(),
                    ));
                }
                let added_masses: Vec<(usize, f64)> =
                    am_nodes.into_iter().zip(am_vals).collect();
                let mtype = MassType::parse(&mass_str)?;
                let limits = FemLimits::default();

                match elem_kind.as_str() {
                    "TRI3" => {
                        let (nodes, n_rem) = raw_nodes.as_chunks::<2>();
                        let (elems, e_rem) = raw_elems.as_chunks::<3>();
                        if !n_rem.is_empty() || !e_rem.is_empty() {
                            return Err(FemError::InvalidInput(
                                "Invalid TRI3 buffer dimensions".to_owned(),
                            ));
                        }
                        let pmode = PlaneMode::parse(&mode_str)?;
                        solve_modal_tri3(
                            nodes, elems, e_mod, nu, rho, thickness, pmode, mtype, &fixed,
                            &added_masses, n_modes, &limits,
                        )
                    }
                    "QUAD4" => {
                        let (nodes, n_rem) = raw_nodes.as_chunks::<2>();
                        let (elems, e_rem) = raw_elems.as_chunks::<4>();
                        if !n_rem.is_empty() || !e_rem.is_empty() {
                            return Err(FemError::InvalidInput(
                                "Invalid QUAD4 buffer dimensions".to_owned(),
                            ));
                        }
                        let pmode = PlaneMode::parse(&mode_str)?;
                        solve_modal_quad4(
                            nodes, elems, e_mod, nu, rho, thickness, pmode, mtype, &fixed,
                            &added_masses, n_modes, &limits,
                        )
                    }
                    "TET4" => {
                        let (nodes, n_rem) = raw_nodes.as_chunks::<3>();
                        let (elems, e_rem) = raw_elems.as_chunks::<4>();
                        if !n_rem.is_empty() || !e_rem.is_empty() {
                            return Err(FemError::InvalidInput(
                                "Invalid TET4 buffer dimensions".to_owned(),
                            ));
                        }
                        solve_modal_tet4(
                            nodes, elems, e_mod, nu, rho, mtype, &fixed, &added_masses,
                            n_modes, &limits,
                        )
                    }
                    other => Err(FemError::InvalidInput(format!(
                        "Unsupported modal element_type '{other}'"
                    ))),
                }
            })
            .map_err(|e| PyValueError::new_err(e.to_string()))?;

        pack_modal(py, &sol)
    }
}
