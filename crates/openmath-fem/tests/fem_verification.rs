use std::f64::consts::PI;

use openmath_fem::{
    FemError, FemLimits, MassType, PlaneMode, SolverMethod, engine_info, json_api,
    solve_modal_quad4, solve_modal_tet4, solve_modal_tri3, solve_static_quad4, solve_static_tet4,
    solve_static_tri3,
};

/// Build a structured rectangular TRI3 mesh on `[0, l] x [0, h]`.
fn rect_mesh_tri3(l: f64, h: f64, nx: usize, ny: usize) -> (Vec<[f64; 2]>, Vec<[usize; 3]>) {
    let mut nodes = Vec::with_capacity((nx + 1) * (ny + 1));
    for iy in 0..=ny {
        let y = h * (iy as f64) / (ny as f64);
        for ix in 0..=nx {
            let x = l * (ix as f64) / (nx as f64);
            nodes.push([x, y]);
        }
    }
    let nid = |ix: usize, iy: usize| iy * (nx + 1) + ix;
    let mut elems = Vec::with_capacity(2 * nx * ny);
    for iy in 0..ny {
        for ix in 0..nx {
            let n00 = nid(ix, iy);
            let n10 = nid(ix + 1, iy);
            let n11 = nid(ix + 1, iy + 1);
            let n01 = nid(ix, iy + 1);
            if (ix + iy) % 2 == 0 {
                elems.push([n00, n10, n11]);
                elems.push([n00, n11, n01]);
            } else {
                elems.push([n00, n10, n01]);
                elems.push([n10, n11, n01]);
            }
        }
    }
    (nodes, elems)
}

/// Build a structured rectangular QUAD4 mesh on `[0, l] x [0, h]`.
fn rect_mesh_quad4(l: f64, h: f64, nx: usize, ny: usize) -> (Vec<[f64; 2]>, Vec<[usize; 4]>) {
    let mut nodes = Vec::with_capacity((nx + 1) * (ny + 1));
    for iy in 0..=ny {
        let y = h * (iy as f64) / (ny as f64);
        for ix in 0..=nx {
            let x = l * (ix as f64) / (nx as f64);
            nodes.push([x, y]);
        }
    }
    let nid = |ix: usize, iy: usize| iy * (nx + 1) + ix;
    let mut elems = Vec::with_capacity(nx * ny);
    for iy in 0..ny {
        for ix in 0..nx {
            elems.push([
                nid(ix, iy),
                nid(ix + 1, iy),
                nid(ix + 1, iy + 1),
                nid(ix, iy + 1),
            ]);
        }
    }
    (nodes, elems)
}

/// Build a conforming 6-tetrahedra-per-cell Freudenthal (Kuhn) TET4 mesh on `[0, lx] x [0, ly] x [0, lz]`.
fn box_mesh_tet4(
    lx: f64,
    ly: f64,
    lz: f64,
    nx: usize,
    ny: usize,
    nz: usize,
) -> (Vec<[f64; 3]>, Vec<[usize; 4]>) {
    let mut nodes = Vec::with_capacity((nx + 1) * (ny + 1) * (nz + 1));
    for iz in 0..=nz {
        let z = lz * (iz as f64) / (nz as f64);
        for iy in 0..=ny {
            let y = ly * (iy as f64) / (ny as f64);
            for ix in 0..=nx {
                let x = lx * (ix as f64) / (nx as f64);
                nodes.push([x, y, z]);
            }
        }
    }
    let nid = |ix: usize, iy: usize, iz: usize| (iz * (ny + 1) + iy) * (nx + 1) + ix;
    let mut elems = Vec::with_capacity(6 * nx * ny * nz);
    for iz in 0..nz {
        for iy in 0..ny {
            for ix in 0..nx {
                let v000 = nid(ix, iy, iz);
                let v100 = nid(ix + 1, iy, iz);
                let v010 = nid(ix, iy + 1, iz);
                let v110 = nid(ix + 1, iy + 1, iz);
                let v001 = nid(ix, iy, iz + 1);
                let v101 = nid(ix + 1, iy, iz + 1);
                let v011 = nid(ix, iy + 1, iz + 1);
                let v111 = nid(ix + 1, iy + 1, iz + 1);
                // 6 positively oriented Kuhn tetrahedra
                elems.push([v000, v100, v110, v111]);
                elems.push([v000, v110, v010, v111]);
                elems.push([v000, v010, v011, v111]);
                elems.push([v000, v011, v001, v111]);
                elems.push([v000, v001, v101, v111]);
                elems.push([v000, v101, v100, v111]);
            }
        }
    }
    (nodes, elems)
}

#[test]
fn tri3_uniaxial_tension_exact_analytical() {
    let l = 0.2;
    let h = 0.05;
    let t = 0.01;
    let e_mod = 210e9;
    let nu = 0.3;
    let f_total = 50_000.0; // 50 kN -> sigma_xx = 100 MPa

    let (nodes, elems) = rect_mesh_tri3(l, h, 10, 4);
    let mut fixed = Vec::new();
    for (i, &[x, _y]) in nodes.iter().enumerate() {
        if x.abs() < 1e-12 {
            fixed.push(2 * i);
        }
    }
    fixed.push(1); // pin node 0 in y to allow free Poisson contraction

    let mut loads = vec![0.0_f64; 2 * nodes.len()];
    let right_nodes: Vec<usize> = nodes
        .iter()
        .enumerate()
        .filter(|&(_, &[x, _])| (x - l).abs() < 1e-12)
        .map(|(i, _)| i)
        .collect();
    let seg_count = right_nodes.len() - 1;
    for k in 0..seg_count {
        let w = 0.5 / (seg_count as f64);
        loads[2 * right_nodes[k]] += f_total * w;
        loads[2 * right_nodes[k + 1]] += f_total * w;
    }

    let sol = solve_static_tri3(
        &nodes,
        &elems,
        e_mod,
        nu,
        t,
        PlaneMode::PlaneStress,
        &fixed,
        &loads,
        SolverMethod::Auto,
        1e-10,
        &FemLimits::default(),
    )
    .expect("TRI3 uniaxial tension must solve");

    assert_eq!(sol.element_type, "TRI3");
    assert!(sol.rel_residual < 1e-10);

    let sigma_ref = f_total / (h * t); // 100e6 Pa
    let dx_ref = sigma_ref * l / e_mod;
    let dy_top_ref = -nu * (sigma_ref / e_mod) * h;

    for &ni in &right_nodes {
        assert!((sol.ux[ni] - dx_ref).abs() / dx_ref < 1e-9);
    }
    // Check Poisson lateral contraction on top edge
    for (i, &[_x, y]) in nodes.iter().enumerate() {
        if (y - h).abs() < 1e-12 {
            assert!((sol.uy[i] - dy_top_ref).abs() / dy_top_ref.abs() < 1e-9);
        }
    }
    for &vm in &sol.elem_vm {
        assert!((vm - sigma_ref).abs() / sigma_ref < 1e-9);
    }
    for &nvm in &sol.nodal_vm {
        assert!((nvm - sigma_ref).abs() / sigma_ref < 1e-9);
    }
}

#[test]
fn quad4_cantilever_and_solver_parity_cholesky_vs_pcg() {
    let l = 0.4;
    let h = 0.05;
    let t = 0.01;
    let e_mod = 210e9;
    let nu = 0.3;
    let p_tip = -10_000.0;

    let (nodes, elems) = rect_mesh_quad4(l, h, 24, 4);
    let mut fixed = Vec::new();
    for (i, &[x, _]) in nodes.iter().enumerate() {
        if x.abs() < 1e-12 {
            fixed.push(2 * i);
            fixed.push(2 * i + 1);
        }
    }

    let mut loads = vec![0.0_f64; 2 * nodes.len()];
    let right_nodes: Vec<usize> = nodes
        .iter()
        .enumerate()
        .filter(|&(_, &[x, _])| (x - l).abs() < 1e-12)
        .map(|(i, _)| i)
        .collect();
    let segs = right_nodes.len() - 1;
    for k in 0..segs {
        let w = 0.5 / (segs as f64);
        loads[2 * right_nodes[k] + 1] += p_tip * w;
        loads[2 * right_nodes[k + 1] + 1] += p_tip * w;
    }

    let limits = FemLimits::default();
    let sol_dir = solve_static_quad4(
        &nodes,
        &elems,
        e_mod,
        nu,
        t,
        PlaneMode::PlaneStress,
        &fixed,
        &loads,
        SolverMethod::DirectCholesky,
        1e-10,
        &limits,
    )
    .expect("QUAD4 direct must succeed");

    let sol_ssor = solve_static_quad4(
        &nodes,
        &elems,
        e_mod,
        nu,
        t,
        PlaneMode::PlaneStress,
        &fixed,
        &loads,
        SolverMethod::SsorPcg,
        1e-9,
        &limits,
    )
    .expect("QUAD4 SSOR-PCG must succeed");

    let sol_jac = solve_static_quad4(
        &nodes,
        &elems,
        e_mod,
        nu,
        t,
        PlaneMode::PlaneStress,
        &fixed,
        &loads,
        SolverMethod::JacobiPcg,
        1e-8,
        &limits,
    )
    .expect("QUAD4 Jacobi-PCG must succeed");

    let i_moment = t * h.powi(3) / 12.0;
    let w_eb = p_tip.abs() * l.powi(3) / (3.0 * e_mod * i_moment);
    // QUAD4 captures bending well (>85% of Euler-Bernoulli on 24x4 mesh)
    assert!(sol_dir.u_max > 0.85 * w_eb && sol_dir.u_max < 1.05 * w_eb);

    // Direct Cholesky, SSOR-PCG, and Jacobi-PCG must agree tightly
    assert!((sol_dir.u_max - sol_ssor.u_max).abs() / sol_dir.u_max < 1e-7);
    assert!((sol_dir.u_max - sol_jac.u_max).abs() / sol_dir.u_max < 1e-6);
    assert!((sol_dir.vm_max - sol_ssor.vm_max).abs() / sol_dir.vm_max < 1e-6);
    assert_eq!(sol_dir.solver, "skyline_cholesky");
    assert_eq!(sol_ssor.solver, "ssor_pcg");
    assert_eq!(sol_jac.solver, "jacobi_pcg");
}

#[test]
fn tet4_3d_cube_uniaxial_tension_exact() {
    let lx = 0.2;
    let ly = 0.1;
    let lz = 0.1;
    let e_mod = 200e9;
    let nu = 0.25;
    let f_total = 100_000.0; // 100 kN on 0.01 m^2 -> sigma_xx = 10 MPa

    let (nx, ny, nz) = (4, 3, 3);
    let (nodes, elems) = box_mesh_tet4(lx, ly, lz, nx, ny, nz);

    // Roller support on x=0 (ux=0), plus 3 minimal constraints to prevent y/z rigid body motion
    // while allowing completely free 3D Poisson contraction in y and z!
    let mut fixed = Vec::new();
    for (i, &[x, y, z]) in nodes.iter().enumerate() {
        if x.abs() < 1e-12 {
            fixed.push(3 * i); // ux = 0
            if y.abs() < 1e-12 && z.abs() < 1e-12 {
                fixed.push(3 * i + 1); // uy = 0 at origin
                fixed.push(3 * i + 2); // uz = 0 at origin
            } else if (y - ly).abs() < 1e-12 && z.abs() < 1e-12 {
                fixed.push(3 * i + 2); // uz = 0 at (0, ly, 0) prevents rotation about x
            }
        }
    }

    // Consistent area-weighted traction on face x = lx (each cell has 2 triangles on x = lx)
    let mut loads = vec![0.0_f64; 3 * nodes.len()];
    let nid = |ix: usize, iy: usize, iz: usize| (iz * (ny + 1) + iy) * (nx + 1) + ix;
    let tri_area = 0.5 * (ly / ny as f64) * (lz / nz as f64);
    let total_area = ly * lz;
    let traction = f_total / total_area;
    for iz in 0..nz {
        for iy in 0..ny {
            let n00 = nid(nx, iy, iz);
            let n10 = nid(nx, iy + 1, iz);
            let n11 = nid(nx, iy + 1, iz + 1);
            let n01 = nid(nx, iy, iz + 1);
            let f_tri_node = traction * tri_area / 3.0;
            // Face diagonal matches Kuhn tetrahedra: (0,0)-(1,1)
            for &ni in &[n00, n10, n11, n00, n11, n01] {
                loads[3 * ni] += f_tri_node;
            }
        }
    }

    let sol = solve_static_tet4(
        &nodes,
        &elems,
        e_mod,
        nu,
        &fixed,
        &loads,
        SolverMethod::Auto,
        1e-10,
        &FemLimits::default(),
    )
    .expect("TET4 3D tension must solve");

    assert!(sol.rel_residual < 1e-10);
    let sigma_ref = f_total / total_area;
    let dx_ref = sigma_ref * lx / e_mod;
    let dy_ref = -nu * (sigma_ref / e_mod) * ly;
    let dz_ref = -nu * (sigma_ref / e_mod) * lz;

    for (i, &[x, y, z]) in nodes.iter().enumerate() {
        if (x - lx).abs() < 1e-12 {
            assert!((sol.ux[i] - dx_ref).abs() / dx_ref < 1e-9);
        }
        if (y - ly).abs() < 1e-12 {
            assert!((sol.uy[i] - dy_ref).abs() / dy_ref.abs() < 1e-9);
        }
        if (z - lz).abs() < 1e-12 {
            assert!((sol.uz[i] - dz_ref).abs() / dz_ref.abs() < 1e-9);
        }
    }
    for &vm in &sol.elem_vm {
        assert!((vm - sigma_ref).abs() / sigma_ref < 1e-9);
    }

    // Verify SSOR-PCG matches direct solver on 3D mesh
    let sol_pcg = solve_static_tet4(
        &nodes,
        &elems,
        e_mod,
        nu,
        &fixed,
        &loads,
        SolverMethod::SsorPcg,
        1e-10,
        &FemLimits::default(),
    )
    .expect("TET4 SSOR-PCG must solve");
    assert!((sol.u_max - sol_pcg.u_max).abs() / sol.u_max < 1e-8);
}

#[test]
fn modal_2d_and_3d_cantilever_natural_frequencies() {
    // 2D QUAD4 cantilever beam: L = 0.5 m, H = 0.05 m, t = 0.01 m, steel (4 elements across height)
    let l = 0.5;
    let h = 0.05;
    let t = 0.01;
    let e_mod = 210e9;
    let nu = 0.3;
    let rho = 7850.0;

    let (nodes, elems) = rect_mesh_quad4(l, h, 24, 4);
    let mut fixed = Vec::new();
    for (i, &[x, _]) in nodes.iter().enumerate() {
        if x.abs() < 1e-12 {
            fixed.push(2 * i);
            fixed.push(2 * i + 1);
        }
    }

    let modal_cons = solve_modal_quad4(
        &nodes,
        &elems,
        e_mod,
        nu,
        rho,
        t,
        PlaneMode::PlaneStress,
        MassType::Consistent,
        &fixed,
        &[],
        4,
        &FemLimits::default(),
    )
    .expect("QUAD4 modal must solve");

    let modal_lump = solve_modal_quad4(
        &nodes,
        &elems,
        e_mod,
        nu,
        rho,
        t,
        PlaneMode::PlaneStress,
        MassType::Lumped,
        &fixed,
        &[],
        4,
        &FemLimits::default(),
    )
    .expect("QUAD4 lumped modal must solve");

    // Euler-Bernoulli 1st bending frequency: f1 = (1.875104^2 / (2*pi*L^2)) * sqrt(E*I / (rho*A))
    let i_m = t * h.powi(3) / 12.0;
    let area = t * h;
    let f1_eb = (1.875_104_07_f64.powi(2) / (2.0 * PI * l * l)) * (e_mod * i_m / (rho * area)).sqrt();

    assert_eq!(modal_cons.freqs_hz.len(), 4);
    assert!(
        modal_cons.max_eigen_residual < 1e-6,
        "QUAD4 modal residual too large: res={:.3e}, iters={}, freqs={:?}",
        modal_cons.max_eigen_residual,
        modal_cons.iterations,
        modal_cons.freqs_hz
    );
    assert!(modal_lump.max_eigen_residual < 1e-6);
    assert!(
        modal_cons.freqs_hz[0] > 0.92 * f1_eb && modal_cons.freqs_hz[0] < 1.08 * f1_eb,
        "Expected f1 near {f1_eb:.2} Hz, got {:.2} Hz",
        modal_cons.freqs_hz[0]
    );
    assert!(modal_cons.freqs_hz[1] > modal_cons.freqs_hz[0]);
    assert!(modal_lump.freqs_hz[0] > 0.88 * f1_eb && modal_lump.freqs_hz[0] < 1.08 * f1_eb);

    // Pure axial 1D-like vibration (nu=0, rollers uy=0 everywhere) matches analytical f_ax = c / (4*L) within 0.5%
    let (n_ax, e_ax) = rect_mesh_quad4(1.0, 0.05, 16, 1);
    let mut fix_ax = Vec::new();
    for (i, &[x, _]) in n_ax.iter().enumerate() {
        fix_ax.push(2 * i + 1); // constrain uy everywhere -> pure axial modes
        if x.abs() < 1e-12 {
            fix_ax.push(2 * i);
        }
    }
    let modal_ax = solve_modal_quad4(
        &n_ax,
        &e_ax,
        e_mod,
        0.0,
        rho,
        t,
        PlaneMode::PlaneStress,
        MassType::Consistent,
        &fix_ax,
        &[],
        2,
        &FemLimits::default(),
    )
    .expect("Axial modal must solve");
    let f_ax_ref = (e_mod / rho).sqrt() / 4.0;
    assert!(
        (modal_ax.freqs_hz[0] - f_ax_ref).abs() / f_ax_ref < 0.005,
        "Axial f1 mismatch: got {:.3} Hz vs ref {:.3} Hz",
        modal_ax.freqs_hz[0],
        f_ax_ref
    );
    assert!(
        (modal_ax.freqs_hz[1] - 3.0 * f_ax_ref).abs() / (3.0 * f_ax_ref) < 0.015,
        "Axial f2 mismatch: got {:.3} Hz vs ref {:.3} Hz",
        modal_ax.freqs_hz[1],
        3.0 * f_ax_ref
    );

    // Added tip mass must strictly lower the fundamental frequency
    let tip_nodes: Vec<(usize, f64)> = nodes
        .iter()
        .enumerate()
        .filter(|&(_, &[x, _])| (x - l).abs() < 1e-12)
        .map(|(i, _)| (i, 0.2))
        .collect();
    let modal_heavy = solve_modal_quad4(
        &nodes,
        &elems,
        e_mod,
        nu,
        rho,
        t,
        PlaneMode::PlaneStress,
        MassType::Consistent,
        &fixed,
        &tip_nodes,
        2,
        &FemLimits::default(),
    )
    .expect("Added-mass modal must solve");
    assert!(modal_heavy.freqs_hz[0] < 0.85 * modal_cons.freqs_hz[0]);

    // 3D TET4 symmetric square cantilever bar -> repeated fundamental bending modes f1 ≈ f2!
    let (nodes3, elems3) = box_mesh_tet4(0.5, 0.05, 0.05, 8, 2, 2);
    let mut fixed3 = Vec::new();
    for (i, &[x, _, _]) in nodes3.iter().enumerate() {
        if x.abs() < 1e-12 {
            fixed3.push(3 * i);
            fixed3.push(3 * i + 1);
            fixed3.push(3 * i + 2);
        }
    }
    let modal3 = solve_modal_tet4(
        &nodes3,
        &elems3,
        e_mod,
        nu,
        rho,
        MassType::Consistent,
        &fixed3,
        &[],
        3,
        &FemLimits::default(),
    )
    .expect("TET4 3D modal must solve");
    assert_eq!(modal3.freqs_hz.len(), 3);
    assert!(modal3.max_eigen_residual < 1e-6);
    // Square cross-section has near-degenerate pair of transverse bending frequencies
    // (small directional split on coarse 2x2 Kuhn diagonal mesh, while 3rd mode is >3x higher)
    let rel_split = (modal3.freqs_hz[1] - modal3.freqs_hz[0]).abs() / modal3.freqs_hz[0];
    assert!(
        rel_split < 0.12 && modal3.freqs_hz[2] > 3.0 * modal3.freqs_hz[1],
        "Expected near-repeated bending modes separated from 3rd mode, got {:?}",
        modal3.freqs_hz
    );

    // Small 2D TRI3 modal test (exercises exact dense_jacobi path, n_free <= 48)
    let (n_sm, e_sm) = rect_mesh_tri3(0.5, 0.1, 3, 2);
    let mut fix_sm = Vec::new();
    for (i, &[x, _]) in n_sm.iter().enumerate() {
        if x.abs() < 1e-12 {
            fix_sm.push(2 * i);
            fix_sm.push(2 * i + 1);
        }
    }
    let modal_sm = solve_modal_tri3(
        &n_sm,
        &e_sm,
        e_mod,
        nu,
        rho,
        t,
        PlaneMode::PlaneStress,
        MassType::Consistent,
        &fix_sm,
        &[],
        3,
        &FemLimits::default(),
    )
    .expect("Small TRI3 modal must solve");
    assert_eq!(modal_sm.solver, "dense_jacobi");
    assert!(modal_sm.freqs_hz[0] > 0.0);
    assert!(modal_sm.max_eigen_residual < 1e-9);
}

#[test]
fn negative_validation_singular_degenerate_and_limits() {
    let (nodes, elems) = rect_mesh_tri3(1.0, 1.0, 2, 2);
    let loads = vec![0.0; 2 * nodes.len()];
    let limits = FemLimits::default();

    // 1) Unconstrained (< 3 fixed DOFs)
    let err = solve_static_tri3(
        &nodes,
        &elems,
        210e9,
        0.3,
        0.01,
        PlaneMode::PlaneStress,
        &[0, 1],
        &loads,
        SolverMethod::Auto,
        1e-10,
        &limits,
    )
    .unwrap_err();
    assert!(matches!(err, FemError::SingularSystem(_)));

    // 2) 3 collinear x-constraints only (free rigid translation in y -> singular matrix!)
    let err_mech = solve_static_tri3(
        &nodes,
        &elems,
        210e9,
        0.3,
        0.01,
        PlaneMode::PlaneStress,
        &[0, 6, 12],
        &loads,
        SolverMethod::Auto,
        1e-10,
        &limits,
    )
    .unwrap_err();
    assert!(matches!(err_mech, FemError::SingularSystem(_)));

    // 3) Invalid E <= 0, nu >= 0.5, NaN
    assert!(matches!(
        solve_static_tri3(&nodes, &elems, 0.0, 0.3, 0.01, PlaneMode::PlaneStress, &[0, 1, 2], &loads, SolverMethod::Auto, 1e-10, &limits),
        Err(FemError::InvalidInput(_))
    ));
    assert!(matches!(
        solve_static_tri3(&nodes, &elems, 210e9, 0.5, 0.01, PlaneMode::PlaneStress, &[0, 1, 2], &loads, SolverMethod::Auto, 1e-10, &limits),
        Err(FemError::InvalidInput(_))
    ));
    assert!(matches!(
        solve_static_tri3(&nodes, &elems, f64::NAN, 0.3, 0.01, PlaneMode::PlaneStress, &[0, 1, 2], &loads, SolverMethod::Auto, 1e-10, &limits),
        Err(FemError::InvalidInput(_))
    ));

    // 4) Degenerate zero-area triangle
    let deg_nodes = vec![[0.0, 0.0], [1.0, 0.0], [2.0, 0.0]];
    assert!(matches!(
        solve_static_tri3(&deg_nodes, &[[0, 1, 2]], 210e9, 0.3, 0.01, PlaneMode::PlaneStress, &[0, 1, 2], &[0.0; 6], SolverMethod::Auto, 1e-10, &limits),
        Err(FemError::DegenerateElement(_))
    ));

    // 5) DoS limits enforcement
    let tiny_limits = FemLimits {
        max_nodes: 4,
        ..FemLimits::default()
    };
    assert!(matches!(
        solve_static_tri3(&nodes, &elems, 210e9, 0.3, 0.01, PlaneMode::PlaneStress, &[0, 1, 2], &loads, SolverMethod::Auto, 1e-10, &tiny_limits),
        Err(FemError::LimitExceeded(_))
    ));

    // 6) Engine info & JSON smoke check
    let info = engine_info();
    assert_eq!(info.license, "Apache-2.0");
    assert_eq!(info.unsafe_code, "forbidden");
    let info_json = json_api::engine_info_json().unwrap();
    assert!(info_json.contains("\"unsafe_code\":\"forbidden\""));
}

#[test]
fn plane_strain_stiffer_and_json_api_roundtrip() {
    let (nodes, elems) = rect_mesh_tri3(0.4, 0.05, 16, 4);
    let mut fixed = Vec::new();
    for (i, &[x, _]) in nodes.iter().enumerate() {
        if x.abs() < 1e-12 {
            fixed.push(2 * i);
            fixed.push(2 * i + 1);
        }
    }
    let mut loads = vec![0.0_f64; 2 * nodes.len()];
    for (i, &[x, _]) in nodes.iter().enumerate() {
        if (x - 0.4).abs() < 1e-12 {
            loads[2 * i + 1] = -2_000.0;
        }
    }

    let s_stress = solve_static_tri3(
        &nodes,
        &elems,
        210e9,
        0.3,
        0.01,
        PlaneMode::PlaneStress,
        &fixed,
        &loads,
        SolverMethod::Auto,
        1e-10,
        &FemLimits::default(),
    )
    .unwrap();
    let s_strain = solve_static_tri3(
        &nodes,
        &elems,
        210e9,
        0.3,
        0.01,
        PlaneMode::PlaneStrain,
        &fixed,
        &loads,
        SolverMethod::Auto,
        1e-10,
        &FemLimits::default(),
    )
    .unwrap();
    assert!(s_strain.u_max < s_stress.u_max);

    // JSON API smoke test for 2D TRI3
    let payload = serde_json::json!({
        "element_type": "TRI3",
        "nodes": nodes,
        "elements": elems,
        "E": 210e9,
        "nu": 0.3,
        "thickness": 0.01,
        "mode": "stress",
        "fixed_dofs": fixed,
        "loads": loads
    })
    .to_string();
    let out = json_api::solve_static_2d_json(&payload).unwrap();
    let parsed: serde_json::Value = serde_json::from_str(&out).unwrap();
    let u_max_json = parsed["u_max"].as_f64().unwrap();
    assert!((u_max_json - s_stress.u_max).abs() / s_stress.u_max < 1e-12);
}

#[test]
fn tet4_3d_negative_checks_mechanism_and_degenerate() {
    let (nodes, elems) = box_mesh_tet4(0.2, 0.1, 0.1, 2, 2, 2);
    let loads = vec![0.0_f64; 3 * nodes.len()];
    let limits = FemLimits::default();

    // Less than 6 fixed DOFs -> SingularSystem
    let err_few = solve_static_tet4(
        &nodes,
        &elems,
        210e9,
        0.3,
        &[0, 1, 2, 3, 4],
        &loads,
        SolverMethod::Auto,
        1e-10,
        &limits,
    )
    .unwrap_err();
    assert!(matches!(err_few, FemError::SingularSystem(_)));

    // 6+ DOFs constrained only along x -> still unconstrained in y/z -> SingularSystem via Cholesky
    let x_only: Vec<usize> = (0..nodes.len()).map(|i| 3 * i).collect();
    let err_mech = solve_static_tet4(
        &nodes,
        &elems,
        210e9,
        0.3,
        &x_only,
        &loads,
        SolverMethod::Auto,
        1e-10,
        &limits,
    )
    .unwrap_err();
    assert!(matches!(err_mech, FemError::SingularSystem(_)));

    // Coplanar degenerate tetrahedron -> DegenerateElement
    let flat_nodes = vec![[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [1.0, 1.0, 0.0]];
    let err_deg = solve_static_tet4(
        &flat_nodes,
        &[[0, 1, 2, 3]],
        210e9,
        0.3,
        &[0, 1, 2, 3, 4, 5],
        &[0.0; 12],
        SolverMethod::Auto,
        1e-10,
        &limits,
    )
    .unwrap_err();
    assert!(matches!(err_deg, FemError::DegenerateElement(_)));
}

#[test]
fn modal_zero_rho_added_masses_no_hang_and_nonconvex_elements_rejected() {
    let limits = FemLimits::default();
    // 1. Subspace modal analysis (n_free = 60 > 48) with rho = 0.0 and 2 concentrated nodal masses (rank = 4)
    let mut nodes = Vec::new();
    for iy in 0..=4 {
        for ix in 0..=6 {
            nodes.push([ix as f64 * (2.0 / 6.0), iy as f64 * 0.25]);
        }
    }
    let mut elems = Vec::new();
    for iy in 0..4 {
        for ix in 0..6 {
            let n0 = iy * 7 + ix;
            let n1 = n0 + 1;
            let n2 = n1 + 7;
            let n3 = n0 + 7;
            elems.push([n0, n1, n2, n3]);
        }
    }
    let mut fixed = Vec::new();
    for iy in 0..=4 {
        let ni = iy * 7;
        fixed.push(2 * ni);
        fixed.push(2 * ni + 1);
    }
    let sol = solve_modal_quad4(
        &nodes,
        &elems,
        210e9,
        0.3,
        0.0,
        0.01,
        PlaneMode::PlaneStress,
        MassType::Consistent,
        &fixed,
        &[(6, 50.0), (13, 50.0)],
        2,
        &limits,
    )
    .expect("rho=0 + added_masses modal solve should succeed without hanging");
    assert_eq!(sol.freqs_hz.len(), 2);
    assert!(sol.freqs_hz[0] > 0.0 && sol.freqs_hz[0].is_finite());

    // Requesting more modes (5) than positive mass rank (4) -> clean InvalidInput, no hang
    let err_rank = solve_modal_quad4(
        &nodes,
        &elems,
        210e9,
        0.3,
        0.0,
        0.01,
        PlaneMode::PlaneStress,
        MassType::Consistent,
        &fixed,
        &[(6, 50.0), (13, 50.0)],
        5,
        &limits,
    )
    .unwrap_err();
    assert!(matches!(err_rank, FemError::InvalidInput(_)));

    // 2. Non-convex boomerang QUAD4 (detJ > 0 at Gauss points, detJ < 0 at vertex (1, 1)) -> DegenerateElement
    let boom_nodes = [[0.0, 0.0], [2.0, 0.0], [0.85, 0.85], [0.0, 2.0]];
    let err_boom = solve_static_quad4(
        &boom_nodes,
        &[[0, 1, 2, 3]],
        210e9,
        0.3,
        0.01,
        PlaneMode::PlaneStress,
        &[0, 1, 3],
        &[0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 1000.0, 0.0],
        SolverMethod::Auto,
        1e-10,
        &limits,
    )
    .unwrap_err();
    assert!(matches!(err_boom, FemError::DegenerateElement(_)));

    // 3. Large-scale collinear TRI3 (base 1e6, height 1e-15 -> area 5e-10 > 1e-18, ratio 5e-22) -> DegenerateElement
    let col_nodes = [[0.0, 0.0], [1e6, 0.0], [5e5, 1e-15]];
    let err_col = solve_static_tri3(
        &col_nodes,
        &[[0, 1, 2]],
        210e9,
        0.3,
        0.01,
        PlaneMode::PlaneStress,
        &[0, 1, 3],
        &[0.0, 0.0, 0.0, 0.0, 0.0, 1000.0],
        SolverMethod::Auto,
        1e-10,
        &limits,
    )
    .unwrap_err();
    assert!(matches!(err_col, FemError::DegenerateElement(_)));
}

#[test]
fn modal_small_systems_zero_rho_added_masses_schur_exact() {
    let limits = FemLimits::default();
    // 1x1, 2x1 and 4x2 QUAD4 meshes with rho=0 and concentrated mass on one tip node (n_free <= 48)
    for &(nx, ny, expected_f1, expected_f2) in &[
        (1_usize, 1_usize, 253.878478_f64, 669.225754_f64),
        (2_usize, 1_usize, 0.0_f64, 0.0_f64),
        (4_usize, 2_usize, 0.0_f64, 0.0_f64),
    ] {
        let (nodes, elems) = rect_mesh_quad4(1.0, 0.5, nx, ny);
        let mut fixed = Vec::new();
        for (i, &[x, _]) in nodes.iter().enumerate() {
            if x.abs() < 1e-12 {
                fixed.push(2 * i);
                fixed.push(2 * i + 1);
            }
        }
        let tip_node = (ny + 1) * (nx + 1) - 1;
        let sol = solve_modal_quad4(
            &nodes,
            &elems,
            210e9,
            0.3,
            0.0,
            0.01,
            PlaneMode::PlaneStress,
            MassType::Consistent,
            &fixed,
            &[(tip_node, 50.0)],
            2,
            &limits,
        )
        .expect("Small rho=0 + added_masses modal solve must converge via Schur-Guyan");
        assert_eq!(sol.freqs_hz.len(), 2);
        assert!(
            sol.max_eigen_residual < 1e-11,
            "mesh {nx}x{ny}: residual {:.3e} exceeds 1e-11",
            sol.max_eigen_residual
        );
        assert!(sol.freqs_hz[0] > 0.0 && sol.freqs_hz[1] > sol.freqs_hz[0]);
        if expected_f1 > 0.0 {
            assert!(
                (sol.freqs_hz[0] - expected_f1).abs() / expected_f1 < 1e-6,
                "1x1 f1 mismatch: got {:.6}, expected {:.6}",
                sol.freqs_hz[0],
                expected_f1
            );
            assert!(
                (sol.freqs_hz[1] - expected_f2).abs() / expected_f2 < 1e-6,
                "1x1 f2 mismatch: got {:.6}, expected {:.6}",
                sol.freqs_hz[1],
                expected_f2
            );
        }
    }
}

#[test]
fn static_extreme_load_scaled_von_mises_finite() {
    let limits = FemLimits::default();
    let (nodes, elems) = rect_mesh_quad4(1.0, 0.5, 1, 1);
    let fixed = [0_usize, 1, 4, 5]; // x = 0 fixed
    let mut loads = vec![0.0_f64; 2 * nodes.len()];
    // Total horizontal tension 1e160 N on area h*t = 0.5 * 0.01 = 0.005 m^2 -> sigma_xx = 2e162 Pa
    loads[2] = 0.5e160;
    loads[6] = 0.5e160;

    let sol = solve_static_quad4(
        &nodes,
        &elems,
        210e9,
        0.0,
        0.01,
        PlaneMode::PlaneStress,
        &fixed,
        &loads,
        SolverMethod::DirectCholesky,
        1e-10,
        &limits,
    )
    .expect("Extreme load 1e160 N must produce scaled finite von Mises stress");

    assert!(sol.vm_max.is_finite() && sol.vm_max > 0.0);
    assert!(
        (sol.vm_max - 2.0e162).abs() / 2.0e162 < 1e-10,
        "Expected vm_max ~ 2e162, got {:.6e}",
        sol.vm_max
    );
    assert!(sol.u_max.is_finite() && sol.u_max > 0.0);
}
