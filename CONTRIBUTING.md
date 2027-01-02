# Contributing to OpenMath

Thank you for helping build an open-source engineering calculation notebook with live units, symbolic CAS, ODE/PDE/FEM solvers, and publication-grade PDF/DOCX export.

---

## Local Development Setup

### Prerequisites
- **Python** 3.11 or 3.12
- **Node.js** 20+ (for the React/TypeScript worksheet UI in `web/`)
- **Rust** stable toolchain 1.89+ (`rustup`, with `clippy` and `rustfmt`) for native PyO3 crates (`crates/openmath-excel`, etc.)

### 1. Python Backend & Native Extensions

```bash
git clone https://github.com/ZuyVladislav/OpenMath.git
cd OpenMath

python -m venv .venv
# Linux/macOS:
source .venv/bin/activate
# Windows (PowerShell):
.venv\Scripts\Activate.ps1

python -m pip install --upgrade pip maturin
pip install -e ".[dev]"

# Optional: build native Rust Excel calculation engine
maturin develop --release --manifest-path crates/openmath-excel/Cargo.toml
```

### 2. Web Frontend (`web/`)

```bash
cd web
npm ci
npm run build
```

### 3. Running OpenMath Locally

```bash
openmath serve --host 127.0.0.1 --port 8765
# Open http://127.0.0.1:8765 in your browser
```

---

## Verification Commands (Run Before Opening a PR)

```bash
# Python lint & test suite
ruff check openmath tests
pytest -q --tb=short

# Rust unit tests & strict Clippy (when crates/ changed)
cargo test --manifest-path crates/openmath-excel/Cargo.toml --locked
cargo clippy --manifest-path crates/openmath-excel/Cargo.toml --all-targets -- -D warnings

# Frontend production build (when web/ changed)
cd web && npm run build
```

---

## License Hygiene & Clean-Room Policy

OpenMath is licensed under **Apache-2.0**. Every pull request must preserve strict license clarity:

1. **Zero GPL/AGPL dependencies:** Do not vendor, copy, or add required code or dependencies licensed under GPL or AGPL.
2. **Clean-room compatibility:** `.mcdx` / `.xmcd` interoperability and engineering formulas must be implemented from open specifications and public mathematical references. Never commit proprietary binaries, DLLs, or copyrighted user files.
3. **Offline-first UI:** Keep the frontend self-contained without external tracking or analytics scripts.
4. **No private paths or secrets:** Never commit machine-local absolute paths, tokens, or credentials.

---

## Contributor License Agreement (CLA)

Before a pull request from an external contributor can be merged, the author must sign our lightweight [Individual Contributor License Agreement (CLA.md)](CLA.md) (based on Apache ICLA v2.2).

You only need to sign once by posting this comment on your pull request:

```text
I have read the CLA Document and I hereby sign the CLA
```

---

## Commit Convention & Pull Requests

Use Conventional Commits (`feat(...):`, `fix(...):`, `perf(...):`, `docs:`, `test:`, `chore:`):
- Keep PRs focused on one logical change.
- Add automated regression tests in `tests/` (and Rust `#[test]` units when modifying `crates/`).
- Ensure all CI checks (`Python`, `Rust`, `Web Build`, `Playwright E2E`, `CLA Check`) pass.
