## Summary

<!-- Briefly describe what changed and why. Link related issues (e.g. Closes #123). -->

## Scope

- [ ] Calculation Engine / Units / Solvers (`openmath/engine`)
- [ ] Native Rust Crates (`crates/`)
- [ ] File Formats & Exporters (`.mcdx`, `.xmcd`, PDF, DOCX, `openmath/exporters`)
- [ ] Server / MCP / Security (`openmath/server.py`, `openmath/mcp_server.py`)
- [ ] Web UI / Desktop (`web/`, `desktop/`)
- [ ] Docs / CI / Templates

## Checklist

- [ ] Focused, minimal diff matching repository conventions.
- [ ] Added or updated automated tests (`tests/`, Rust `#[test]`, or Playwright E2E).
- [ ] `ruff check openmath tests` and `pytest -q --tb=short` pass locally.
- [ ] If Rust files changed: `cargo test --locked` and `cargo clippy --all-targets -- -D warnings` pass.
- [ ] If frontend files changed: `npm run build` passes cleanly.
- [ ] **License hygiene:** 0 GPL/AGPL code or dependencies introduced.
- [ ] **Privacy check:** No local absolute paths, credentials, or confidential files committed.
- [ ] **CLA:** I have read [CLA.md](CLA.md) and agree to sign it (comment `I have read the CLA Document and I hereby sign the CLA` on this PR if this is my first contribution).
