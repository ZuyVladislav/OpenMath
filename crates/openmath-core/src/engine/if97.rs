//! Pure Rust Apache-2.0 IAPWS-IF97 water & steam thermophysical properties
//! with explicit phase branch preservation (`liquid`, `vapor`, `two_phase`, `supercritical`).
//!
//! Implements official IAPWS-IF97 equations:
//! - Region 1 (Compressed liquid: `273.15 K <= T <= 623.15 K`, `p_sat(T) <= p <= 100 MPa`)
//! - Region 2 (Superheated vapor: `273.15 K <= T <= 1073.15 K`, `0 < p <= p_sat(T)` / `B23`)
//! - Region 4 (Saturation line: `p_sat(T)` Eq. 30 and `T_sat(p)` Eq. 31)

use serde::{Deserialize, Serialize};

pub const R_WATER: f64 = 0.461526; // kJ / (kg * K)
pub const T_CRIT: f64 = 647.096; // K
pub const P_CRIT: f64 = 22.064; // MPa
pub const RHO_CRIT: f64 = 322.0; // kg / m^3
pub const T_TRIP: f64 = 273.16; // K
pub const P_SAT_MIN: f64 = 0.0006112126774443484; // MPa

const R3_N1: f64 = 0.10658070028513e1;
const R3_COEFFS: [(i32, i32, f64); 39] = [
    (0, 0, -0.15732845290239e2),
    (0, 1, 0.20944396974307e2),
    (0, 2, -0.76867707878716e1),
    (0, 7, 0.26185947787954e1),
    (0, 10, -0.28080781148620e1),
    (0, 12, 0.12053369696517e1),
    (0, 23, -0.84566812812502e-2),
    (1, 2, -0.12654315477714e1),
    (1, 6, -0.11524407806681e1),
    (1, 15, 0.88521043984318),
    (1, 17, -0.64207765181607),
    (2, 0, 0.38493460186671),
    (2, 2, -0.85214708824206),
    (2, 6, 0.48972281541877e1),
    (2, 7, -0.30502617256965e1),
    (2, 22, 0.39420536879154e-1),
    (2, 26, 0.12558408424308),
    (3, 0, -0.27999329698710),
    (3, 2, 0.13899799569460e1),
    (3, 4, -0.20189915023570e1),
    (3, 16, -0.82147637173963e-2),
    (3, 26, -0.47596035734923),
    (4, 0, 0.43984074473500e-1),
    (4, 2, -0.44476435428739),
    (4, 4, 0.90572070719733),
    (4, 26, 0.70522450087967),
    (5, 1, 0.10770512626332),
    (5, 3, -0.32913623258954),
    (5, 26, -0.50871062041158),
    (6, 0, -0.22175400873096e-1),
    (6, 2, 0.94260751665092e-1),
    (6, 26, 0.16436278447961),
    (7, 2, -0.13503372241348e-1),
    (8, 26, -0.14834345352472e-1),
    (9, 2, 0.57922953628084e-3),
    (9, 26, 0.32308904703711e-2),
    (10, 0, 0.80964802996215e-4),
    (10, 1, -0.16557679795037e-3),
    (11, 26, -0.44923899061815e-4),
];

const B23_N: [f64; 6] = [
    0.0,
    0.34805185628969e3,
    -0.11671859879975e1,
    0.10192970039326e-2,
    0.57254459862746e3,
    0.13918839778870e2,
];

const R1_P_STAR: f64 = 16.53;
const R1_T_STAR: f64 = 1386.0;
const R1_COEFFS: [(i32, i32, f64); 34] = [
    (0, -2, 0.14632971213167),
    (0, -1, -0.84548187169114),
    (0, 0, -0.37563603672040e1),
    (0, 1, 0.33855169168385e1),
    (0, 2, -0.95791963387872),
    (0, 3, 0.15772038513228),
    (0, 4, -0.16616417199501e-1),
    (0, 5, 0.81214629983568e-3),
    (1, -9, 0.28319080123804e-3),
    (1, -7, -0.60706301565874e-3),
    (1, -1, -0.18990068218419e-1),
    (1, 0, -0.32529748770505e-1),
    (1, 1, -0.21841717175414e-1),
    (1, 3, -0.52838357969930e-4),
    (2, -3, -0.47184321073267e-3),
    (2, 0, -0.30001780793026e-3),
    (2, 1, 0.47661393906987e-4),
    (2, 3, -0.44141845330846e-5),
    (2, 17, -0.72694996297594e-15),
    (3, -4, -0.31679644845054e-4),
    (3, 0, -0.28270797985312e-5),
    (3, 6, -0.85205128120103e-9),
    (4, -5, -0.22425281908000e-5),
    (4, -2, -0.65171222895601e-6),
    (4, 10, -0.14341729937924e-12),
    (5, -8, -0.40516996860117e-6),
    (8, -11, -0.12734301741641e-8),
    (8, -6, -0.17424871230634e-9),
    (21, -29, -0.68762131295531e-18),
    (23, -31, 0.14478307828521e-19),
    (29, -38, 0.26335781662795e-22),
    (30, -39, -0.11947622640071e-22),
    (31, -40, 0.18228094581404e-23),
    (32, -41, -0.93537087292458e-25),
];

const R2_P_STAR: f64 = 1.0;
const R2_T_STAR: f64 = 540.0;
const R2_IDEAL: [(i32, f64); 9] = [
    (0, -0.96927686500217e1),
    (1, 0.10086655968018e2),
    (-5, -0.56087911283020e-2),
    (-4, 0.71452738081455e-1),
    (-3, -0.40710498223928),
    (-2, 0.14240819171444e1),
    (-1, -0.43839511319450e1),
    (2, -0.28408632460772),
    (3, 0.21268463753307e-1),
];
const R2_RESIDUAL: [(i32, i32, f64); 43] = [
    (1, 0, -0.17731742473213e-2),
    (1, 1, -0.17834862292358e-1),
    (1, 2, -0.45996013696365e-1),
    (1, 3, -0.57581259083432e-1),
    (1, 6, -0.50325278727930e-1),
    (2, 1, -0.33032641670203e-4),
    (2, 2, -0.18948987516315e-3),
    (2, 4, -0.39392777243355e-2),
    (2, 7, -0.43797295650573e-1),
    (2, 36, -0.26674547914087e-4),
    (3, 0, 0.20481737692309e-7),
    (3, 1, 0.43870667284435e-6),
    (3, 3, -0.32277677238570e-4),
    (3, 6, -0.15033924542148e-2),
    (3, 35, -0.40668253562649e-1),
    (4, 1, -0.78847309559367e-9),
    (4, 2, 0.12790717852285e-7),
    (4, 3, 0.48225372718507e-6),
    (5, 7, 0.22922076337661e-5),
    (6, 3, -0.16714766451061e-10),
    (6, 16, -0.21171472321355e-2),
    (6, 35, -0.23895741934104e2),
    (7, 0, -0.59059564324270e-17),
    (7, 11, -0.12621808899101e-5),
    (7, 25, -0.38946842435739e-1),
    (8, 8, 0.11256211360459e-10),
    (8, 36, -0.82311340897998e1),
    (9, 13, 0.19809712802088e-7),
    (10, 4, 0.10406965210174e-18),
    (10, 10, -0.10234747095929e-12),
    (10, 14, -0.10018179379511e-8),
    (16, 29, -0.80882908646985e-10),
    (16, 50, 0.10693031879409),
    (18, 57, -0.33662250574171),
    (20, 20, 0.89185845355421e-24),
    (20, 35, 0.30629316876232e-12),
    (20, 48, -0.42002467698208e-5),
    (21, 21, -0.59056029685639e-25),
    (22, 53, 0.37826947613457e-5),
    (23, 39, -0.12768608934681e-14),
    (24, 26, 0.73087610595061e-28),
    (24, 40, 0.55414715350778e-16),
    (24, 58, -0.94369707241210e-6),
];

const R4_N: [f64; 11] = [
    0.0,
    0.11670521452767e4,
    -0.72421316703206e6,
    -0.17073846940092e2,
    0.12020824702470e5,
    -0.32325550322333e7,
    0.14915108613530e2,
    -0.48232657361591e4,
    0.40511340542057e6,
    -0.23855557567849,
    0.65017534844798e3,
];

/// Explicit IAPWS-IF97 thermodynamic phase branch (preserved across all evaluations).
#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum PhaseBranch {
    Liquid,
    Vapor,
    TwoPhase,
    Supercritical,
}

impl PhaseBranch {
    pub fn as_str(self) -> &'static str {
        match self {
            Self::Liquid => "liquid",
            Self::Vapor => "vapor",
            Self::TwoPhase => "two_phase",
            Self::Supercritical => "supercritical",
        }
    }
}

/// Complete IF97 thermodynamic state at `(T [K], p [MPa])` with explicit phase branch.
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct If97State {
    pub region: u8,
    pub phase_branch: PhaseBranch,
    pub t_k: f64,
    pub p_mpa: f64,
    /// Specific volume `[m^3/kg]`
    pub v: f64,
    /// Density `[kg/m^3]`
    pub rho: f64,
    /// Specific enthalpy `[kJ/kg]`
    pub h: f64,
    /// Specific entropy `[kJ/(kg*K)]`
    pub s: f64,
    /// Specific isobaric heat capacity `[kJ/(kg*K)]`
    pub cp: f64,
    /// Speed of sound `[m/s]`
    pub w: f64,
}

/// Region 4 saturation pressure `p_sat(T)` in `MPa` for `273.15 K <= T <= 647.096 K`.
pub fn psat_mpa(t_k: f64) -> Result<f64, String> {
    if !(273.15..=T_CRIT).contains(&t_k) {
        return Err(format!(
            "IF97 psat temperature {t_k} K out of saturation range [273.15, {T_CRIT}] K"
        ));
    }
    let theta = t_k + R4_N[9] / (t_k - R4_N[10]);
    let a = theta * theta + R4_N[1] * theta + R4_N[2];
    let b = R4_N[3] * theta * theta + R4_N[4] * theta + R4_N[5];
    let c = R4_N[6] * theta * theta + R4_N[7] * theta + R4_N[8];
    let disc = (b * b - 4.0 * a * c).max(0.0);
    let term = (2.0 * c) / (-b + disc.sqrt());
    Ok(term.powi(4))
}

/// Region 4 saturation temperature `T_sat(p)` in `K` for `P_SAT_MIN <= p <= 22.064 MPa`.
pub fn tsat_k(p_mpa: f64) -> Result<f64, String> {
    if !(P_SAT_MIN * 0.999..=P_CRIT).contains(&p_mpa) {
        return Err(format!(
            "IF97 tsat pressure {p_mpa} MPa out of saturation range [{P_SAT_MIN}, {P_CRIT}] MPa"
        ));
    }
    let beta = p_mpa.powf(0.25);
    let e = beta * beta + R4_N[3] * beta + R4_N[6];
    let f = R4_N[1] * beta * beta + R4_N[4] * beta + R4_N[7];
    let g = R4_N[2] * beta * beta + R4_N[5] * beta + R4_N[8];
    let d = (2.0 * g) / (-f - (f * f - 4.0 * e * g).max(0.0).sqrt());
    let term = R4_N[10] + d - ((R4_N[10] + d).powi(2) - 4.0 * (R4_N[9] + R4_N[10] * d)).max(0.0).sqrt();
    Ok(0.5 * term)
}

/// Compute Region 1 (compressed liquid) state at `(T [K], p [MPa])`.
pub fn region1_state(t_k: f64, p_mpa: f64) -> Result<If97State, String> {
    if !(273.15..=623.15).contains(&t_k) || !(0.0..=100.0).contains(&p_mpa) {
        return Err(format!(
            "IF97 Region 1 out of range: T={t_k} K, p={p_mpa} MPa"
        ));
    }
    let pi = p_mpa / R1_P_STAR;
    let tau = R1_T_STAR / t_k;
    let x = 7.1 - pi;
    let y = tau - 1.222;

    let mut g = 0.0;
    let mut g_pi = 0.0;
    let mut g_pipi = 0.0;
    let mut g_tau = 0.0;
    let mut g_tautau = 0.0;
    let mut g_pitau = 0.0;

    for &(ii, jj, ni) in &R1_COEFFS {
        let fi = ii as f64;
        let fj = jj as f64;
        let xi = x.powi(ii);
        let yj = y.powi(jj);
        g += ni * xi * yj;
        if ii != 0 {
            let xi_1 = x.powi(ii - 1);
            g_pi += -ni * fi * xi_1 * yj;
            if ii != 1 {
                g_pipi += ni * fi * (fi - 1.0) * x.powi(ii - 2) * yj;
            }
            if jj != 0 {
                g_pitau += -ni * fi * xi_1 * fj * y.powi(jj - 1);
            }
        }
        if jj != 0 {
            g_tau += ni * xi * fj * y.powi(jj - 1);
            if jj != 1 {
                g_tautau += ni * xi * fj * (fj - 1.0) * y.powi(jj - 2);
            }
        }
    }

    let r_t = R_WATER * t_k; // kJ/kg
    // 1 kJ/kg / MPa = 1e3 J/kg / 1e6 Pa = 1e-3 m^3/kg
    let v = (pi * g_pi) * r_t / (p_mpa * 1000.0);
    let rho = 1.0 / v;
    let h = tau * g_tau * r_t;
    let s = (tau * g_tau - g) * R_WATER;
    let cp = -tau * tau * g_tautau * R_WATER;
    let num = g_pi * g_pi;
    let den = (g_pi - tau * g_pitau).powi(2) / (tau * tau * g_tautau) - g_pipi;
    let w = if den > 0.0 {
        (r_t * 1000.0 * num / den).max(0.0).sqrt()
    } else {
        0.0
    };

    Ok(If97State {
        region: 1,
        phase_branch: PhaseBranch::Liquid,
        t_k,
        p_mpa,
        v,
        rho,
        h,
        s,
        cp,
        w,
    })
}

/// Compute Region 2 (superheated vapor) state at `(T [K], p [MPa])`.
pub fn region2_state(t_k: f64, p_mpa: f64) -> Result<If97State, String> {
    if !(273.15..=1073.15).contains(&t_k) || p_mpa <= 0.0 || p_mpa > 100.0 {
        return Err(format!(
            "IF97 Region 2 out of range: T={t_k} K, p={p_mpa} MPa"
        ));
    }
    let pi = p_mpa / R2_P_STAR;
    let tau = R2_T_STAR / t_k;

    let mut g0 = pi.ln();
    let g0_pi = 1.0 / pi;
    let mut g0_tau = 0.0;
    let mut g0_tautau = 0.0;
    for &(jj, n0) in &R2_IDEAL {
        let fj = jj as f64;
        g0 += n0 * tau.powi(jj);
        if jj != 0 {
            g0_tau += n0 * fj * tau.powi(jj - 1);
            if jj != 1 {
                g0_tautau += n0 * fj * (fj - 1.0) * tau.powi(jj - 2);
            }
        }
    }

    let y = tau - 0.5;
    let mut gr = 0.0;
    let mut gr_pi = 0.0;
    let mut gr_pipi = 0.0;
    let mut gr_tau = 0.0;
    let mut gr_tautau = 0.0;
    let mut gr_pitau = 0.0;
    for &(ii, jj, nr) in &R2_RESIDUAL {
        let fi = ii as f64;
        let fj = jj as f64;
        let pi_i = pi.powi(ii);
        let y_j = y.powi(jj);
        gr += nr * pi_i * y_j;
        if ii != 0 {
            let pi_1 = pi.powi(ii - 1);
            gr_pi += nr * fi * pi_1 * y_j;
            if ii != 1 {
                gr_pipi += nr * fi * (fi - 1.0) * pi.powi(ii - 2) * y_j;
            }
            if jj != 0 {
                gr_pitau += nr * fi * pi_1 * fj * y.powi(jj - 1);
            }
        }
        if jj != 0 {
            gr_tau += nr * pi_i * fj * y.powi(jj - 1);
            if jj != 1 {
                gr_tautau += nr * pi_i * fj * (fj - 1.0) * y.powi(jj - 2);
            }
        }
    }

    let r_t = R_WATER * t_k;
    let v = pi * (g0_pi + gr_pi) * r_t / (p_mpa * 1000.0);
    let rho = 1.0 / v;
    let h = tau * (g0_tau + gr_tau) * r_t;
    let s = (tau * (g0_tau + gr_tau) - (g0 + gr)) * R_WATER;
    let cp = -tau * tau * (g0_tautau + gr_tautau) * R_WATER;
    let term_a = 1.0 + pi * gr_pi;
    let term_b = 1.0 + pi * gr_pi - tau * pi * gr_pitau;
    let den = (1.0 - pi * pi * gr_pipi) + term_b * term_b / (tau * tau * (g0_tautau + gr_tautau));
    let w = if den > 0.0 {
        (r_t * 1000.0 * term_a * term_a / den).max(0.0).sqrt()
    } else {
        0.0
    };

    Ok(If97State {
        region: 2,
        phase_branch: PhaseBranch::Vapor,
        t_k,
        p_mpa,
        v,
        rho,
        h,
        s,
        cp,
        w,
    })
}

/// Boundary pressure `p_B23(T)` in `MPa` between Region 2 and Region 3 (`623.15..=863.15 K`).
pub fn b23_p_mpa(t_k: f64) -> f64 {
    B23_N[1] + B23_N[2] * t_k + B23_N[3] * t_k * t_k
}

/// Evaluate IAPWS-IF97 Region 3 pressure `p [MPa]` and `dp/drho [MPa / (kg/m^3)]`.
fn r3_p_and_dp(t_k: f64, rho: f64) -> (f64, f64) {
    let delta = rho / RHO_CRIT;
    let tau = T_CRIT / t_k;
    let mut phi_d = R3_N1 / delta;
    let mut phi_dd = -R3_N1 / (delta * delta);
    for &(ii, jj, ni) in &R3_COEFFS {
        if ii == 0 {
            continue;
        }
        let fi = ii as f64;
        let tj = tau.powi(jj);
        let d_im1 = delta.powi(ii - 1);
        phi_d += ni * fi * d_im1 * tj;
        if ii >= 2 {
            phi_dd += ni * fi * (fi - 1.0) * delta.powi(ii - 2) * tj;
        }
    }
    // p [kPa] = rho * R * T * delta * phi_d; MPa = kPa / 1000
    let factor = R_WATER * t_k / 1000.0;
    let p_mpa = rho * factor * delta * phi_d;
    let dp_drho = factor * (2.0 * delta * phi_d + delta * delta * phi_dd);
    (p_mpa, dp_drho)
}

/// Compute IAPWS-IF97 Region 3 (near-critical / supercritical) state at `(T [K], rho [kg/m^3])`.
pub fn region3_state(t_k: f64, rho: f64, branch: PhaseBranch) -> Result<If97State, String> {
    if t_k < 623.15 || rho <= 0.0 || !t_k.is_finite() || !rho.is_finite() {
        return Err(format!(
            "IF97 Region 3 out of range: T={t_k} K, rho={rho} kg/m^3"
        ));
    }
    let delta = rho / RHO_CRIT;
    let tau = T_CRIT / t_k;

    let mut phi = R3_N1 * delta.ln();
    let mut phi_d = R3_N1 / delta;
    let mut phi_dd = -R3_N1 / (delta * delta);
    let mut phi_t = 0.0;
    let mut phi_tt = 0.0;
    let mut phi_dt = 0.0;

    for &(ii, jj, ni) in &R3_COEFFS {
        let fi = ii as f64;
        let fj = jj as f64;
        let di = delta.powi(ii);
        let tj = tau.powi(jj);
        phi += ni * di * tj;
        if ii != 0 {
            let d_im1 = delta.powi(ii - 1);
            phi_d += ni * fi * d_im1 * tj;
            if ii >= 2 {
                phi_dd += ni * fi * (fi - 1.0) * delta.powi(ii - 2) * tj;
            }
            if jj != 0 {
                phi_dt += ni * fi * d_im1 * fj * tau.powi(jj - 1);
            }
        }
        if jj != 0 {
            phi_t += ni * di * fj * tau.powi(jj - 1);
            if jj >= 2 {
                phi_tt += ni * di * fj * (fj - 1.0) * tau.powi(jj - 2);
            }
        }
    }

    let r_t = R_WATER * t_k;
    let p_mpa = rho * r_t * delta * phi_d / 1000.0;
    let h = r_t * (tau * phi_t + delta * phi_d);
    let s = R_WATER * (tau * phi_t - phi);
    let num_cp = (delta * phi_d - delta * tau * phi_dt).powi(2);
    let den_cp = 2.0 * delta * phi_d + delta * delta * phi_dd;
    let cp = if den_cp.abs() > 1e-14 {
        R_WATER * (-tau * tau * phi_tt + num_cp / den_cp)
    } else {
        f64::NAN
    };
    let w_sq = if (-tau * tau * phi_tt).abs() > 1e-14 {
        r_t * 1000.0 * (den_cp - num_cp / (tau * tau * phi_tt))
    } else {
        0.0
    };
    let w = w_sq.max(0.0).sqrt();

    Ok(If97State {
        region: 3,
        phase_branch: branch,
        t_k,
        p_mpa,
        v: 1.0 / rho,
        rho,
        h,
        s,
        cp,
        w,
    })
}

/// Solve Region 3 density `rho` at `(T [K], p [MPa])` on the requested saturation/single-phase branch.
fn r3_solve_rho(t_k: f64, p_mpa: f64, phase: PhaseBranch) -> Result<f64, String> {
    // Scan monotonically along the stable liquid (rho > RHO_CRIT) or vapor (rho < RHO_CRIT) branch
    let (mut lo, mut hi) = match phase {
        PhaseBranch::Liquid => {
            // Find spinodal boundary where dp/drho > 0 above RHO_CRIT
            let mut r_spin = RHO_CRIT + 0.5;
            while r_spin < 750.0 && r3_p_and_dp(t_k, r_spin).1 <= 0.0 {
                r_spin += 1.0;
            }
            // Refine spinodal edge down to 1e-4
            let mut a = (r_spin - 1.0).max(RHO_CRIT);
            let mut b = r_spin;
            for _ in 0..30 {
                let m = 0.5 * (a + b);
                if r3_p_and_dp(t_k, m).1 > 0.0 {
                    b = m;
                } else {
                    a = m;
                }
            }
            (b, 850.0)
        }
        PhaseBranch::Vapor => {
            // Find spinodal boundary where dp/drho > 0 below RHO_CRIT
            let mut r_spin = RHO_CRIT - 0.5;
            while r_spin > 50.0 && r3_p_and_dp(t_k, r_spin).1 <= 0.0 {
                r_spin -= 1.0;
            }
            let mut a = r_spin;
            let mut b = (r_spin + 1.0).min(RHO_CRIT);
            for _ in 0..30 {
                let m = 0.5 * (a + b);
                if r3_p_and_dp(t_k, m).1 > 0.0 {
                    a = m;
                } else {
                    b = m;
                }
            }
            (10.0, a)
        }
        _ => (10.0, 850.0),
    };

    let flo = r3_p_and_dp(t_k, lo).0 - p_mpa;
    let fhi = r3_p_and_dp(t_k, hi).0 - p_mpa;
    if flo * fhi > 0.0 {
        return Err(format!(
            "IF97 Region 3 density bracket failed at T={t_k} K, p={p_mpa} MPa (phase={phase:?})"
        ));
    }
    let mut r = 0.5 * (lo + hi);
    for _ in 0..90 {
        r = 0.5 * (lo + hi);
        let (p_cur, _) = r3_p_and_dp(t_k, r);
        let diff = p_cur - p_mpa;
        if diff.abs() <= 1e-13 * p_mpa.max(1.0) || (hi - lo) <= 1e-13 * r.max(1.0) {
            break;
        }
        if (flo <= 0.0 && diff < 0.0) || (flo > 0.0 && diff > 0.0) {
            lo = r;
        } else {
            hi = r;
        }
    }
    Ok(r)
}

/// Evaluate water/steam properties at `(T [K], p [MPa])` with optional explicit `branch`
/// (`"liquid"` / `"vapor"` / `"auto"`). Preserves the exact phase branch on the saturation line.
pub fn water_tp(t_k: f64, p_mpa: f64, branch: Option<&str>) -> Result<If97State, String> {
    if !t_k.is_finite() || !p_mpa.is_finite() || t_k < 273.15 || p_mpa <= 0.0 {
        return Err(format!("Invalid IF97 state: T={t_k} K, p={p_mpa} MPa"));
    }
    if let Some(b) = branch {
        match b.trim().to_ascii_lowercase().as_str() {
            "liquid" | "l" | "r1" => {
                if t_k <= 623.15 {
                    return region1_state(t_k, p_mpa);
                }
                let rho = r3_solve_rho(t_k, p_mpa, PhaseBranch::Liquid)?;
                return region3_state(t_k, rho, PhaseBranch::Liquid);
            }
            "vapor" | "steam" | "v" | "g" | "r2" => {
                if t_k <= 623.15 || p_mpa <= b23_p_mpa(t_k) {
                    return region2_state(t_k, p_mpa);
                }
                let rho = r3_solve_rho(t_k, p_mpa, PhaseBranch::Vapor)?;
                return region3_state(t_k, rho, PhaseBranch::Vapor);
            }
            _ => {}
        }
    }
    if t_k > T_CRIT && p_mpa > P_CRIT {
        if t_k <= 863.15 && p_mpa >= b23_p_mpa(t_k) {
            let rho = r3_solve_rho(t_k, p_mpa, PhaseBranch::Supercritical)?;
            return region3_state(t_k, rho, PhaseBranch::Supercritical);
        }
        let mut st = region2_state(t_k, p_mpa)?;
        st.phase_branch = PhaseBranch::Supercritical;
        return Ok(st);
    }
    if t_k <= 623.15 {
        let ps = psat_mpa(t_k)?;
        if p_mpa >= ps {
            return region1_state(t_k, p_mpa);
        }
        return region2_state(t_k, p_mpa);
    }
    if t_k < T_CRIT {
        let ps = psat_mpa(t_k)?;
        if p_mpa >= ps {
            let rho = r3_solve_rho(t_k, p_mpa, PhaseBranch::Liquid)?;
            return region3_state(t_k, rho, PhaseBranch::Liquid);
        }
        if p_mpa <= b23_p_mpa(t_k) {
            return region2_state(t_k, p_mpa);
        }
        let rho = r3_solve_rho(t_k, p_mpa, PhaseBranch::Vapor)?;
        return region3_state(t_k, rho, PhaseBranch::Vapor);
    }
    region2_state(t_k, p_mpa)
}

/// Evaluate saturated liquid/vapor/two-phase state at `(T [K], quality Q in [0, 1])`
/// with full IAPWS-IF97 coverage across `273.15..647.0 K` (Region 1/2 for `T <= 623.15 K`,
/// Region 3 for `623.15 K < T < 647.096 K`).
pub fn water_tq(t_k: f64, quality: f64) -> Result<If97State, String> {
    if !(0.0..=1.0).contains(&quality) {
        return Err(format!("Steam quality Q={quality} must be in [0, 1]"));
    }
    if !(273.15..T_CRIT).contains(&t_k) {
        return Err(format!(
            "Saturation temperature T={t_k} K out of range [273.15, {T_CRIT})"
        ));
    }
    let ps = psat_mpa(t_k)?;
    let (liq, vap) = if t_k <= 623.15 {
        (region1_state(t_k, ps)?, region2_state(t_k, ps)?)
    } else {
        let rho_l = r3_solve_rho(t_k, ps, PhaseBranch::Liquid)?;
        let rho_v = r3_solve_rho(t_k, ps, PhaseBranch::Vapor)?;
        (
            region3_state(t_k, rho_l, PhaseBranch::Liquid)?,
            region3_state(t_k, rho_v, PhaseBranch::Vapor)?,
        )
    };
    if quality == 0.0 {
        return Ok(liq);
    }
    if quality == 1.0 {
        return Ok(vap);
    }
    let v = liq.v + quality * (vap.v - liq.v);
    let h = liq.h + quality * (vap.h - liq.h);
    let s = liq.s + quality * (vap.s - liq.s);
    Ok(If97State {
        region: 4,
        phase_branch: PhaseBranch::TwoPhase,
        t_k,
        p_mpa: ps,
        v,
        rho: 1.0 / v,
        h,
        s,
        cp: f64::NAN, // Single-phase Cp is undefined strictly inside the two-phase dome
        w: f64::NAN,
    })
}

/// Evaluate water/steam state at `(T [K], density rho [kg/m^3])` with exact phase-branch
/// consistency against `(T, Q)` across the entire saturation line `273.16..646.5 K`
/// (including `623.15 K`, `623.150001 K`, `623.151 K`).
pub fn water_td(t_k: f64, rho: f64) -> Result<If97State, String> {
    if !t_k.is_finite() || !rho.is_finite() || t_k < 273.15 || rho <= 0.0 {
        return Err(format!("Invalid IF97 (T, D) state: T={t_k} K, rho={rho} kg/m^3"));
    }
    if t_k < T_CRIT {
        let sat_l = water_tq(t_k, 0.0)?;
        let sat_v = water_tq(t_k, 1.0)?;
        // Unconditional phase preservation on the saturation boundary (zero Region 2/3 jump!)
        let tol_v = 1e-10 * sat_v.rho;
        let tol_l = 1e-10 * sat_l.rho;
        if (rho - sat_v.rho).abs() <= tol_v {
            return Ok(sat_v);
        }
        if (rho - sat_l.rho).abs() <= tol_l {
            return Ok(sat_l);
        }
        // Strictly inside the two-phase dome -> TwoPhase (single-phase Cp must be rejected!)
        if rho > sat_v.rho + tol_v && rho < sat_l.rho - tol_l {
            let v = 1.0 / rho;
            let q = ((v - sat_l.v) / (sat_v.v - sat_l.v)).clamp(0.0, 1.0);
            return Ok(If97State {
                region: 4,
                phase_branch: PhaseBranch::TwoPhase,
                t_k,
                p_mpa: sat_l.p_mpa,
                v,
                rho,
                h: sat_l.h + q * (sat_v.h - sat_l.h),
                s: sat_l.s + q * (sat_v.s - sat_l.s),
                cp: f64::NAN,
                w: f64::NAN,
            });
        }
        // Single-phase compressed liquid (`rho > sat_l.rho`)
        if rho > sat_l.rho {
            if t_k > 623.15 {
                return region3_state(t_k, rho, PhaseBranch::Liquid);
            }
            let mut lo = sat_l.p_mpa;
            let mut hi = 100.0_f64;
            for _ in 0..80 {
                let mid = 0.5 * (lo + hi);
                let st = region1_state(t_k, mid)?;
                if (st.rho - rho).abs() <= 1e-12 * rho {
                    return Ok(st);
                }
                if st.rho < rho {
                    lo = mid;
                } else {
                    hi = mid;
                }
            }
            return region1_state(t_k, 0.5 * (lo + hi));
        }
        // Single-phase superheated vapor (`rho < sat_v.rho`)
        if t_k > 623.15 {
            let p_b23 = b23_p_mpa(t_k);
            let r2_b23 = region2_state(t_k, p_b23)?;
            if rho >= r2_b23.rho {
                return region3_state(t_k, rho, PhaseBranch::Vapor);
            }
        }
        let mut lo = 1e-8_f64;
        let mut hi = sat_v.p_mpa.min(if t_k > 623.15 { b23_p_mpa(t_k) } else { sat_v.p_mpa });
        for _ in 0..80 {
            let mid = 0.5 * (lo + hi);
            let st = region2_state(t_k, mid)?;
            if (st.rho - rho).abs() <= 1e-12 * rho {
                return Ok(st);
            }
            if st.rho < rho {
                lo = mid;
            } else {
                hi = mid;
            }
        }
        return region2_state(t_k, 0.5 * (lo + hi));
    }

    // Supercritical `T >= T_CRIT`
    if t_k <= 863.15 {
        let p_b23 = b23_p_mpa(t_k);
        let r2_b23 = region2_state(t_k, p_b23)?;
        if rho >= r2_b23.rho {
            return region3_state(t_k, rho, PhaseBranch::Supercritical);
        }
    }
    let mut lo = 1e-8_f64;
    let mut hi = 100.0_f64;
    for _ in 0..80 {
        let mid = 0.5 * (lo + hi);
        let st = region2_state(t_k, mid)?;
        if (st.rho - rho).abs() <= 1e-12 * rho {
            return Ok(st);
        }
        if st.rho < rho {
            lo = mid;
        } else {
            hi = mid;
        }
    }
    region2_state(t_k, 0.5 * (lo + hi))
}

/// Evaluate two-phase saturated water-steam mixture at `(p [MPa], quality x in [0, 1])`.
pub fn water_px(p_mpa: f64, quality: f64) -> Result<If97State, String> {
    if !(0.0..=1.0).contains(&quality) {
        return Err(format!("Steam quality x={quality} must be in [0, 1]"));
    }
    let t_sat = tsat_k(p_mpa)?;
    water_tq(t_sat, quality)
}
