use rayon::prelude::*;

use crate::{FemError, MassType, PlaneMode};

const INV_SQRT3: f64 = 0.577_350_269_189_625_7; // 1 / sqrt(3)
const SQRT3: f64 = 1.732_050_807_568_877_2; // sqrt(3)

/// 2D isotropic linear elasticity constitutive matrix (3x3 in Voigt `[xx, yy, xy]`).
pub fn constitutive_2d(e_mod: f64, nu: f64, mode: PlaneMode) -> [[f64; 3]; 3] {
    match mode {
        PlaneMode::PlaneStress => {
            let c = e_mod / (1.0 - nu * nu);
            [
                [c, c * nu, 0.0],
                [c * nu, c, 0.0],
                [0.0, 0.0, c * 0.5 * (1.0 - nu)],
            ]
        }
        PlaneMode::PlaneStrain => {
            let c = e_mod / ((1.0 + nu) * (1.0 - 2.0 * nu));
            [
                [c * (1.0 - nu), c * nu, 0.0],
                [c * nu, c * (1.0 - nu), 0.0],
                [0.0, 0.0, c * 0.5 * (1.0 - 2.0 * nu)],
            ]
        }
    }
}

/// 3D isotropic linear elasticity constitutive matrix (6x6 in Voigt `[xx, yy, zz, xy, yz, zx]`).
pub fn constitutive_3d(e_mod: f64, nu: f64) -> [[f64; 6]; 6] {
    let lam = e_mod * nu / ((1.0 + nu) * (1.0 - 2.0 * nu));
    let mu = e_mod / (2.0 * (1.0 + nu));
    let diag = lam + 2.0 * mu;
    [
        [diag, lam, lam, 0.0, 0.0, 0.0],
        [lam, diag, lam, 0.0, 0.0, 0.0],
        [lam, lam, diag, 0.0, 0.0, 0.0],
        [0.0, 0.0, 0.0, mu, 0.0, 0.0],
        [0.0, 0.0, 0.0, 0.0, mu, 0.0],
        [0.0, 0.0, 0.0, 0.0, 0.0, mu],
    ]
}

#[inline]
pub fn von_mises_2d(sx: f64, sy: f64, txy: f64, nu: f64, mode: PlaneMode) -> f64 {
    if !sx.is_finite() || !sy.is_finite() || !txy.is_finite() || !nu.is_finite() {
        return f64::NAN;
    }
    match mode {
        PlaneMode::PlaneStress => {
            let scale = sx.abs().max(sy.abs()).max(txy.abs());
            if scale == 0.0 {
                return 0.0;
            }
            let a = sx / scale;
            let b = sy / scale;
            let c = txy / scale;
            let vm_sq = a * a - a * b + b * b + 3.0 * c * c;
            scale * vm_sq.max(0.0).sqrt()
        }
        PlaneMode::PlaneStrain => {
            let sz = nu * sx + nu * sy;
            if !sz.is_finite() {
                return f64::NAN;
            }
            let scale = sx.abs().max(sy.abs()).max(sz.abs()).max(txy.abs());
            if scale == 0.0 {
                return 0.0;
            }
            let a = sx / scale;
            let b = sy / scale;
            let c = sz / scale;
            let t = txy / scale;
            let vm_sq = 0.5 * ((a - b).powi(2) + (b - c).powi(2) + (c - a).powi(2) + 6.0 * t * t);
            scale * vm_sq.max(0.0).sqrt()
        }
    }
}

#[inline]
pub fn von_mises_3d(s: [f64; 6]) -> f64 {
    let mut scale = 0.0_f64;
    for &v in &s {
        if !v.is_finite() {
            return f64::NAN;
        }
        let av = v.abs();
        if av > scale {
            scale = av;
        }
    }
    if scale == 0.0 {
        return 0.0;
    }
    let inv = 1.0 / scale;
    let (sxx, syy, szz, txy, tyz, tzx) = (
        s[0] * inv,
        s[1] * inv,
        s[2] * inv,
        s[3] * inv,
        s[4] * inv,
        s[5] * inv,
    );
    let vm_sq = 0.5 * ((sxx - syy).powi(2) + (syy - szz).powi(2) + (szz - sxx).powi(2))
        + 3.0 * (txy * txy + tyz * tyz + tzx * tzx);
    scale * vm_sq.max(0.0).sqrt()
}

/// Precomputed geometry and B-matrix for a 2D Constant Strain Triangle (TRI3).
#[derive(Clone, Debug)]
pub struct Tri3Geom {
    pub conn: [usize; 3],
    pub area: f64,
    pub b_mat: [[f64; 6]; 3],
}

/// Validate and compute `TRI3` element geometry (auto-reorienting negative Jacobian triangles).
pub fn prepare_tri3_elements(
    nodes: &[[f64; 2]],
    elements: &[[usize; 3]],
) -> Result<Vec<Tri3Geom>, FemError> {
    let n_nodes = nodes.len();
    let compute_one = |(e_idx, &raw): (usize, &[usize; 3])| -> Result<Tri3Geom, FemError> {
        let n1 = raw[0];
        let mut n2 = raw[1];
        let mut n3 = raw[2];
        if n1 >= n_nodes || n2 >= n_nodes || n3 >= n_nodes {
            return Err(FemError::InvalidInput(format!(
                "TRI3 element {e_idx} node index out of range (n_nodes={n_nodes})"
            )));
        }
        if n1 == n2 || n2 == n3 || n1 == n3 {
            return Err(FemError::DegenerateElement(format!(
                "TRI3 element {e_idx} has duplicate vertex indices"
            )));
        }
        let [x1, y1] = nodes[n1];
        let [mut x2, mut y2] = nodes[n2];
        let [mut x3, mut y3] = nodes[n3];
        let mut det2 = (x2 - x1) * (y3 - y1) - (x3 - x1) * (y2 - y1);
        if det2 < 0.0 {
            std::mem::swap(&mut n2, &mut n3);
            std::mem::swap(&mut x2, &mut x3);
            std::mem::swap(&mut y2, &mut y3);
            det2 = -det2;
        }
        let area = 0.5 * det2;
        let e1_sq = (x2 - x1).powi(2) + (y2 - y1).powi(2);
        let e2_sq = (x3 - x2).powi(2) + (y3 - y2).powi(2);
        let e3_sq = (x1 - x3).powi(2) + (y1 - y3).powi(2);
        let max_edge_sq = e1_sq.max(e2_sq).max(e3_sq);
        if !area.is_finite() || !max_edge_sq.is_finite() || area <= 1e-18 || area <= 1e-12 * max_edge_sq {
            return Err(FemError::DegenerateElement(format!(
                "TRI3 element {e_idx} is degenerate (zero or collinear area)"
            )));
        }
        let inv2a = 1.0 / (2.0 * area);
        let b1 = (y2 - y3) * inv2a;
        let b2 = (y3 - y1) * inv2a;
        let b3 = (y1 - y2) * inv2a;
        let c1 = (x3 - x2) * inv2a;
        let c2 = (x1 - x3) * inv2a;
        let c3 = (x2 - x1) * inv2a;
        let b_mat = [
            [b1, 0.0, b2, 0.0, b3, 0.0],
            [0.0, c1, 0.0, c2, 0.0, c3],
            [c1, b1, c2, b2, c3, b3],
        ];
        Ok(Tri3Geom {
            conn: [n1, n2, n3],
            area,
            b_mat,
        })
    };

    if elements.len() >= 512 {
        elements.par_iter().enumerate().map(compute_one).collect()
    } else {
        elements.iter().enumerate().map(compute_one).collect()
    }
}

/// Compute element stiffness matrices for `TRI3` elements: `ke = t * area * B^T D B`.
pub fn tri3_stiffness_blocks(
    geoms: &[Tri3Geom],
    d_mat: &[[f64; 3]; 3],
    thickness: f64,
) -> Vec<([usize; 6], [[f64; 6]; 6])> {
    let build_one = |g: &Tri3Geom| {
        let scale = thickness * g.area;
        // DB = D * B (3x6)
        let mut db = [[0.0_f64; 6]; 3];
        for r in 0..3 {
            for c in 0..6 {
                db[r][c] = d_mat[r][0] * g.b_mat[0][c]
                    + d_mat[r][1] * g.b_mat[1][c]
                    + d_mat[r][2] * g.b_mat[2][c];
            }
        }
        let mut ke = [[0.0_f64; 6]; 6];
        for a in 0..6 {
            for b in a..6 {
                let val = scale
                    * (g.b_mat[0][a] * db[0][b]
                        + g.b_mat[1][a] * db[1][b]
                        + g.b_mat[2][a] * db[2][b]);
                ke[a][b] = val;
                ke[b][a] = val;
            }
        }
        let [n1, n2, n3] = g.conn;
        ([2 * n1, 2 * n1 + 1, 2 * n2, 2 * n2 + 1, 2 * n3, 2 * n3 + 1], ke)
    };

    if geoms.len() >= 512 {
        geoms.par_iter().map(build_one).collect()
    } else {
        geoms.iter().map(build_one).collect()
    }
}

/// Compute `TRI3` consistent/hybrid mass blocks or lumped diagonals.
pub fn tri3_mass_blocks(
    geoms: &[Tri3Geom],
    rho: f64,
    thickness: f64,
    mass_type: MassType,
) -> Vec<([usize; 6], [[f64; 6]; 6])> {
    geoms
        .iter()
        .map(|g| {
            let m_e = rho * thickness * g.area;
            let [n1, n2, n3] = g.conn;
            let dofs = [2 * n1, 2 * n1 + 1, 2 * n2, 2 * n2 + 1, 2 * n3, 2 * n3 + 1];
            let mut me = [[0.0_f64; 6]; 6];
            match mass_type {
                MassType::Lumped => {
                    let diag = m_e / 3.0;
                    for (i, row) in me.iter_mut().enumerate() {
                        row[i] = diag;
                    }
                }
                MassType::Consistent => {
                    let c = m_e / 12.0;
                    for a in 0..3 {
                        for b in 0..3 {
                            let fac = if a == b { 2.0 * c } else { c };
                            me[2 * a][2 * b] = fac;
                            me[2 * a + 1][2 * b + 1] = fac;
                        }
                    }
                }
                MassType::Hybrid => {
                    let c = 0.5 * (m_e / 12.0);
                    let lump = 0.5 * (m_e / 3.0);
                    for a in 0..3 {
                        for b in 0..3 {
                            let fac = if a == b { 2.0 * c + lump } else { c };
                            me[2 * a][2 * b] = fac;
                            me[2 * a + 1][2 * b + 1] = fac;
                        }
                    }
                }
            }
            (dofs, me)
        })
        .collect()
}

/// 2D stress/strain post-processing output (SI units: strain dimensionless, stress in Pa).
pub struct Post2D {
    pub elem_eps: Vec<[f64; 3]>,
    pub elem_sigma: Vec<[f64; 3]>,
    pub elem_vm: Vec<f64>,
    pub nodal_eps: Vec<[f64; 3]>,
    pub nodal_sigma: Vec<[f64; 3]>,
    pub nodal_vm: Vec<f64>,
}

/// Recover element and area-weighted nodal strains, stresses, and von Mises for `TRI3`.
pub fn postprocess_tri3(
    n_nodes: usize,
    geoms: &[Tri3Geom],
    u: &[f64],
    d_mat: &[[f64; 3]; 3],
    nu: f64,
    mode: PlaneMode,
) -> Post2D {
    let n_elems = geoms.len();
    let mut elem_eps = Vec::with_capacity(n_elems);
    let mut elem_sigma = Vec::with_capacity(n_elems);
    let mut elem_vm = Vec::with_capacity(n_elems);

    let mut nodal_eps_sum = vec![[0.0_f64; 3]; n_nodes];
    let mut nodal_sig_sum = vec![[0.0_f64; 3]; n_nodes];
    let mut nodal_w = vec![0.0_f64; n_nodes];

    for g in geoms {
        let [n1, n2, n3] = g.conn;
        let ue = [
            u[2 * n1],
            u[2 * n1 + 1],
            u[2 * n2],
            u[2 * n2 + 1],
            u[2 * n3],
            u[2 * n3 + 1],
        ];
        let mut eps = [0.0_f64; 3];
        for r in 0..3 {
            let mut s = 0.0;
            for c in 0..6 {
                s += g.b_mat[r][c] * ue[c];
            }
            eps[r] = s;
        }
        let mut sig = [0.0_f64; 3];
        for r in 0..3 {
            sig[r] = d_mat[r][0] * eps[0] + d_mat[r][1] * eps[1] + d_mat[r][2] * eps[2];
        }
        let vm = von_mises_2d(sig[0], sig[1], sig[2], nu, mode);
        elem_eps.push(eps);
        elem_sigma.push(sig);
        elem_vm.push(vm);

        let w = g.area;
        for &ni in &g.conn {
            nodal_w[ni] += w;
            for k in 0..3 {
                nodal_eps_sum[ni][k] += w * eps[k];
                nodal_sig_sum[ni][k] += w * sig[k];
            }
        }
    }

    let mut nodal_eps = vec![[0.0_f64; 3]; n_nodes];
    let mut nodal_sigma = vec![[0.0_f64; 3]; n_nodes];
    let mut nodal_vm = vec![0.0_f64; n_nodes];
    for i in 0..n_nodes {
        if nodal_w[i] > 0.0 {
            let inv_w = 1.0 / nodal_w[i];
            for k in 0..3 {
                nodal_eps[i][k] = nodal_eps_sum[i][k] * inv_w;
                nodal_sigma[i][k] = nodal_sig_sum[i][k] * inv_w;
            }
            nodal_vm[i] = von_mises_2d(
                nodal_sigma[i][0],
                nodal_sigma[i][1],
                nodal_sigma[i][2],
                nu,
                mode,
            );
        }
    }

    Post2D {
        elem_eps,
        elem_sigma,
        elem_vm,
        nodal_eps,
        nodal_sigma,
        nodal_vm,
    }
}

/// Bilinear QUAD4 shape functions and natural derivatives at `(xi, eta)`.
/// Node order: `(-1,-1), (1,-1), (1,1), (-1,1)` (CCW).
#[inline]
fn quad4_shape(xi: f64, eta: f64) -> ([f64; 4], [f64; 4], [f64; 4]) {
    let n = [
        0.25 * (1.0 - xi) * (1.0 - eta),
        0.25 * (1.0 + xi) * (1.0 - eta),
        0.25 * (1.0 + xi) * (1.0 + eta),
        0.25 * (1.0 - xi) * (1.0 + eta),
    ];
    let dn_dxi = [
        -0.25 * (1.0 - eta),
        0.25 * (1.0 - eta),
        0.25 * (1.0 + eta),
        -0.25 * (1.0 + eta),
    ];
    let dn_deta = [
        -0.25 * (1.0 - xi),
        -0.25 * (1.0 + xi),
        0.25 * (1.0 + xi),
        0.25 * (1.0 - xi),
    ];
    (n, dn_dxi, dn_deta)
}

const QUAD4_GP: [(f64, f64); 4] = [
    (-INV_SQRT3, -INV_SQRT3),
    (INV_SQRT3, -INV_SQRT3),
    (INV_SQRT3, INV_SQRT3),
    (-INV_SQRT3, INV_SQRT3),
];

/// Precomputed 2x2 Gauss-point geometry for a 4-node bilinear quadrilateral (`QUAD4`).
#[derive(Clone, Debug)]
pub struct Quad4Geom {
    pub conn: [usize; 4],
    pub gp_det_j: [f64; 4],
    pub gp_b: [[[f64; 8]; 3]; 4],
    pub gp_n: [[f64; 4]; 4],
}

/// Validate and compute `QUAD4` 2x2 Gauss-Legendre Jacobians and B-matrices.
pub fn prepare_quad4_elements(
    nodes: &[[f64; 2]],
    elements: &[[usize; 4]],
) -> Result<Vec<Quad4Geom>, FemError> {
    let n_nodes = nodes.len();
    let compute_one = |(e_idx, &raw): (usize, &[usize; 4])| -> Result<Quad4Geom, FemError> {
        let mut conn = raw;
        for &ni in &conn {
            if ni >= n_nodes {
                return Err(FemError::InvalidInput(format!(
                    "QUAD4 element {e_idx} node index {ni} out of range (n_nodes={n_nodes})"
                )));
            }
        }
        for a in 0..4 {
            for b in (a + 1)..4 {
                if conn[a] == conn[b] {
                    return Err(FemError::DegenerateElement(format!(
                        "QUAD4 element {e_idx} has duplicate vertex indices"
                    )));
                }
            }
        }

        // Check orientation at center (0, 0); if strictly CW, flip winding [0, 3, 2, 1].
        struct QuadEval {
            det: f64,
            j: [[f64; 2]; 2],
            n: [f64; 4],
            dn_dxi: [f64; 4],
            dn_deta: [f64; 4],
        }
        let eval_det_at = |c: &[usize; 4], xi: f64, eta: f64| -> QuadEval {
            let (n, dn_dxi, dn_deta) = quad4_shape(xi, eta);
            let mut j = [[0.0_f64; 2]; 2];
            for k in 0..4 {
                let [xk, yk] = nodes[c[k]];
                j[0][0] += dn_dxi[k] * xk;
                j[0][1] += dn_dxi[k] * yk;
                j[1][0] += dn_deta[k] * xk;
                j[1][1] += dn_deta[k] * yk;
            }
            let det = j[0][0] * j[1][1] - j[0][1] * j[1][0];
            QuadEval {
                det,
                j,
                n,
                dn_dxi,
                dn_deta,
            }
        };

        let det_center = eval_det_at(&conn, 0.0, 0.0).det;
        if det_center < 0.0 {
            conn.swap(1, 3);
        }

        let mut max_edge_sq = 0.0_f64;
        for k in 0..4 {
            let [xa, ya] = nodes[conn[k]];
            let [xb, yb] = nodes[conn[(k + 1) % 4]];
            let esq = (xb - xa).powi(2) + (yb - ya).powi(2);
            if esq > max_edge_sq {
                max_edge_sq = esq;
            }
        }
        if !max_edge_sq.is_finite() || max_edge_sq <= 1e-30 {
            return Err(FemError::DegenerateElement(format!(
                "QUAD4 element {e_idx} has zero-length or non-finite edges"
            )));
        }
        let min_det_tol = (1e-12 * max_edge_sq).max(1e-18);

        // Because detJ(xi, eta) of a bilinear 2D quad is linear in xi and eta, its minimum on [-1, 1]^2
        // occurs strictly at one of the 4 natural corners (-1,-1), (1,-1), (1,1), (-1,1).
        // Enforcing detJ > min_det_tol at all 4 corners guarantees strict convexity and bijectivity everywhere!
        for (c_idx, &(c_xi, c_eta)) in [(-1.0, -1.0), (1.0, -1.0), (1.0, 1.0), (-1.0, 1.0)].iter().enumerate() {
            let det_c = eval_det_at(&conn, c_xi, c_eta).det;
            if !det_c.is_finite() || det_c <= min_det_tol {
                return Err(FemError::DegenerateElement(format!(
                    "QUAD4 element {e_idx} is non-convex or inverted (corner {c_idx} detJ={det_c:.3e})"
                )));
            }
        }

        let mut gp_det_j = [0.0_f64; 4];
        let mut gp_b = [[[0.0_f64; 8]; 3]; 4];
        let mut gp_n = [[0.0_f64; 4]; 4];

        for (gp_i, &(xi, eta)) in QUAD4_GP.iter().enumerate() {
            let QuadEval {
                det,
                j,
                n,
                dn_dxi,
                dn_deta,
            } = eval_det_at(&conn, xi, eta);
            if !det.is_finite() || det <= min_det_tol {
                return Err(FemError::DegenerateElement(format!(
                    "QUAD4 element {e_idx} has non-positive Jacobian detJ={det:.3e} at Gauss point {gp_i}"
                )));
            }
            let inv_det = 1.0 / det;
            gp_det_j[gp_i] = det;
            gp_n[gp_i] = n;
            for k in 0..4 {
                let dn_dx = (j[1][1] * dn_dxi[k] - j[0][1] * dn_deta[k]) * inv_det;
                let dn_dy = (-j[1][0] * dn_dxi[k] + j[0][0] * dn_deta[k]) * inv_det;
                gp_b[gp_i][0][2 * k] = dn_dx;
                gp_b[gp_i][1][2 * k + 1] = dn_dy;
                gp_b[gp_i][2][2 * k] = dn_dy;
                gp_b[gp_i][2][2 * k + 1] = dn_dx;
            }
        }

        Ok(Quad4Geom {
            conn,
            gp_det_j,
            gp_b,
            gp_n,
        })
    };

    if elements.len() >= 256 {
        elements.par_iter().enumerate().map(compute_one).collect()
    } else {
        elements.iter().enumerate().map(compute_one).collect()
    }
}

/// Compute `QUAD4` element stiffness matrices using 2x2 Gauss quadrature.
pub fn quad4_stiffness_blocks(
    geoms: &[Quad4Geom],
    d_mat: &[[f64; 3]; 3],
    thickness: f64,
) -> Vec<([usize; 8], [[f64; 8]; 8])> {
    let build_one = |g: &Quad4Geom| {
        let mut ke = [[0.0_f64; 8]; 8];
        for gp_i in 0..4 {
            let scale = thickness * g.gp_det_j[gp_i];
            let b_mat = &g.gp_b[gp_i];
            let mut db = [[0.0_f64; 8]; 3];
            for r in 0..3 {
                for c in 0..8 {
                    db[r][c] = d_mat[r][0] * b_mat[0][c]
                        + d_mat[r][1] * b_mat[1][c]
                        + d_mat[r][2] * b_mat[2][c];
                }
            }
            for a in 0..8 {
                for b in a..8 {
                    let val = scale
                        * (b_mat[0][a] * db[0][b]
                            + b_mat[1][a] * db[1][b]
                            + b_mat[2][a] * db[2][b]);
                    ke[a][b] += val;
                }
            }
        }
        for a in 0..8 {
            for b in (a + 1)..8 {
                ke[b][a] = ke[a][b];
            }
        }
        let [n0, n1, n2, n3] = g.conn;
        (
            [
                2 * n0,
                2 * n0 + 1,
                2 * n1,
                2 * n1 + 1,
                2 * n2,
                2 * n2 + 1,
                2 * n3,
                2 * n3 + 1,
            ],
            ke,
        )
    };

    if geoms.len() >= 256 {
        geoms.par_iter().map(build_one).collect()
    } else {
        geoms.iter().map(build_one).collect()
    }
}

/// Compute `QUAD4` consistent, lumped (row-sum), or hybrid mass blocks.
pub fn quad4_mass_blocks(
    geoms: &[Quad4Geom],
    rho: f64,
    thickness: f64,
    mass_type: MassType,
) -> Vec<([usize; 8], [[f64; 8]; 8])> {
    geoms
        .iter()
        .map(|g| {
            let mut m_cons = [[0.0_f64; 8]; 8];
            let mut m_lump = [0.0_f64; 4];
            for gp_i in 0..4 {
                let w = rho * thickness * g.gp_det_j[gp_i];
                let n = &g.gp_n[gp_i];
                for a in 0..4 {
                    m_lump[a] += w * n[a];
                    for b in 0..4 {
                        let val = w * n[a] * n[b];
                        m_cons[2 * a][2 * b] += val;
                        m_cons[2 * a + 1][2 * b + 1] += val;
                    }
                }
            }
            let mut me = [[0.0_f64; 8]; 8];
            match mass_type {
                MassType::Consistent => me = m_cons,
                MassType::Lumped => {
                    for a in 0..4 {
                        me[2 * a][2 * a] = m_lump[a];
                        me[2 * a + 1][2 * a + 1] = m_lump[a];
                    }
                }
                MassType::Hybrid => {
                    for a in 0..8 {
                        for b in 0..8 {
                            me[a][b] = 0.5 * m_cons[a][b];
                        }
                    }
                    for a in 0..4 {
                        me[2 * a][2 * a] += 0.5 * m_lump[a];
                        me[2 * a + 1][2 * a + 1] += 0.5 * m_lump[a];
                    }
                }
            }
            let [n0, n1, n2, n3] = g.conn;
            (
                [
                    2 * n0,
                    2 * n0 + 1,
                    2 * n1,
                    2 * n1 + 1,
                    2 * n2,
                    2 * n2 + 1,
                    2 * n3,
                    2 * n3 + 1,
                ],
                me,
            )
        })
        .collect()
}

/// Recover element mean and Barlow-point extrapolated nodal strains/stresses for `QUAD4`.
pub fn postprocess_quad4(
    n_nodes: usize,
    geoms: &[Quad4Geom],
    u: &[f64],
    d_mat: &[[f64; 3]; 3],
    nu: f64,
    mode: PlaneMode,
) -> Post2D {
    const NODE_NAT: [(f64, f64); 4] = [(-1.0, -1.0), (1.0, -1.0), (1.0, 1.0), (-1.0, 1.0)];
    let mut extrap = [[0.0_f64; 4]; 4];
    for (k, &(xn, yn)) in NODE_NAT.iter().enumerate() {
        let rn = xn * SQRT3;
        let sn = yn * SQRT3;
        extrap[k][0] = 0.25 * (1.0 - rn) * (1.0 - sn);
        extrap[k][1] = 0.25 * (1.0 + rn) * (1.0 - sn);
        extrap[k][2] = 0.25 * (1.0 + rn) * (1.0 + sn);
        extrap[k][3] = 0.25 * (1.0 - rn) * (1.0 + sn);
    }

    let n_elems = geoms.len();
    let mut elem_eps = Vec::with_capacity(n_elems);
    let mut elem_sigma = Vec::with_capacity(n_elems);
    let mut elem_vm = Vec::with_capacity(n_elems);

    let mut nodal_eps_sum = vec![[0.0_f64; 3]; n_nodes];
    let mut nodal_sig_sum = vec![[0.0_f64; 3]; n_nodes];
    let mut nodal_cnt = vec![0.0_f64; n_nodes];

    for g in geoms {
        let [n0, n1, n2, n3] = g.conn;
        let ue = [
            u[2 * n0],
            u[2 * n0 + 1],
            u[2 * n1],
            u[2 * n1 + 1],
            u[2 * n2],
            u[2 * n2 + 1],
            u[2 * n3],
            u[2 * n3 + 1],
        ];
        let mut gp_eps = [[0.0_f64; 3]; 4];
        let mut gp_sig = [[0.0_f64; 3]; 4];
        let mut mean_eps = [0.0_f64; 3];
        let mut mean_sig = [0.0_f64; 3];

        for gp_i in 0..4 {
            let b_mat = &g.gp_b[gp_i];
            for r in 0..3 {
                let mut s = 0.0;
                for c in 0..8 {
                    s += b_mat[r][c] * ue[c];
                }
                gp_eps[gp_i][r] = s;
                mean_eps[r] += 0.25 * s;
            }
            for r in 0..3 {
                let s = d_mat[r][0] * gp_eps[gp_i][0]
                    + d_mat[r][1] * gp_eps[gp_i][1]
                    + d_mat[r][2] * gp_eps[gp_i][2];
                gp_sig[gp_i][r] = s;
                mean_sig[r] += 0.25 * s;
            }
        }

        elem_eps.push(mean_eps);
        elem_sigma.push(mean_sig);
        elem_vm.push(von_mises_2d(
            mean_sig[0],
            mean_sig[1],
            mean_sig[2],
            nu,
            mode,
        ));

        for (loc_i, &ni) in g.conn.iter().enumerate() {
            nodal_cnt[ni] += 1.0;
            for gp_i in 0..4 {
                let w = extrap[loc_i][gp_i];
                for c in 0..3 {
                    nodal_eps_sum[ni][c] += w * gp_eps[gp_i][c];
                    nodal_sig_sum[ni][c] += w * gp_sig[gp_i][c];
                }
            }
        }
    }

    let mut nodal_eps = vec![[0.0_f64; 3]; n_nodes];
    let mut nodal_sigma = vec![[0.0_f64; 3]; n_nodes];
    let mut nodal_vm = vec![0.0_f64; n_nodes];
    for i in 0..n_nodes {
        if nodal_cnt[i] > 0.0 {
            let inv_c = 1.0 / nodal_cnt[i];
            for c in 0..3 {
                nodal_eps[i][c] = nodal_eps_sum[i][c] * inv_c;
                nodal_sigma[i][c] = nodal_sig_sum[i][c] * inv_c;
            }
            nodal_vm[i] = von_mises_2d(
                nodal_sigma[i][0],
                nodal_sigma[i][1],
                nodal_sigma[i][2],
                nu,
                mode,
            );
        }
    }

    Post2D {
        elem_eps,
        elem_sigma,
        elem_vm,
        nodal_eps,
        nodal_sigma,
        nodal_vm,
    }
}

/// Precomputed geometry and gradients for a 4-node linear 3D tetrahedron (`TET4`).
#[derive(Clone, Debug)]
pub struct Tet4Geom {
    pub conn: [usize; 4],
    pub volume: f64,
    /// Shape function spatial gradients `[dNa/dx, dNa/dy, dNa/dz]` for `a = 0..4`.
    pub grads: [[f64; 3]; 4],
}

/// Validate and compute `TET4` element volumes and shape-function gradients.
pub fn prepare_tet4_elements(
    nodes: &[[f64; 3]],
    elements: &[[usize; 4]],
) -> Result<Vec<Tet4Geom>, FemError> {
    let n_nodes = nodes.len();
    let compute_one = |(e_idx, &raw): (usize, &[usize; 4])| -> Result<Tet4Geom, FemError> {
        let mut conn = raw;
        for &ni in &conn {
            if ni >= n_nodes {
                return Err(FemError::InvalidInput(format!(
                    "TET4 element {e_idx} node index {ni} out of range (n_nodes={n_nodes})"
                )));
            }
        }
        for a in 0..4 {
            for b in (a + 1)..4 {
                if conn[a] == conn[b] {
                    return Err(FemError::DegenerateElement(format!(
                        "TET4 element {e_idx} has duplicate vertex indices"
                    )));
                }
            }
        }

        let p0 = nodes[conn[0]];
        let mut p1 = nodes[conn[1]];
        let mut p2 = nodes[conn[2]];
        let mut p3 = nodes[conn[3]];

        // Edge matrix columns: e1 = p1 - p0, e2 = p2 - p0, e3 = p3 - p0
        let det_of = |a: [f64; 3], b: [f64; 3], c: [f64; 3]| -> f64 {
            a[0] * (b[1] * c[2] - b[2] * c[1])
                - b[0] * (a[1] * c[2] - a[2] * c[1])
                + c[0] * (a[1] * b[2] - a[2] * b[1])
        };

        let e1 = [p1[0] - p0[0], p1[1] - p0[1], p1[2] - p0[2]];
        let mut e2 = [p2[0] - p0[0], p2[1] - p0[1], p2[2] - p0[2]];
        let mut e3 = [p3[0] - p0[0], p3[1] - p0[1], p3[2] - p0[2]];
        let mut det6 = det_of(e1, e2, e3);
        if det6 < 0.0 {
            conn.swap(2, 3);
            std::mem::swap(&mut p2, &mut p3);
            std::mem::swap(&mut e2, &mut e3);
            det6 = -det6;
        }
        let _ = &mut p1;
        let volume = det6 / 6.0;
        let mut max_edge_sq = 0.0_f64;
        let pts = [p0, p1, p2, p3];
        for a in 0..4 {
            for b in (a + 1)..4 {
                let dx = pts[b][0] - pts[a][0];
                let dy = pts[b][1] - pts[a][1];
                let dz = pts[b][2] - pts[a][2];
                let esq = dx * dx + dy * dy + dz * dz;
                if esq > max_edge_sq {
                    max_edge_sq = esq;
                }
            }
        }
        let max_edge_cubed = max_edge_sq * max_edge_sq.sqrt();
        if !volume.is_finite()
            || !max_edge_cubed.is_finite()
            || volume <= 1e-24
            || volume <= 1e-15 * max_edge_cubed
        {
            return Err(FemError::DegenerateElement(format!(
                "TET4 element {e_idx} is degenerate (zero or coplanar volume)"
            )));
        }

        // Rows of J^{-1} (where J has columns e1, e2, e3) give gradients of N1, N2, N3:
        // grad N1 = (e2 x e3) / det6, grad N2 = (e3 x e1) / det6, grad N3 = (e1 x e2) / det6
        let inv_det = 1.0 / det6;
        let cross = |u: [f64; 3], v: [f64; 3]| -> [f64; 3] {
            [
                (u[1] * v[2] - u[2] * v[1]) * inv_det,
                (u[2] * v[0] - u[0] * v[2]) * inv_det,
                (u[0] * v[1] - u[1] * v[0]) * inv_det,
            ]
        };
        let g1 = cross(e2, e3);
        let g2 = cross(e3, e1);
        let g3 = cross(e1, e2);
        let g0 = [-(g1[0] + g2[0] + g3[0]), -(g1[1] + g2[1] + g3[1]), -(g1[2] + g2[2] + g3[2])];

        Ok(Tet4Geom {
            conn,
            volume,
            grads: [g0, g1, g2, g3],
        })
    };

    if elements.len() >= 256 {
        elements.par_iter().enumerate().map(compute_one).collect()
    } else {
        elements.iter().enumerate().map(compute_one).collect()
    }
}

/// Build the 6x12 strain-displacement matrix `B` for a `TET4` element.
#[inline]
fn tet4_b_matrix(grads: &[[f64; 3]; 4]) -> [[f64; 12]; 6] {
    let mut b = [[0.0_f64; 12]; 6];
    for (a, &[gx, gy, gz]) in grads.iter().enumerate() {
        let c = 3 * a;
        b[0][c] = gx; // eps_xx
        b[1][c + 1] = gy; // eps_yy
        b[2][c + 2] = gz; // eps_zz
        b[3][c] = gy; // gamma_xy
        b[3][c + 1] = gx;
        b[4][c + 1] = gz; // gamma_yz
        b[4][c + 2] = gy;
        b[5][c] = gz; // gamma_zx
        b[5][c + 2] = gx;
    }
    b
}

/// Compute `TET4` 12x12 element stiffness matrices `ke = V * B^T D B` in parallel.
pub fn tet4_stiffness_blocks(
    geoms: &[Tet4Geom],
    d_mat: &[[f64; 6]; 6],
) -> Vec<([usize; 12], [[f64; 12]; 12])> {
    let build_one = |g: &Tet4Geom| {
        let b_mat = tet4_b_matrix(&g.grads);
        let mut db = [[0.0_f64; 12]; 6];
        for r in 0..6 {
            for c in 0..12 {
                let mut s = 0.0;
                for k in 0..6 {
                    s += d_mat[r][k] * b_mat[k][c];
                }
                db[r][c] = s;
            }
        }
        let mut ke = [[0.0_f64; 12]; 12];
        for a in 0..12 {
            for b in a..12 {
                let mut s = 0.0;
                for r in 0..6 {
                    s += b_mat[r][a] * db[r][b];
                }
                let val = g.volume * s;
                ke[a][b] = val;
                ke[b][a] = val;
            }
        }
        let [n0, n1, n2, n3] = g.conn;
        (
            [
                3 * n0,
                3 * n0 + 1,
                3 * n0 + 2,
                3 * n1,
                3 * n1 + 1,
                3 * n1 + 2,
                3 * n2,
                3 * n2 + 1,
                3 * n2 + 2,
                3 * n3,
                3 * n3 + 1,
                3 * n3 + 2,
            ],
            ke,
        )
    };

    if geoms.len() >= 256 {
        geoms.par_iter().map(build_one).collect()
    } else {
        geoms.iter().map(build_one).collect()
    }
}

/// Compute `TET4` 12x12 consistent, lumped, or hybrid element mass matrices.
pub fn tet4_mass_blocks(
    geoms: &[Tet4Geom],
    rho: f64,
    mass_type: MassType,
) -> Vec<([usize; 12], [[f64; 12]; 12])> {
    geoms
        .iter()
        .map(|g| {
            let m_e = rho * g.volume;
            let mut me = [[0.0_f64; 12]; 12];
            match mass_type {
                MassType::Lumped => {
                    let diag = m_e * 0.25;
                    for (i, row) in me.iter_mut().enumerate() {
                        row[i] = diag;
                    }
                }
                MassType::Consistent => {
                    let c = m_e / 20.0;
                    for a in 0..4 {
                        for b in 0..4 {
                            let fac = if a == b { 2.0 * c } else { c };
                            for comp in 0..3 {
                                me[3 * a + comp][3 * b + comp] = fac;
                            }
                        }
                    }
                }
                MassType::Hybrid => {
                    let c = 0.5 * (m_e / 20.0);
                    let lump = 0.5 * (m_e * 0.25);
                    for a in 0..4 {
                        for b in 0..4 {
                            let fac = if a == b { 2.0 * c + lump } else { c };
                            for comp in 0..3 {
                                me[3 * a + comp][3 * b + comp] = fac;
                            }
                        }
                    }
                }
            }
            let [n0, n1, n2, n3] = g.conn;
            (
                [
                    3 * n0,
                    3 * n0 + 1,
                    3 * n0 + 2,
                    3 * n1,
                    3 * n1 + 1,
                    3 * n1 + 2,
                    3 * n2,
                    3 * n2 + 1,
                    3 * n2 + 2,
                    3 * n3,
                    3 * n3 + 1,
                    3 * n3 + 2,
                ],
                me,
            )
        })
        .collect()
}

/// 3D stress/strain post-processing output (SI units: strain dimensionless, stress in Pa).
pub struct Post3D {
    pub elem_eps: Vec<[f64; 6]>,
    pub elem_sigma: Vec<[f64; 6]>,
    pub elem_vm: Vec<f64>,
    pub nodal_eps: Vec<[f64; 6]>,
    pub nodal_sigma: Vec<[f64; 6]>,
    pub nodal_vm: Vec<f64>,
}

/// Recover element and volume-weighted nodal 3D strains, stresses, and von Mises for `TET4`.
pub fn postprocess_tet4(
    n_nodes: usize,
    geoms: &[Tet4Geom],
    u: &[f64],
    d_mat: &[[f64; 6]; 6],
) -> Post3D {
    let n_elems = geoms.len();
    let mut elem_eps = Vec::with_capacity(n_elems);
    let mut elem_sigma = Vec::with_capacity(n_elems);
    let mut elem_vm = Vec::with_capacity(n_elems);

    let mut nodal_eps_sum = vec![[0.0_f64; 6]; n_nodes];
    let mut nodal_sig_sum = vec![[0.0_f64; 6]; n_nodes];
    let mut nodal_vol = vec![0.0_f64; n_nodes];

    for g in geoms {
        let [n0, n1, n2, n3] = g.conn;
        let ue = [
            u[3 * n0],
            u[3 * n0 + 1],
            u[3 * n0 + 2],
            u[3 * n1],
            u[3 * n1 + 1],
            u[3 * n1 + 2],
            u[3 * n2],
            u[3 * n2 + 1],
            u[3 * n2 + 2],
            u[3 * n3],
            u[3 * n3 + 1],
            u[3 * n3 + 2],
        ];
        let b_mat = tet4_b_matrix(&g.grads);
        let mut eps = [0.0_f64; 6];
        for r in 0..6 {
            let mut s = 0.0;
            for c in 0..12 {
                s += b_mat[r][c] * ue[c];
            }
            eps[r] = s;
        }
        let mut sig = [0.0_f64; 6];
        for r in 0..6 {
            let mut s = 0.0;
            for k in 0..6 {
                s += d_mat[r][k] * eps[k];
            }
            sig[r] = s;
        }
        let vm = von_mises_3d(sig);
        elem_eps.push(eps);
        elem_sigma.push(sig);
        elem_vm.push(vm);

        let w = g.volume;
        for &ni in &g.conn {
            nodal_vol[ni] += w;
            for c in 0..6 {
                nodal_eps_sum[ni][c] += w * eps[c];
                nodal_sig_sum[ni][c] += w * sig[c];
            }
        }
    }

    let mut nodal_eps = vec![[0.0_f64; 6]; n_nodes];
    let mut nodal_sigma = vec![[0.0_f64; 6]; n_nodes];
    let mut nodal_vm = vec![0.0_f64; n_nodes];
    for i in 0..n_nodes {
        if nodal_vol[i] > 0.0 {
            let inv_w = 1.0 / nodal_vol[i];
            for c in 0..6 {
                nodal_eps[i][c] = nodal_eps_sum[i][c] * inv_w;
                nodal_sigma[i][c] = nodal_sig_sum[i][c] * inv_w;
            }
            nodal_vm[i] = von_mises_3d(nodal_sigma[i]);
        }
    }

    Post3D {
        elem_eps,
        elem_sigma,
        elem_vm,
        nodal_eps,
        nodal_sigma,
        nodal_vm,
    }
}
