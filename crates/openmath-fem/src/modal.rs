use std::f64::consts::TAU;

use rayon::prelude::*;

use crate::solver::{SkylineCholesky, dot_slice, norm2, rcm_ordering, skyline_profile_stats, solve_pcg};
use crate::sparse::CsrMatrix;
use crate::FemError;

/// Cyclic Jacobi eigensolver for a real symmetric `n x n` matrix (row-major).
///
/// Returns `(eigenvalues, eigenvectors)` sorted in ascending order of eigenvalues.
/// `eigenvectors` is stored row-major (`v[row * n + col]` is component `row` of eigenvector `col`).
pub fn jacobi_symmetric_eigen(a_in: &[f64], n: usize) -> (Vec<f64>, Vec<f64>) {
    if n == 0 {
        return (Vec::new(), Vec::new());
    }
    let mut a = a_in.to_vec();
    // Enforce exact symmetry
    for i in 0..n {
        for j in (i + 1)..n {
            let avg = 0.5 * (a[i * n + j] + a[j * n + i]);
            a[i * n + j] = avg;
            a[j * n + i] = avg;
        }
    }

    let mut v = vec![0.0_f64; n * n];
    for i in 0..n {
        v[i * n + i] = 1.0;
    }

    let max_sweeps = 80usize;
    for _sweep in 0..max_sweeps {
        let mut max_off = 0.0_f64;
        let mut max_diag = 0.0_f64;
        for i in 0..n {
            let d = a[i * n + i].abs();
            if d > max_diag {
                max_diag = d;
            }
            for j in (i + 1)..n {
                let off = a[i * n + j].abs();
                if off > max_off {
                    max_off = off;
                }
            }
        }
        if max_off <= 1e-14 * max_diag.max(1.0) {
            break;
        }

        let thresh = max_off * 1e-3;
        for p in 0..n {
            for q in (p + 1)..n {
                let apq = a[p * n + q];
                if apq.abs() <= thresh && apq.abs() <= 1e-15 * max_diag.max(1.0) {
                    continue;
                }
                if apq == 0.0 {
                    continue;
                }
                let app = a[p * n + p];
                let aqq = a[q * n + q];
                let tau = (aqq - app) / (2.0 * apq);
                let t = if tau >= 0.0 {
                    1.0 / (tau + (1.0 + tau * tau).sqrt())
                } else {
                    -1.0 / (-tau + (1.0 + tau * tau).sqrt())
                };
                let c = 1.0 / (1.0 + t * t).sqrt();
                let s = t * c;

                a[p * n + p] = app - t * apq;
                a[q * n + q] = aqq + t * apq;
                a[p * n + q] = 0.0;
                a[q * n + p] = 0.0;

                for r in 0..n {
                    if r == p || r == q {
                        continue;
                    }
                    let arp = a[r * n + p];
                    let arq = a[r * n + q];
                    let nrp = c * arp - s * arq;
                    let nrq = s * arp + c * arq;
                    a[r * n + p] = nrp;
                    a[p * n + r] = nrp;
                    a[r * n + q] = nrq;
                    a[q * n + r] = nrq;
                }

                for r in 0..n {
                    let vrp = v[r * n + p];
                    let vrq = v[r * n + q];
                    v[r * n + p] = c * vrp - s * vrq;
                    v[r * n + q] = s * vrp + c * vrq;
                }
            }
        }
    }

    let mut pairs: Vec<(f64, usize)> = (0..n).map(|i| (a[i * n + i], i)).collect();
    pairs.sort_by(|x, y| x.0.total_cmp(&y.0));

    let mut eigs = Vec::with_capacity(n);
    let mut vecs = vec![0.0_f64; n * n];
    for (new_col, &(val, old_col)) in pairs.iter().enumerate() {
        eigs.push(val);
        for row in 0..n {
            vecs[row * n + new_col] = v[row * n + old_col];
        }
    }
    (eigs, vecs)
}

/// Solve small dense symmetric generalized eigenproblem `K_r * Z = lambda * M_r * Z`.
///
/// Uses spectral whitening of `M_r` (`W = V_m * D_m^{-1/2}`) to tolerate semi-definite
/// or nearly collinear subspaces cleanly. Returns `(lambdas, Z_cols)` where each element
/// of `Z_cols` is a vector of length `q` satisfying `Z^T M_r Z = I`.
fn solve_small_generalized_eigen(
    k_r: &[f64],
    m_r: &[f64],
    q: usize,
) -> Result<(Vec<f64>, Vec<Vec<f64>>), FemError> {
    let (m_eigs, v_m) = jacobi_symmetric_eigen(m_r, q);
    let max_m = m_eigs.iter().copied().fold(0.0_f64, f64::max);
    if !max_m.is_finite() || max_m <= 1e-30 {
        return Err(FemError::InvalidInput(
            "Projected mass matrix is zero or non-positive (check density rho or added masses)".to_owned(),
        ));
    }

    // Keep all positive mass directions
    let active_cols: Vec<usize> = (0..q)
        .filter(|&j| m_eigs[j] > 1e-13 * max_m)
        .collect();
    let r = active_cols.len();
    if r == 0 {
        return Err(FemError::InvalidInput(
            "Mass matrix has no positive eigenvalues on free DOFs".to_owned(),
        ));
    }

    // W is q x r: W[i, col] = V_m[i, orig] / sqrt(m_eigs[orig])
    let mut w = vec![0.0_f64; q * r];
    for (col_idx, &orig) in active_cols.iter().enumerate() {
        let inv_sqrt = 1.0 / m_eigs[orig].sqrt();
        for row in 0..q {
            w[row * r + col_idx] = v_m[row * q + orig] * inv_sqrt;
        }
    }

    // KW = K_r * W (q x r)
    let mut kw = vec![0.0_f64; q * r];
    for i in 0..q {
        for col in 0..r {
            let mut sum = 0.0_f64;
            for j in 0..q {
                sum += k_r[i * q + j] * w[j * r + col];
            }
            kw[i * r + col] = sum;
        }
    }

    // C = W^T * KW (r x r, symmetric)
    let mut c_mat = vec![0.0_f64; r * r];
    for a in 0..r {
        for b in a..r {
            let mut sum = 0.0_f64;
            for i in 0..q {
                sum += w[i * r + a] * kw[i * r + b];
            }
            c_mat[a * r + b] = sum;
            c_mat[b * r + a] = sum;
        }
    }

    let (lambdas, u_c) = jacobi_symmetric_eigen(&c_mat, r);

    // Recover Z = W * U_c as `r` column vectors of length `q`
    let mut z_cols = Vec::with_capacity(r);
    for mode in 0..r {
        let mut z = vec![0.0_f64; q];
        for i in 0..q {
            let mut sum = 0.0_f64;
            for col in 0..r {
                sum += w[i * r + col] * u_c[col * r + mode];
            }
            z[i] = sum;
        }
        z_cols.push(z);
    }

    Ok((lambdas, z_cols))
}

/// Result of generalized modal eigenproblem `K_ff * phi = omega^2 * M_ff * phi`.
pub struct ModalCoreOutcome {
    pub eigenvalues: Vec<f64>,
    pub omega_rad_s: Vec<f64>,
    pub freqs_hz: Vec<f64>,
    pub periods_s: Vec<f64>,
    /// Free-DOF mode shapes normalized to unit max amplitude (`max_i |phi_i| = 1.0`).
    pub free_modes: Vec<Vec<f64>>,
    pub max_eigen_residual: f64,
    pub iterations: usize,
    pub solver_used: &'static str,
}

enum KInvOp {
    Cholesky(SkylineCholesky),
    Pcg { k: CsrMatrix, tol: f64, max_iters: usize },
}

impl KInvOp {
    fn apply(&self, rhs: &[f64]) -> Result<Vec<f64>, FemError> {
        match self {
            Self::Cholesky(chol) => Ok(chol.solve(rhs)),
            Self::Pcg { k, tol, max_iters } => {
                let (sol, _, _) = solve_pcg(k, rhs, 1.15, *tol, *max_iters)?;
                Ok(sol)
            }
        }
    }
}

/// Deterministic xorshift64 PRNG for reproducible subspace starting vectors.
struct XorShift64(u64);

impl XorShift64 {
    fn next_f64(&mut self) -> f64 {
        let mut x = self.0;
        x ^= x << 13;
        x ^= x >> 7;
        x ^= x << 17;
        self.0 = x;
        // Map to [-1.0, 1.0]
        ((x >> 11) as f64) * (2.0 / ((1u64 << 53) as f64)) - 1.0
    }
}

/// Solve `K_ff * phi = omega^2 * M_ff * phi` for the `n_modes` lowest natural modes.
pub fn solve_generalized_modal(
    k_ff: &CsrMatrix,
    m_ff: &CsrMatrix,
    n_modes_req: usize,
    max_pcg_iters: usize,
) -> Result<ModalCoreOutcome, FemError> {
    let n = k_ff.n;
    if n == 0 {
        return Err(FemError::InvalidInput(
            "Modal analysis has no free DOFs".to_owned(),
        ));
    }
    let m_max_diag = m_ff.diag.iter().copied().fold(0.0_f64, f64::max);
    if !m_max_diag.is_finite() || m_max_diag <= 1e-30 {
        return Err(FemError::InvalidInput(
            "Mass matrix on free DOFs is zero (provide positive rho or added_masses)".to_owned(),
        ));
    }

    let n_modes = n_modes_req.clamp(1, n);

    // Small reduced systems: verify SPD stiffness via Cholesky and solve densely via exact Jacobi.
    if n <= 48 {
        let _ = SkylineCholesky::factorize(k_ff)?;
        let k_dense = k_ff.to_dense();
        let m_dense = m_ff.to_dense();
        let (lambdas, z_cols) = solve_small_generalized_eigen(&k_dense, &m_dense, n)?;
        let count = n_modes.min(lambdas.len());
        return finalize_modal_output(
            k_ff,
            m_ff,
            &lambdas[..count],
            &z_cols[..count],
            1,
            "dense_jacobi",
        );
    }

    // Factorize K_ff via RCM Skyline Cholesky when profile fits comfortably in memory.
    let (perm, inv_perm) = rcm_ordering(k_ff);
    let (col_start, total_nnz, max_bw) = skyline_profile_stats(k_ff, &perm, &inv_perm);
    let (k_inv, solver_used) = if total_nnz <= 12_000_000 && max_bw <= 1_800 {
        let chol = SkylineCholesky::factorize_with_profile(k_ff, perm, inv_perm, col_start, total_nnz)?;
        (KInvOp::Cholesky(chol), "subspace_cholesky")
    } else {
        (
            KInvOp::Pcg {
                k: k_ff.clone(),
                tol: 1e-11,
                max_iters: max_pcg_iters,
            },
            "subspace_ssor_pcg",
        )
    };

    // Subspace dimension q: wide enough to resolve clustered/repeated eigenvalues rapidly.
    let q = n.min((2 * n_modes).max(n_modes + 8).min(n_modes + 20));

    // Build initial subspace X (q vectors of length n) using Bathe's strategy:
    // 1) uniform vector (1, 1, ..., 1)
    // 2) unit impulses at DOFs with largest M_ii / K_ii
    // 3) deterministic pseudo-random vectors
    let mut ratios: Vec<(f64, usize)> = (0..n)
        .map(|i| {
            let kii = k_ff.diag[i].max(1e-30);
            let mii = m_ff.diag[i].max(0.0);
            (mii / kii, i)
        })
        .collect();
    ratios.sort_by(|a, b| b.0.total_cmp(&a.0));

    let mut x_basis: Vec<Vec<f64>> = Vec::with_capacity(q);
    // Vector 0: constant vector
    x_basis.push(vec![1.0_f64; n]);

    let n_peak = (q - 1).min(ratios.len()).min(n_modes + 4);
    for &(_, dof_idx) in ratios.iter().take(n_peak) {
        let mut v = vec![0.0_f64; n];
        v[dof_idx] = 1.0;
        x_basis.push(v);
    }

    let mut rng = XorShift64(0x9E37_79B9_7F4A_7C15);
    while x_basis.len() < q {
        let v: Vec<f64> = (0..n).map(|_| rng.next_f64()).collect();
        x_basis.push(v);
    }

    // M-orthonormalize initial basis (two-pass Modified Gram-Schmidt).
    orthonormalize_m(m_ff, &mut x_basis, &mut rng);

    let max_subspace_iters = 60usize;
    let mut prev_lambdas = vec![0.0_f64; n_modes];
    let mut cur_lambdas = vec![0.0_f64; n_modes];
    let mut iters_done = 0usize;

    for iter in 1..=max_subspace_iters {
        iters_done = iter;

        // Y_j = M * X_j
        let y_vecs: Vec<Vec<f64>> = x_basis.iter().map(|xj| m_ff.mul_vec(xj)).collect();

        // X_bar_j = K^{-1} * Y_j (parallel across subspace vectors for medium/large meshes)
        let mut x_bar: Vec<Vec<f64>> = if n >= 400 && x_basis.len() >= 4 {
            y_vecs
                .par_iter()
                .map(|yj| k_inv.apply(yj))
                .collect::<Result<Vec<_>, _>>()?
        } else {
            y_vecs
                .iter()
                .map(|yj| k_inv.apply(yj))
                .collect::<Result<Vec<_>, _>>()?
        };

        // M-orthonormalize X_bar -> Q so Q^T M Q = I (avoids (lambda_q / lambda_1)^2 squaring).
        // Stop immediately when M is positive semi-definite (rank(M) < q, e.g. rho=0 + concentrated masses)
        // and random vectors no longer expand the M-orthonormal subspace.
        orthonormalize_m(m_ff, &mut x_bar, &mut rng);
        let mut fill_attempts = 0usize;
        while x_bar.len() < q && fill_attempts < 8 {
            let prev_len = x_bar.len();
            let v: Vec<f64> = (0..n).map(|_| rng.next_f64()).collect();
            x_bar.push(v);
            orthonormalize_m(m_ff, &mut x_bar, &mut rng);
            if x_bar.len() <= prev_len {
                fill_attempts += 1;
                if fill_attempts >= 2 {
                    break;
                }
            }
        }
        let cur_q = x_bar.len();
        if cur_q < n_modes {
            return Err(FemError::InvalidInput(format!(
                "Mass matrix rank ({cur_q}) is smaller than requested n_modes={n_modes} (check rho or added_masses)"
            )));
        }

        // Standard Rayleigh-Ritz projection on M-orthonormal basis Q:
        // K_r = Q^T * (K * Q), with M_r = Q^T * M * Q = I
        let kx_vecs: Vec<Vec<f64>> = x_bar.iter().map(|q_vec| k_ff.mul_vec(q_vec)).collect();
        let mut k_r = vec![0.0_f64; cur_q * cur_q];
        for a in 0..cur_q {
            for b in a..cur_q {
                let kab = 0.5 * (dot_slice(&x_bar[a], &kx_vecs[b]) + dot_slice(&x_bar[b], &kx_vecs[a]));
                k_r[a * cur_q + b] = kab;
                k_r[b * cur_q + a] = kab;
            }
        }

        let (lambdas_r, u_r) = jacobi_symmetric_eigen(&k_r, cur_q);

        // Update Ritz vectors X_next = Q * U_r (automatically M-orthonormal)
        let mut next_basis: Vec<Vec<f64>> = Vec::with_capacity(cur_q);
        for mode in 0..cur_q {
            let mut vec_new = vec![0.0_f64; n];
            for (j, xb) in x_bar.iter().enumerate() {
                let coeff = u_r[j * cur_q + mode];
                if coeff == 0.0 {
                    continue;
                }
                for i in 0..n {
                    vec_new[i] += coeff * xb[i];
                }
            }
            next_basis.push(vec_new);
        }
        cur_lambdas.copy_from_slice(&lambdas_r[..n_modes]);

        let converged = if iter >= 2 {
            let mut max_rel_change = 0.0_f64;
            for i in 0..n_modes {
                let denom = cur_lambdas[i].abs().max(1e-12);
                let rel = (cur_lambdas[i] - prev_lambdas[i]).abs() / denom;
                if rel > max_rel_change {
                    max_rel_change = rel;
                }
            }
            max_rel_change <= 1e-10
                && compute_max_eigen_residual(k_ff, m_ff, &cur_lambdas, &next_basis[..n_modes]) <= 1e-6
        } else {
            false
        };

        x_basis = next_basis;
        if converged {
            break;
        }
        prev_lambdas.copy_from_slice(&cur_lambdas);
    }

    finalize_modal_output(
        k_ff,
        m_ff,
        &cur_lambdas,
        &x_basis[..n_modes],
        iters_done,
        solver_used,
    )
}

fn orthonormalize_m(m_ff: &CsrMatrix, basis: &mut Vec<Vec<f64>>, rng: &mut XorShift64) {
    let n = m_ff.n;
    let mut kept: Vec<Vec<f64>> = Vec::with_capacity(basis.len());
    let mut m_kept: Vec<Vec<f64>> = Vec::with_capacity(basis.len());

    for mut v in basis.drain(..) {
        let mut success = false;
        for attempt in 0..3 {
            if attempt > 0 {
                v = (0..n).map(|_| rng.next_f64()).collect();
            }
            // Two passes of Modified Gram-Schmidt in the M-inner product
            for _pass in 0..2 {
                for j in 0..kept.len() {
                    let proj = dot_slice(&v, &m_kept[j]);
                    let kj = &kept[j];
                    for i in 0..n {
                        v[i] -= proj * kj[i];
                    }
                }
            }
            let mv = m_ff.mul_vec(&v);
            let m_norm_sq = dot_slice(&v, &mv);
            if m_norm_sq.is_finite() && m_norm_sq > 1e-28 {
                let inv_norm = 1.0 / m_norm_sq.sqrt();
                for val in &mut v {
                    *val *= inv_norm;
                }
                let mv_scaled: Vec<f64> = mv.into_iter().map(|val| val * inv_norm).collect();
                kept.push(v);
                m_kept.push(mv_scaled);
                success = true;
                break;
            }
        }
        if !success {
            // Skip degenerate direction
            continue;
        }
    }
    *basis = kept;
}

fn compute_max_eigen_residual(
    k_ff: &CsrMatrix,
    m_ff: &CsrMatrix,
    lambdas: &[f64],
    modes: &[Vec<f64>],
) -> f64 {
    let mut max_res = 0.0_f64;
    for (lam, phi) in lambdas.iter().zip(modes.iter()) {
        let k_phi = k_ff.mul_vec(phi);
        let m_phi = m_ff.mul_vec(phi);
        let k_norm = norm2(&k_phi).max(1e-30);
        let mut diff_sq = 0.0_f64;
        for i in 0..phi.len() {
            let d = k_phi[i] - (*lam) * m_phi[i];
            diff_sq += d * d;
        }
        let rel = diff_sq.sqrt() / k_norm;
        if rel > max_res {
            max_res = rel;
        }
    }
    max_res
}

fn finalize_modal_output(
    k_ff: &CsrMatrix,
    m_ff: &CsrMatrix,
    lambdas: &[f64],
    raw_modes: &[Vec<f64>],
    iterations: usize,
    solver_used: &'static str,
) -> Result<ModalCoreOutcome, FemError> {
    let count = lambdas.len();
    let max_eigen_residual = compute_max_eigen_residual(k_ff, m_ff, lambdas, raw_modes);

    let mut eigenvalues = Vec::with_capacity(count);
    let mut omega_rad_s = Vec::with_capacity(count);
    let mut freqs_hz = Vec::with_capacity(count);
    let mut periods_s = Vec::with_capacity(count);
    let mut free_modes = Vec::with_capacity(count);

    for (lam_raw, phi) in lambdas.iter().zip(raw_modes.iter()) {
        if !lam_raw.is_finite() {
            return Err(FemError::SolverFailed(
                "Modal solver produced non-finite eigenvalue".to_owned(),
            ));
        }
        let lam = lam_raw.max(0.0);
        let omega = lam.sqrt();
        let freq = omega / TAU;
        let period = if freq > 1e-12 { 1.0 / freq } else { f64::INFINITY };

        // Normalize mode shape to max |amplitude| = 1.0 (consistent with OpenMath conventions)
        let max_amp = phi.iter().fold(0.0_f64, |acc, &v| acc.max(v.abs()));
        let norm_phi: Vec<f64> = if max_amp > 1e-15 {
            phi.iter().map(|&v| v / max_amp).collect()
        } else {
            phi.clone()
        };

        eigenvalues.push(lam);
        omega_rad_s.push(omega);
        freqs_hz.push(freq);
        periods_s.push(period);
        free_modes.push(norm_phi);
    }

    Ok(ModalCoreOutcome {
        eigenvalues,
        omega_rad_s,
        freqs_hz,
        periods_s,
        free_modes,
        max_eigen_residual,
        iterations,
        solver_used,
    })
}
