#![forbid(unsafe_code)]

use std::fmt;

use serde::{Deserialize, Serialize};

pub mod elements;
pub mod json_api;
pub mod modal;
pub mod solver;
pub mod sparse;

#[cfg(feature = "python")]
mod python;

use elements::{
    constitutive_2d, constitutive_3d, postprocess_quad4, postprocess_tet4, postprocess_tri3,
    prepare_quad4_elements, prepare_tet4_elements, prepare_tri3_elements, quad4_mass_blocks,
    quad4_stiffness_blocks, tet4_mass_blocks, tet4_stiffness_blocks, tri3_mass_blocks,
    tri3_stiffness_blocks,
};
use modal::solve_generalized_modal;
use solver::solve_spd;
use sparse::{CsrMatrix, assemble_free_csr};

/// Errors produced by the OpenMath native FEM engine.
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum FemError {
    InvalidInput(String),
    LimitExceeded(String),
    DegenerateElement(String),
    SingularSystem(String),
    SolverFailed(String),
}

impl fmt::Display for FemError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::InvalidInput(msg) => write!(f, "Invalid FEM input: {msg}"),
            Self::LimitExceeded(msg) => write!(f, "FEM resource limit exceeded: {msg}"),
            Self::DegenerateElement(msg) => write!(f, "Degenerate element: {msg}"),
            Self::SingularSystem(msg) => write!(f, "Singular FEM system: {msg}"),
            Self::SolverFailed(msg) => write!(f, "FEM solver failed: {msg}"),
        }
    }
}

impl std::error::Error for FemError {}

/// Safety resource limits protecting against denial-of-service meshes.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct FemLimits {
    pub max_nodes: usize,
    pub max_elements: usize,
    pub max_dofs: usize,
    pub max_modes: usize,
    pub max_pcg_iters: usize,
    pub default_tol: f64,
}

impl Default for FemLimits {
    fn default() -> Self {
        Self {
            max_nodes: 250_000,
            max_elements: 500_000,
            max_dofs: 750_000,
            max_modes: 64,
            max_pcg_iters: 25_000,
            default_tol: 1e-10,
        }
    }
}

/// 2D elasticity assumption.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum PlaneMode {
    PlaneStress,
    PlaneStrain,
}

impl PlaneMode {
    pub fn parse(s: &str) -> Result<Self, FemError> {
        match s.trim().to_ascii_lowercase().as_str() {
            "stress" | "plane_stress" | "plane-stress" => Ok(Self::PlaneStress),
            "strain" | "plane_strain" | "plane-strain" => Ok(Self::PlaneStrain),
            other => Err(FemError::InvalidInput(format!(
                "Unknown 2D elasticity mode '{other}' (expected 'stress' or 'strain')"
            ))),
        }
    }

    pub fn as_str(self) -> &'static str {
        match self {
            Self::PlaneStress => "stress",
            Self::PlaneStrain => "strain",
        }
    }
}

/// Mass matrix formulation for modal analysis.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum MassType {
    Consistent,
    Lumped,
    Hybrid,
}

impl MassType {
    pub fn parse(s: &str) -> Result<Self, FemError> {
        match s.trim().to_ascii_lowercase().as_str() {
            "consistent" => Ok(Self::Consistent),
            "lumped" => Ok(Self::Lumped),
            "hybrid" => Ok(Self::Hybrid),
            other => Err(FemError::InvalidInput(format!(
                "Unknown mass_type '{other}' (expected 'consistent', 'lumped', or 'hybrid')"
            ))),
        }
    }

    pub fn as_str(self) -> &'static str {
        match self {
            Self::Consistent => "consistent",
            Self::Lumped => "lumped",
            Self::Hybrid => "hybrid",
        }
    }
}

/// Linear system solver selection.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum SolverMethod {
    Auto,
    DirectCholesky,
    SsorPcg,
    JacobiPcg,
}

impl SolverMethod {
    pub fn parse(s: &str) -> Result<Self, FemError> {
        match s.trim().to_ascii_lowercase().as_str() {
            "" | "auto" => Ok(Self::Auto),
            "direct" | "cholesky" | "skyline" | "skyline_cholesky" => Ok(Self::DirectCholesky),
            "pcg" | "ssor" | "ssor_pcg" => Ok(Self::SsorPcg),
            "jacobi" | "jacobi_pcg" => Ok(Self::JacobiPcg),
            other => Err(FemError::InvalidInput(format!(
                "Unknown solver '{other}' (expected 'auto', 'direct', 'ssor_pcg', or 'jacobi_pcg')"
            ))),
        }
    }
}

/// Engine metadata exposed to Python and diagnostics.
#[derive(Clone, Debug, Serialize)]
pub struct EngineInfo {
    pub name: &'static str,
    pub version: &'static str,
    pub license: &'static str,
    pub unsafe_code: &'static str,
    pub elements: &'static [&'static str],
    pub solvers: &'static [&'static str],
    pub parallel_backend: &'static str,
}

pub fn engine_info() -> EngineInfo {
    EngineInfo {
        name: "openmath_fem",
        version: env!("CARGO_PKG_VERSION"),
        license: "Apache-2.0",
        unsafe_code: "forbidden",
        elements: &["TRI3", "QUAD4", "TET4"],
        solvers: &["skyline_cholesky", "ssor_pcg", "jacobi_pcg", "subspace_modal"],
        parallel_backend: "rayon",
    }
}

/// Static 2D elasticity solution in strict SI units (`m`, dimensionless strain, `Pa` stress).
#[derive(Clone, Debug, Serialize)]
pub struct StaticSolution2D {
    pub element_type: &'static str,
    pub mode: PlaneMode,
    pub n_nodes: usize,
    pub n_elems: usize,
    pub n_free_dofs: usize,
    pub nnz: usize,
    pub ux: Vec<f64>,
    pub uy: Vec<f64>,
    pub u_max: f64,
    pub elem_eps: Vec<[f64; 3]>,
    pub elem_sigma: Vec<[f64; 3]>,
    pub elem_vm: Vec<f64>,
    pub nodal_eps: Vec<[f64; 3]>,
    pub nodal_sigma: Vec<[f64; 3]>,
    pub nodal_vm: Vec<f64>,
    pub vm_max: f64,
    pub solver: &'static str,
    pub iterations: usize,
    pub rel_residual: f64,
}

/// Static 3D TET4 elasticity solution in strict SI units (`m`, dimensionless strain, `Pa` stress).
#[derive(Clone, Debug, Serialize)]
pub struct StaticSolution3D {
    pub element_type: &'static str,
    pub n_nodes: usize,
    pub n_elems: usize,
    pub n_free_dofs: usize,
    pub nnz: usize,
    pub ux: Vec<f64>,
    pub uy: Vec<f64>,
    pub uz: Vec<f64>,
    pub u_max: f64,
    pub elem_eps: Vec<[f64; 6]>,
    pub elem_sigma: Vec<[f64; 6]>,
    pub elem_vm: Vec<f64>,
    pub nodal_eps: Vec<[f64; 6]>,
    pub nodal_sigma: Vec<[f64; 6]>,
    pub nodal_vm: Vec<f64>,
    pub vm_max: f64,
    pub solver: &'static str,
    pub iterations: usize,
    pub rel_residual: f64,
}

/// Modal analysis solution (`K * phi = omega^2 * M * phi`) in strict SI units (`rad/s`, `Hz`, `s`).
#[derive(Clone, Debug, Serialize)]
pub struct ModalSolution {
    pub element_type: &'static str,
    pub dim: usize,
    pub mass_type: MassType,
    pub n_nodes: usize,
    pub n_elems: usize,
    pub n_free_dofs: usize,
    pub nnz: usize,
    pub eigenvalues: Vec<f64>,
    pub omega_rad_s: Vec<f64>,
    pub freqs_hz: Vec<f64>,
    pub periods_s: Vec<f64>,
    /// Full displacement vectors (length `dim * n_nodes`) per mode, normalized to unit max amplitude.
    pub modes: Vec<Vec<f64>>,
    pub max_eigen_residual: f64,
    pub iterations: usize,
    pub solver: &'static str,
}

fn validate_material(e_mod: f64, nu: f64, thickness: Option<f64>) -> Result<(), FemError> {
    if !e_mod.is_finite() || e_mod <= 0.0 {
        return Err(FemError::InvalidInput(format!(
            "Young's modulus E must be finite and positive, got {e_mod}"
        )));
    }
    if !nu.is_finite() || !(0.0..0.5).contains(&nu) {
        return Err(FemError::InvalidInput(format!(
            "Poisson's ratio nu must be finite and in [0, 0.5), got {nu}"
        )));
    }
    if let Some(t) = thickness
        && (!t.is_finite() || t <= 0.0)
    {
        return Err(FemError::InvalidInput(format!(
            "Plate thickness must be finite and positive, got {t}"
        )));
    }
    Ok(())
}

fn validate_tol(tol: f64) -> Result<f64, FemError> {
    if !tol.is_finite() || tol <= 0.0 || tol >= 1.0 {
        return Err(FemError::InvalidInput(format!(
            "Solver tolerance must be finite in (0, 1), got {tol}"
        )));
    }
    Ok(tol)
}

fn validate_nodes_2d(nodes: &[[f64; 2]], min_nodes: usize, limits: &FemLimits) -> Result<(), FemError> {
    if nodes.len() < min_nodes {
        return Err(FemError::InvalidInput(format!(
            "At least {min_nodes} nodes are required, got {}",
            nodes.len()
        )));
    }
    if nodes.len() > limits.max_nodes {
        return Err(FemError::LimitExceeded(format!(
            "Node count {} exceeds max_nodes={}",
            nodes.len(),
            limits.max_nodes
        )));
    }
    if 2 * nodes.len() > limits.max_dofs {
        return Err(FemError::LimitExceeded(format!(
            "DOF count {} exceeds max_dofs={}",
            2 * nodes.len(),
            limits.max_dofs
        )));
    }
    for (idx, &[x, y]) in nodes.iter().enumerate() {
        if !x.is_finite() || !y.is_finite() {
            return Err(FemError::InvalidInput(format!(
                "Node {idx} contains non-finite coordinates ({x}, {y})"
            )));
        }
    }
    Ok(())
}

fn validate_nodes_3d(nodes: &[[f64; 3]], min_nodes: usize, limits: &FemLimits) -> Result<(), FemError> {
    if nodes.len() < min_nodes {
        return Err(FemError::InvalidInput(format!(
            "At least {min_nodes} nodes are required, got {}",
            nodes.len()
        )));
    }
    if nodes.len() > limits.max_nodes {
        return Err(FemError::LimitExceeded(format!(
            "Node count {} exceeds max_nodes={}",
            nodes.len(),
            limits.max_nodes
        )));
    }
    if 3 * nodes.len() > limits.max_dofs {
        return Err(FemError::LimitExceeded(format!(
            "DOF count {} exceeds max_dofs={}",
            3 * nodes.len(),
            limits.max_dofs
        )));
    }
    for (idx, &[x, y, z]) in nodes.iter().enumerate() {
        if !x.is_finite() || !y.is_finite() || !z.is_finite() {
            return Err(FemError::InvalidInput(format!(
                "Node {idx} contains non-finite coordinates ({x}, {y}, {z})"
            )));
        }
    }
    Ok(())
}

fn validate_elements_count(n_elems: usize, limits: &FemLimits) -> Result<(), FemError> {
    if n_elems == 0 {
        return Err(FemError::InvalidInput(
            "At least 1 finite element is required".to_owned(),
        ));
    }
    if n_elems > limits.max_elements {
        return Err(FemError::LimitExceeded(format!(
            "Element count {n_elems} exceeds max_elements={}",
            limits.max_elements
        )));
    }
    Ok(())
}

/// Build DOF-to-free-index map and free-DOF list with rigid-body constraint check.
fn build_dof_maps(
    n_dof: usize,
    fixed_dofs: &[usize],
    min_fixed: usize,
) -> Result<(Vec<i32>, Vec<usize>), FemError> {
    let mut is_fixed = vec![false; n_dof];
    let mut fixed_count = 0usize;
    for &d in fixed_dofs {
        if d >= n_dof {
            return Err(FemError::InvalidInput(format!(
                "Fixed DOF index {d} out of range (n_dof={n_dof})"
            )));
        }
        if !is_fixed[d] {
            is_fixed[d] = true;
            fixed_count += 1;
        }
    }
    if fixed_count < min_fixed {
        return Err(FemError::SingularSystem(format!(
            "Unconstrained mechanism detected: at least {min_fixed} constrained DOFs are required, got {fixed_count}"
        )));
    }

    let mut dof_to_free = vec![-1i32; n_dof];
    let mut free_dofs = Vec::with_capacity(n_dof - fixed_count);
    for (d, &fixed) in is_fixed.iter().enumerate() {
        if !fixed {
            dof_to_free[d] = free_dofs.len() as i32;
            free_dofs.push(d);
        }
    }
    Ok((dof_to_free, free_dofs))
}

fn validate_loads(loads: &[f64], n_dof: usize) -> Result<(), FemError> {
    if loads.len() != n_dof {
        return Err(FemError::InvalidInput(format!(
            "Load vector length {} does not match n_dof={n_dof}",
            loads.len()
        )));
    }
    for (idx, &v) in loads.iter().enumerate() {
        if !v.is_finite() {
            return Err(FemError::InvalidInput(format!(
                "Load vector contains non-finite value at DOF {idx}"
            )));
        }
    }
    Ok(())
}

/// Add concentrated nodal masses (`(node_idx, mass_kg)`) to an assembled free-DOF mass CSR matrix.
fn add_nodal_masses_to_csr(
    mut m_ff: CsrMatrix,
    dim: usize,
    n_nodes: usize,
    dof_to_free: &[i32],
    added_masses: &[(usize, f64)],
) -> Result<CsrMatrix, FemError> {
    if added_masses.is_empty() {
        return Ok(m_ff);
    }
    for &(node_idx, mass) in added_masses {
        if node_idx >= n_nodes {
            return Err(FemError::InvalidInput(format!(
                "Added mass node index {node_idx} out of range (n_nodes={n_nodes})"
            )));
        }
        if !mass.is_finite() || mass < 0.0 {
            return Err(FemError::InvalidInput(format!(
                "Added mass at node {node_idx} must be finite and non-negative, got {mass}"
            )));
        }
        if mass == 0.0 {
            continue;
        }
        for c in 0..dim {
            let free_idx = dof_to_free[dim * node_idx + c];
            if free_idx >= 0 {
                let r = free_idx as usize;
                let dpos = m_ff.diag_pos[r];
                if dpos != usize::MAX {
                    m_ff.values[dpos] += mass;
                    m_ff.diag[r] += mass;
                }
            }
        }
    }
    Ok(m_ff)
}

fn ensure_finite_post_2d(post: &elements::Post2D, use_nodal_vm: bool) -> Result<f64, FemError> {
    let check_arr3 = |arr: &[[f64; 3]], name: &str| -> Result<(), FemError> {
        for row in arr {
            if !row.iter().all(|v| v.is_finite()) {
                return Err(FemError::SolverFailed(format!(
                    "FEM post-processing produced non-finite value in {name} (numerical overflow)"
                )));
            }
        }
        Ok(())
    };
    let check_vec = |arr: &[f64], name: &str| -> Result<(), FemError> {
        if !arr.iter().all(|v| v.is_finite()) {
            return Err(FemError::SolverFailed(format!(
                "FEM post-processing produced non-finite value in {name} (numerical overflow)"
            )));
        }
        Ok(())
    };
    check_arr3(&post.elem_eps, "elem_eps")?;
    check_arr3(&post.elem_sigma, "elem_sigma")?;
    check_vec(&post.elem_vm, "elem_vm")?;
    check_arr3(&post.nodal_eps, "nodal_eps")?;
    check_arr3(&post.nodal_sigma, "nodal_sigma")?;
    check_vec(&post.nodal_vm, "nodal_vm")?;
    let src = if use_nodal_vm { &post.nodal_vm } else { &post.elem_vm };
    let mut vm_max = 0.0_f64;
    for &v in src {
        if v > vm_max {
            vm_max = v;
        }
    }
    if !vm_max.is_finite() {
        return Err(FemError::SolverFailed(
            "FEM post-processing produced non-finite vm_max".to_owned(),
        ));
    }
    Ok(vm_max)
}

fn ensure_finite_post_3d(post: &elements::Post3D) -> Result<f64, FemError> {
    let check_arr6 = |arr: &[[f64; 6]], name: &str| -> Result<(), FemError> {
        for row in arr {
            if !row.iter().all(|v| v.is_finite()) {
                return Err(FemError::SolverFailed(format!(
                    "FEM post-processing produced non-finite value in {name} (numerical overflow)"
                )));
            }
        }
        Ok(())
    };
    let check_vec = |arr: &[f64], name: &str| -> Result<(), FemError> {
        if !arr.iter().all(|v| v.is_finite()) {
            return Err(FemError::SolverFailed(format!(
                "FEM post-processing produced non-finite value in {name} (numerical overflow)"
            )));
        }
        Ok(())
    };
    check_arr6(&post.elem_eps, "elem_eps")?;
    check_arr6(&post.elem_sigma, "elem_sigma")?;
    check_vec(&post.elem_vm, "elem_vm")?;
    check_arr6(&post.nodal_eps, "nodal_eps")?;
    check_arr6(&post.nodal_sigma, "nodal_sigma")?;
    check_vec(&post.nodal_vm, "nodal_vm")?;
    let mut vm_max = 0.0_f64;
    for &v in &post.elem_vm {
        if v > vm_max {
            vm_max = v;
        }
    }
    if !vm_max.is_finite() {
        return Err(FemError::SolverFailed(
            "FEM post-processing produced non-finite vm_max".to_owned(),
        ));
    }
    Ok(vm_max)
}

#[inline]
fn vec3_norm_safe(vx: f64, vy: f64, vz: f64) -> f64 {
    if !vx.is_finite() || !vy.is_finite() || !vz.is_finite() {
        return f64::NAN;
    }
    let s = vx.abs().max(vy.abs()).max(vz.abs());
    if s == 0.0 {
        return 0.0;
    }
    let a = vx / s;
    let b = vy / s;
    let c = vz / s;
    s * (a * a + b * b + c * c).sqrt()
}

/// Solve 2D plane-stress or plane-strain linear elasticity on `TRI3` (CST) elements.
#[allow(clippy::too_many_arguments)]
pub fn solve_static_tri3(
    nodes: &[[f64; 2]],
    elements: &[[usize; 3]],
    e_mod: f64,
    nu: f64,
    thickness: f64,
    mode: PlaneMode,
    fixed_dofs: &[usize],
    loads: &[f64],
    method: SolverMethod,
    tol: f64,
    limits: &FemLimits,
) -> Result<StaticSolution2D, FemError> {
    validate_nodes_2d(nodes, 3, limits)?;
    validate_elements_count(elements.len(), limits)?;
    validate_material(e_mod, nu, Some(thickness))?;
    let tol = validate_tol(tol)?;

    let n_nodes = nodes.len();
    let n_dof = 2 * n_nodes;
    validate_loads(loads, n_dof)?;
    let (dof_to_free, free_dofs) = build_dof_maps(n_dof, fixed_dofs, 3)?;
    let n_free = free_dofs.len();

    let geoms = prepare_tri3_elements(nodes, elements)?;
    let d_mat = constitutive_2d(e_mod, nu, mode);
    let blocks = tri3_stiffness_blocks(&geoms, &d_mat, thickness);
    let k_ff = assemble_free_csr(n_free, &dof_to_free, &blocks, 18);

    let f_free: Vec<f64> = free_dofs.iter().map(|&d| loads[d]).collect();
    let outcome = solve_spd(&k_ff, &f_free, method, tol, limits.max_pcg_iters)?;

    let mut u = vec![0.0_f64; n_dof];
    for (&d, &val) in free_dofs.iter().zip(outcome.u.iter()) {
        u[d] = val;
    }

    let mut ux = Vec::with_capacity(n_nodes);
    let mut uy = Vec::with_capacity(n_nodes);
    let mut u_max = 0.0_f64;
    for i in 0..n_nodes {
        let vx = u[2 * i];
        let vy = u[2 * i + 1];
        if !vx.is_finite() || !vy.is_finite() {
            return Err(FemError::SolverFailed(
                "TRI3 solver produced non-finite nodal displacement".to_owned(),
            ));
        }
        ux.push(vx);
        uy.push(vy);
        let mag = vx.hypot(vy);
        if !mag.is_finite() {
            return Err(FemError::SolverFailed(
                "TRI3 nodal displacement magnitude overflowed".to_owned(),
            ));
        }
        if mag > u_max {
            u_max = mag;
        }
    }

    let post = postprocess_tri3(n_nodes, &geoms, &u, &d_mat, nu, mode);
    let vm_max = ensure_finite_post_2d(&post, false)?;

    Ok(StaticSolution2D {
        element_type: "TRI3",
        mode,
        n_nodes,
        n_elems: elements.len(),
        n_free_dofs: n_free,
        nnz: k_ff.nnz(),
        ux,
        uy,
        u_max,
        elem_eps: post.elem_eps,
        elem_sigma: post.elem_sigma,
        elem_vm: post.elem_vm,
        nodal_eps: post.nodal_eps,
        nodal_sigma: post.nodal_sigma,
        nodal_vm: post.nodal_vm,
        vm_max,
        solver: outcome.solver_used,
        iterations: outcome.iterations,
        rel_residual: outcome.rel_residual,
    })
}

/// Solve 2D plane-stress or plane-strain linear elasticity on 4-node bilinear `QUAD4` elements (2x2 Gauss).
#[allow(clippy::too_many_arguments)]
pub fn solve_static_quad4(
    nodes: &[[f64; 2]],
    elements: &[[usize; 4]],
    e_mod: f64,
    nu: f64,
    thickness: f64,
    mode: PlaneMode,
    fixed_dofs: &[usize],
    loads: &[f64],
    method: SolverMethod,
    tol: f64,
    limits: &FemLimits,
) -> Result<StaticSolution2D, FemError> {
    validate_nodes_2d(nodes, 4, limits)?;
    validate_elements_count(elements.len(), limits)?;
    validate_material(e_mod, nu, Some(thickness))?;
    let tol = validate_tol(tol)?;

    let n_nodes = nodes.len();
    let n_dof = 2 * n_nodes;
    validate_loads(loads, n_dof)?;
    let (dof_to_free, free_dofs) = build_dof_maps(n_dof, fixed_dofs, 3)?;
    let n_free = free_dofs.len();

    let geoms = prepare_quad4_elements(nodes, elements)?;
    let d_mat = constitutive_2d(e_mod, nu, mode);
    let blocks = quad4_stiffness_blocks(&geoms, &d_mat, thickness);
    let k_ff = assemble_free_csr(n_free, &dof_to_free, &blocks, 22);

    let f_free: Vec<f64> = free_dofs.iter().map(|&d| loads[d]).collect();
    let outcome = solve_spd(&k_ff, &f_free, method, tol, limits.max_pcg_iters)?;

    let mut u = vec![0.0_f64; n_dof];
    for (&d, &val) in free_dofs.iter().zip(outcome.u.iter()) {
        u[d] = val;
    }

    let mut ux = Vec::with_capacity(n_nodes);
    let mut uy = Vec::with_capacity(n_nodes);
    let mut u_max = 0.0_f64;
    for i in 0..n_nodes {
        let vx = u[2 * i];
        let vy = u[2 * i + 1];
        if !vx.is_finite() || !vy.is_finite() {
            return Err(FemError::SolverFailed(
                "QUAD4 solver produced non-finite nodal displacement".to_owned(),
            ));
        }
        ux.push(vx);
        uy.push(vy);
        let mag = vx.hypot(vy);
        if !mag.is_finite() {
            return Err(FemError::SolverFailed(
                "QUAD4 nodal displacement magnitude overflowed".to_owned(),
            ));
        }
        if mag > u_max {
            u_max = mag;
        }
    }

    let post = postprocess_quad4(n_nodes, &geoms, &u, &d_mat, nu, mode);
    let vm_max = ensure_finite_post_2d(&post, true)?;

    Ok(StaticSolution2D {
        element_type: "QUAD4",
        mode,
        n_nodes,
        n_elems: elements.len(),
        n_free_dofs: n_free,
        nnz: k_ff.nnz(),
        ux,
        uy,
        u_max,
        elem_eps: post.elem_eps,
        elem_sigma: post.elem_sigma,
        elem_vm: post.elem_vm,
        nodal_eps: post.nodal_eps,
        nodal_sigma: post.nodal_sigma,
        nodal_vm: post.nodal_vm,
        vm_max,
        solver: outcome.solver_used,
        iterations: outcome.iterations,
        rel_residual: outcome.rel_residual,
    })
}

/// Solve 3D linear elasticity on 4-node tetrahedral (`TET4`) elements.
#[allow(clippy::too_many_arguments)]
pub fn solve_static_tet4(
    nodes: &[[f64; 3]],
    elements: &[[usize; 4]],
    e_mod: f64,
    nu: f64,
    fixed_dofs: &[usize],
    loads: &[f64],
    method: SolverMethod,
    tol: f64,
    limits: &FemLimits,
) -> Result<StaticSolution3D, FemError> {
    validate_nodes_3d(nodes, 4, limits)?;
    validate_elements_count(elements.len(), limits)?;
    validate_material(e_mod, nu, None)?;
    let tol = validate_tol(tol)?;

    let n_nodes = nodes.len();
    let n_dof = 3 * n_nodes;
    validate_loads(loads, n_dof)?;
    let (dof_to_free, free_dofs) = build_dof_maps(n_dof, fixed_dofs, 6)?;
    let n_free = free_dofs.len();

    let geoms = prepare_tet4_elements(nodes, elements)?;
    let d_mat = constitutive_3d(e_mod, nu);
    let blocks = tet4_stiffness_blocks(&geoms, &d_mat);
    let k_ff = assemble_free_csr(n_free, &dof_to_free, &blocks, 48);

    let f_free: Vec<f64> = free_dofs.iter().map(|&d| loads[d]).collect();
    let outcome = solve_spd(&k_ff, &f_free, method, tol, limits.max_pcg_iters)?;

    let mut u = vec![0.0_f64; n_dof];
    for (&d, &val) in free_dofs.iter().zip(outcome.u.iter()) {
        u[d] = val;
    }

    let mut ux = Vec::with_capacity(n_nodes);
    let mut uy = Vec::with_capacity(n_nodes);
    let mut uz = Vec::with_capacity(n_nodes);
    let mut u_max = 0.0_f64;
    for i in 0..n_nodes {
        let vx = u[3 * i];
        let vy = u[3 * i + 1];
        let vz = u[3 * i + 2];
        if !vx.is_finite() || !vy.is_finite() || !vz.is_finite() {
            return Err(FemError::SolverFailed(
                "TET4 solver produced non-finite nodal displacement".to_owned(),
            ));
        }
        ux.push(vx);
        uy.push(vy);
        uz.push(vz);
        let mag = vec3_norm_safe(vx, vy, vz);
        if !mag.is_finite() {
            return Err(FemError::SolverFailed(
                "TET4 nodal displacement magnitude overflowed".to_owned(),
            ));
        }
        if mag > u_max {
            u_max = mag;
        }
    }

    let post = postprocess_tet4(n_nodes, &geoms, &u, &d_mat);
    let vm_max = ensure_finite_post_3d(&post)?;

    Ok(StaticSolution3D {
        element_type: "TET4",
        n_nodes,
        n_elems: elements.len(),
        n_free_dofs: n_free,
        nnz: k_ff.nnz(),
        ux,
        uy,
        uz,
        u_max,
        elem_eps: post.elem_eps,
        elem_sigma: post.elem_sigma,
        elem_vm: post.elem_vm,
        nodal_eps: post.nodal_eps,
        nodal_sigma: post.nodal_sigma,
        nodal_vm: post.nodal_vm,
        vm_max,
        solver: outcome.solver_used,
        iterations: outcome.iterations,
        rel_residual: outcome.rel_residual,
    })
}

/// Solve 2D `TRI3` modal eigenproblem `K * phi = omega^2 * M * phi`.
#[allow(clippy::too_many_arguments)]
pub fn solve_modal_tri3(
    nodes: &[[f64; 2]],
    elements: &[[usize; 3]],
    e_mod: f64,
    nu: f64,
    rho: f64,
    thickness: f64,
    mode: PlaneMode,
    mass_type: MassType,
    fixed_dofs: &[usize],
    added_masses: &[(usize, f64)],
    n_modes: usize,
    limits: &FemLimits,
) -> Result<ModalSolution, FemError> {
    validate_nodes_2d(nodes, 3, limits)?;
    validate_elements_count(elements.len(), limits)?;
    validate_material(e_mod, nu, Some(thickness))?;
    if !rho.is_finite() || rho < 0.0 {
        return Err(FemError::InvalidInput(format!(
            "Material density rho must be finite and non-negative, got {rho}"
        )));
    }
    if n_modes == 0 || n_modes > limits.max_modes {
        return Err(FemError::LimitExceeded(format!(
            "Requested n_modes={n_modes} must be in 1..={}",
            limits.max_modes
        )));
    }

    let n_nodes = nodes.len();
    let n_dof = 2 * n_nodes;
    let (dof_to_free, free_dofs) = build_dof_maps(n_dof, fixed_dofs, 3)?;
    let n_free = free_dofs.len();

    let geoms = prepare_tri3_elements(nodes, elements)?;
    let d_mat = constitutive_2d(e_mod, nu, mode);
    let k_blocks = tri3_stiffness_blocks(&geoms, &d_mat, thickness);
    let m_blocks = tri3_mass_blocks(&geoms, rho, thickness, mass_type);
    let k_ff = assemble_free_csr(n_free, &dof_to_free, &k_blocks, 18);
    let m_ff = assemble_free_csr(n_free, &dof_to_free, &m_blocks, 18);
    let m_ff = add_nodal_masses_to_csr(m_ff, 2, n_nodes, &dof_to_free, added_masses)?;

    let core = solve_generalized_modal(&k_ff, &m_ff, n_modes, limits.max_pcg_iters)?;
    let modes = expand_modes_to_full(n_dof, &free_dofs, &core.free_modes);

    Ok(ModalSolution {
        element_type: "TRI3",
        dim: 2,
        mass_type,
        n_nodes,
        n_elems: elements.len(),
        n_free_dofs: n_free,
        nnz: k_ff.nnz(),
        eigenvalues: core.eigenvalues,
        omega_rad_s: core.omega_rad_s,
        freqs_hz: core.freqs_hz,
        periods_s: core.periods_s,
        modes,
        max_eigen_residual: core.max_eigen_residual,
        iterations: core.iterations,
        solver: core.solver_used,
    })
}

/// Solve 2D `QUAD4` modal eigenproblem `K * phi = omega^2 * M * phi`.
#[allow(clippy::too_many_arguments)]
pub fn solve_modal_quad4(
    nodes: &[[f64; 2]],
    elements: &[[usize; 4]],
    e_mod: f64,
    nu: f64,
    rho: f64,
    thickness: f64,
    mode: PlaneMode,
    mass_type: MassType,
    fixed_dofs: &[usize],
    added_masses: &[(usize, f64)],
    n_modes: usize,
    limits: &FemLimits,
) -> Result<ModalSolution, FemError> {
    validate_nodes_2d(nodes, 4, limits)?;
    validate_elements_count(elements.len(), limits)?;
    validate_material(e_mod, nu, Some(thickness))?;
    if !rho.is_finite() || rho < 0.0 {
        return Err(FemError::InvalidInput(format!(
            "Material density rho must be finite and non-negative, got {rho}"
        )));
    }
    if n_modes == 0 || n_modes > limits.max_modes {
        return Err(FemError::LimitExceeded(format!(
            "Requested n_modes={n_modes} must be in 1..={}",
            limits.max_modes
        )));
    }

    let n_nodes = nodes.len();
    let n_dof = 2 * n_nodes;
    let (dof_to_free, free_dofs) = build_dof_maps(n_dof, fixed_dofs, 3)?;
    let n_free = free_dofs.len();

    let geoms = prepare_quad4_elements(nodes, elements)?;
    let d_mat = constitutive_2d(e_mod, nu, mode);
    let k_blocks = quad4_stiffness_blocks(&geoms, &d_mat, thickness);
    let m_blocks = quad4_mass_blocks(&geoms, rho, thickness, mass_type);
    let k_ff = assemble_free_csr(n_free, &dof_to_free, &k_blocks, 22);
    let m_ff = assemble_free_csr(n_free, &dof_to_free, &m_blocks, 22);
    let m_ff = add_nodal_masses_to_csr(m_ff, 2, n_nodes, &dof_to_free, added_masses)?;

    let core = solve_generalized_modal(&k_ff, &m_ff, n_modes, limits.max_pcg_iters)?;
    let modes = expand_modes_to_full(n_dof, &free_dofs, &core.free_modes);

    Ok(ModalSolution {
        element_type: "QUAD4",
        dim: 2,
        mass_type,
        n_nodes,
        n_elems: elements.len(),
        n_free_dofs: n_free,
        nnz: k_ff.nnz(),
        eigenvalues: core.eigenvalues,
        omega_rad_s: core.omega_rad_s,
        freqs_hz: core.freqs_hz,
        periods_s: core.periods_s,
        modes,
        max_eigen_residual: core.max_eigen_residual,
        iterations: core.iterations,
        solver: core.solver_used,
    })
}

/// Solve 3D `TET4` modal eigenproblem `K * phi = omega^2 * M * phi`.
#[allow(clippy::too_many_arguments)]
pub fn solve_modal_tet4(
    nodes: &[[f64; 3]],
    elements: &[[usize; 4]],
    e_mod: f64,
    nu: f64,
    rho: f64,
    mass_type: MassType,
    fixed_dofs: &[usize],
    added_masses: &[(usize, f64)],
    n_modes: usize,
    limits: &FemLimits,
) -> Result<ModalSolution, FemError> {
    validate_nodes_3d(nodes, 4, limits)?;
    validate_elements_count(elements.len(), limits)?;
    validate_material(e_mod, nu, None)?;
    if !rho.is_finite() || rho < 0.0 {
        return Err(FemError::InvalidInput(format!(
            "Material density rho must be finite and non-negative, got {rho}"
        )));
    }
    if n_modes == 0 || n_modes > limits.max_modes {
        return Err(FemError::LimitExceeded(format!(
            "Requested n_modes={n_modes} must be in 1..={}",
            limits.max_modes
        )));
    }

    let n_nodes = nodes.len();
    let n_dof = 3 * n_nodes;
    let (dof_to_free, free_dofs) = build_dof_maps(n_dof, fixed_dofs, 6)?;
    let n_free = free_dofs.len();

    let geoms = prepare_tet4_elements(nodes, elements)?;
    let d_mat = constitutive_3d(e_mod, nu);
    let k_blocks = tet4_stiffness_blocks(&geoms, &d_mat);
    let m_blocks = tet4_mass_blocks(&geoms, rho, mass_type);
    let k_ff = assemble_free_csr(n_free, &dof_to_free, &k_blocks, 48);
    let m_ff = assemble_free_csr(n_free, &dof_to_free, &m_blocks, 48);
    let m_ff = add_nodal_masses_to_csr(m_ff, 3, n_nodes, &dof_to_free, added_masses)?;

    let core = solve_generalized_modal(&k_ff, &m_ff, n_modes, limits.max_pcg_iters)?;
    let modes = expand_modes_to_full(n_dof, &free_dofs, &core.free_modes);

    Ok(ModalSolution {
        element_type: "TET4",
        dim: 3,
        mass_type,
        n_nodes,
        n_elems: elements.len(),
        n_free_dofs: n_free,
        nnz: k_ff.nnz(),
        eigenvalues: core.eigenvalues,
        omega_rad_s: core.omega_rad_s,
        freqs_hz: core.freqs_hz,
        periods_s: core.periods_s,
        modes,
        max_eigen_residual: core.max_eigen_residual,
        iterations: core.iterations,
        solver: core.solver_used,
    })
}

fn expand_modes_to_full(n_dof: usize, free_dofs: &[usize], free_modes: &[Vec<f64>]) -> Vec<Vec<f64>> {
    free_modes
        .iter()
        .map(|fm| {
            let mut full = vec![0.0_f64; n_dof];
            for (&d, &v) in free_dofs.iter().zip(fm.iter()) {
                full[d] = v;
            }
            full
        })
        .collect()
}
