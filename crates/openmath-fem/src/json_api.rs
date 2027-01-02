use serde::Deserialize;

use crate::{
    FemError, FemLimits, MassType, PlaneMode, SolverMethod, engine_info, solve_modal_quad4,
    solve_modal_tet4, solve_modal_tri3, solve_static_quad4, solve_static_tet4, solve_static_tri3,
};

pub fn engine_info_json() -> Result<String, FemError> {
    serde_json::to_string(&engine_info())
        .map_err(|e| FemError::SolverFailed(format!("JSON serialization error: {e}")))
}

#[derive(Deserialize)]
struct Static2DPayload {
    element_type: String,
    nodes: Vec<[f64; 2]>,
    elements: Vec<Vec<usize>>,
    #[serde(rename = "E")]
    e_mod: f64,
    nu: f64,
    thickness: f64,
    #[serde(default = "default_stress")]
    mode: String,
    fixed_dofs: Vec<usize>,
    loads: Vec<f64>,
    #[serde(default = "default_auto")]
    solver: String,
    #[serde(default = "default_tol")]
    tol: f64,
}

#[derive(Deserialize)]
struct Static3DPayload {
    nodes: Vec<[f64; 3]>,
    elements: Vec<[usize; 4]>,
    #[serde(rename = "E")]
    e_mod: f64,
    nu: f64,
    fixed_dofs: Vec<usize>,
    loads: Vec<f64>,
    #[serde(default = "default_auto")]
    solver: String,
    #[serde(default = "default_tol")]
    tol: f64,
}

#[derive(Deserialize)]
struct ModalPayload {
    element_type: String,
    nodes: Vec<Vec<f64>>,
    elements: Vec<Vec<usize>>,
    #[serde(rename = "E")]
    e_mod: f64,
    nu: f64,
    rho: f64,
    #[serde(default)]
    thickness: Option<f64>,
    #[serde(default = "default_stress")]
    mode: String,
    #[serde(default = "default_consistent")]
    mass_type: String,
    fixed_dofs: Vec<usize>,
    #[serde(default)]
    added_masses: Vec<(usize, f64)>,
    #[serde(default = "default_n_modes")]
    n_modes: usize,
}

fn default_stress() -> String {
    "stress".to_owned()
}
fn default_auto() -> String {
    "auto".to_owned()
}
fn default_consistent() -> String {
    "consistent".to_owned()
}
fn default_tol() -> f64 {
    1e-10
}
fn default_n_modes() -> usize {
    5
}

const MAX_JSON_PAYLOAD_BYTES: usize = 64 * 1024 * 1024;

pub fn solve_static_2d_json(payload_json: &str) -> Result<String, FemError> {
    if payload_json.len() > MAX_JSON_PAYLOAD_BYTES {
        return Err(FemError::LimitExceeded(format!(
            "2D FEM JSON payload ({} bytes) exceeds 64 MiB safety limit",
            payload_json.len()
        )));
    }
    let p: Static2DPayload = serde_json::from_str(payload_json)
        .map_err(|e| FemError::InvalidInput(format!("Invalid 2D FEM JSON payload: {e}")))?;
    let mode = PlaneMode::parse(&p.mode)?;
    let solver = SolverMethod::parse(&p.solver)?;
    let limits = FemLimits::default();

    let sol = match p.element_type.trim().to_ascii_uppercase().as_str() {
        "TRI3" => {
            let mut elems = Vec::with_capacity(p.elements.len());
            for (i, row) in p.elements.iter().enumerate() {
                if row.len() != 3 {
                    return Err(FemError::InvalidInput(format!(
                        "TRI3 element {i} must have 3 node indices, got {}",
                        row.len()
                    )));
                }
                elems.push([row[0], row[1], row[2]]);
            }
            solve_static_tri3(
                &p.nodes,
                &elems,
                p.e_mod,
                p.nu,
                p.thickness,
                mode,
                &p.fixed_dofs,
                &p.loads,
                solver,
                p.tol,
                &limits,
            )?
        }
        "QUAD4" => {
            let mut elems = Vec::with_capacity(p.elements.len());
            for (i, row) in p.elements.iter().enumerate() {
                if row.len() != 4 {
                    return Err(FemError::InvalidInput(format!(
                        "QUAD4 element {i} must have 4 node indices, got {}",
                        row.len()
                    )));
                }
                elems.push([row[0], row[1], row[2], row[3]]);
            }
            solve_static_quad4(
                &p.nodes,
                &elems,
                p.e_mod,
                p.nu,
                p.thickness,
                mode,
                &p.fixed_dofs,
                &p.loads,
                solver,
                p.tol,
                &limits,
            )?
        }
        other => {
            return Err(FemError::InvalidInput(format!(
                "Unsupported 2D element_type '{other}' (expected 'TRI3' or 'QUAD4')"
            )));
        }
    };

    serde_json::to_string(&sol)
        .map_err(|e| FemError::SolverFailed(format!("JSON serialization error: {e}")))
}

pub fn solve_static_3d_json(payload_json: &str) -> Result<String, FemError> {
    if payload_json.len() > MAX_JSON_PAYLOAD_BYTES {
        return Err(FemError::LimitExceeded(format!(
            "3D FEM JSON payload ({} bytes) exceeds 64 MiB safety limit",
            payload_json.len()
        )));
    }
    let p: Static3DPayload = serde_json::from_str(payload_json)
        .map_err(|e| FemError::InvalidInput(format!("Invalid 3D FEM JSON payload: {e}")))?;
    let solver = SolverMethod::parse(&p.solver)?;
    let limits = FemLimits::default();
    let sol = solve_static_tet4(
        &p.nodes,
        &p.elements,
        p.e_mod,
        p.nu,
        &p.fixed_dofs,
        &p.loads,
        solver,
        p.tol,
        &limits,
    )?;
    serde_json::to_string(&sol)
        .map_err(|e| FemError::SolverFailed(format!("JSON serialization error: {e}")))
}

pub fn solve_modal_json(payload_json: &str) -> Result<String, FemError> {
    if payload_json.len() > MAX_JSON_PAYLOAD_BYTES {
        return Err(FemError::LimitExceeded(format!(
            "Modal FEM JSON payload ({} bytes) exceeds 64 MiB safety limit",
            payload_json.len()
        )));
    }
    let p: ModalPayload = serde_json::from_str(payload_json)
        .map_err(|e| FemError::InvalidInput(format!("Invalid modal FEM JSON payload: {e}")))?;
    let mass_type = MassType::parse(&p.mass_type)?;
    let limits = FemLimits::default();

    let sol = match p.element_type.trim().to_ascii_uppercase().as_str() {
        "TRI3" => {
            let mode = PlaneMode::parse(&p.mode)?;
            let t = p.thickness.unwrap_or(1.0);
            let mut nodes = Vec::with_capacity(p.nodes.len());
            for (i, row) in p.nodes.iter().enumerate() {
                if row.len() < 2 {
                    return Err(FemError::InvalidInput(format!("2D node {i} needs [x, y]")));
                }
                nodes.push([row[0], row[1]]);
            }
            let mut elems = Vec::with_capacity(p.elements.len());
            for (i, row) in p.elements.iter().enumerate() {
                if row.len() != 3 {
                    return Err(FemError::InvalidInput(format!("TRI3 element {i} needs 3 nodes")));
                }
                elems.push([row[0], row[1], row[2]]);
            }
            solve_modal_tri3(
                &nodes,
                &elems,
                p.e_mod,
                p.nu,
                p.rho,
                t,
                mode,
                mass_type,
                &p.fixed_dofs,
                &p.added_masses,
                p.n_modes,
                &limits,
            )?
        }
        "QUAD4" => {
            let mode = PlaneMode::parse(&p.mode)?;
            let t = p.thickness.unwrap_or(1.0);
            let mut nodes = Vec::with_capacity(p.nodes.len());
            for (i, row) in p.nodes.iter().enumerate() {
                if row.len() < 2 {
                    return Err(FemError::InvalidInput(format!("2D node {i} needs [x, y]")));
                }
                nodes.push([row[0], row[1]]);
            }
            let mut elems = Vec::with_capacity(p.elements.len());
            for (i, row) in p.elements.iter().enumerate() {
                if row.len() != 4 {
                    return Err(FemError::InvalidInput(format!("QUAD4 element {i} needs 4 nodes")));
                }
                elems.push([row[0], row[1], row[2], row[3]]);
            }
            solve_modal_quad4(
                &nodes,
                &elems,
                p.e_mod,
                p.nu,
                p.rho,
                t,
                mode,
                mass_type,
                &p.fixed_dofs,
                &p.added_masses,
                p.n_modes,
                &limits,
            )?
        }
        "TET4" => {
            let mut nodes = Vec::with_capacity(p.nodes.len());
            for (i, row) in p.nodes.iter().enumerate() {
                if row.len() < 3 {
                    return Err(FemError::InvalidInput(format!("3D node {i} needs [x, y, z]")));
                }
                nodes.push([row[0], row[1], row[2]]);
            }
            let mut elems = Vec::with_capacity(p.elements.len());
            for (i, row) in p.elements.iter().enumerate() {
                if row.len() != 4 {
                    return Err(FemError::InvalidInput(format!("TET4 element {i} needs 4 nodes")));
                }
                elems.push([row[0], row[1], row[2], row[3]]);
            }
            solve_modal_tet4(
                &nodes,
                &elems,
                p.e_mod,
                p.nu,
                p.rho,
                mass_type,
                &p.fixed_dofs,
                &p.added_masses,
                p.n_modes,
                &limits,
            )?
        }
        other => {
            return Err(FemError::InvalidInput(format!(
                "Unsupported element_type '{other}' for modal analysis (expected TRI3, QUAD4, or TET4)"
            )));
        }
    };

    serde_json::to_string(&sol)
        .map_err(|e| FemError::SolverFailed(format!("JSON serialization error: {e}")))
}
