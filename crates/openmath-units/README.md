# openmath-units

Fast dynamic physical units, dimensional analysis, affine temperatures, rational exponents, and
unit-aware vectors/matrices in pure Rust (`#![forbid(unsafe_code)]`, `Apache-2.0`), with first-class
bindings for **Rust**, **Python (`PyO3` / `abi3-py310`)**, and **WebAssembly (`wasm-bindgen`)**.

Part of [OpenMath Studio](https://github.com/ZuyVladislav/OpenMath).

## Highlights

- **Exact rational dimensions (`L, M, T, I, Θ, N, J` + plane angle `rad` + `bit`)**:
  Supports fractional powers natively — e.g. fracture toughness `MPa * sqrt(m)` (`L^(-1/2)*M*T^-2`),
  `sqrt(m/s^2)` (`L^(1/2)*T^-1`), and Manning roughness `m^(2/3)`.
- **Zero-allocation O(1) cold start & built-in lookup**:
  SI + all 20+ metric prefixes (Latin `y..Y`, `u`/`μ`/`µ`, and Cyrillic GOST `п..Т`, `мк`),
  GOST (RU + EN) engineering nomenclature, Imperial / US Customary (`in`, `ft`, `lbf`, `kip`, `psi`,
  `ksi`, `Btu`, `gal`, `bbl`, `mph`, `knot`, `rpm`), plus runtime `define_unit` / `define_base_unit`.
- **Honest affine temperature physics**:
  - `0 °C = 273.15 K = 32 °F`, `100 °C = 373.15 K = 212 °F`, `-40 °C = -40 °F`
  - `20 °C + 10 Δ°C = 30 °C`, `30 °C - 20 °C = 10 Δ°C`, `2 * 10 Δ°C = 20 Δ°C`
  - `20 °C + 20 °C`, `2 * 20 °C`, and `20 °C / 10 K` return explicit `UnitError::OffsetUnitOperation`.
- **Full engineering expression parser**:
  Parses Unicode exponents (`кН·м/мм³`, `м²/с`, `с⁻¹`), `sqrt(...)`, `cbrt(...)`, and compound
  expressions like `50*кН*м / (20*мм)^3` -> `6250 МПа`.
- **Vectorized `QuantityArray` / `QuantityMatrix`**:
  Contiguous `Vec<f64>` with a single shared `Unit`, O(1) dimensional checking, linear-pass
  `convert_to`, element-wise arithmetic, `dot`, and cache-friendly `matmul`.
- **Safety**: `#![forbid(unsafe_code)]`, finite-value checks (`NaN`/`Inf` rejected), anti-DoS
  limits on input length, nesting depth, token count, and array size.

## Rust Example

```rust
use openmath_units::{QuantityArray, UnitRegistry};

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let reg = UnitRegistry::new();

    // Evaluate an engineering expression with Russian GOST units and convert to MPa
    let sigma = reg.eval_expr_to("50*кН*м / (20*мм)^3", "МПа")?;
    assert!((sigma.value - 6250.0).abs() < 1e-9);

    // Rational exponents: fracture toughness K_Ic
    let k_ic = reg.convert(55.0, "MPa * sqrt(m)", "ksi * sqrt(in)")?;
    assert!((k_ic - 50.0526).abs() < 1e-3);

    // Affine temperatures & temperature intervals
    let t_final = reg.eval_expr("20 °C + 10 Δ°C")?;
    assert!((t_final.value - 30.0).abs() < 1e-12);
    assert!(reg.eval_expr("20 °C + 20 °C").is_err());

    // Unit-aware matrix multiplication: [2x2 kN] * [2x2 m] -> [2x2 kJ]
    let f = QuantityArray::matrix(vec![1.0, 2.0, 3.0, 4.0], 2, 2, reg.parse_unit("kN")?)?;
    let d = QuantityArray::matrix(vec![5.0, 6.0, 7.0, 8.0], 2, 2, reg.parse_unit("m")?)?;
    let w = f.matmul(&d)?.convert_to(&reg.parse_unit("kJ")?)?;
    assert_eq!(w.data(), &[19.0, 22.0, 43.0, 50.0]);
    Ok(())
}
```

## Python (`PyO3`) Example

```python
import openmath_units as ou

q = ou.eval_unit_expr("50*кН*м / (20*мм)^3", "МПа")
assert abs(q.value - 6250.0) < 1e-9

vals_psi = ou.convert_batch([1.0, 10.0, 100.0], "MPa", "psi")
```

## License

Licensed under the Apache License, Version 2.0 (`Apache-2.0`).
