# Active Blockers

No immediate blocking technical failures for Milestone 7: Knowledge, retrieval and cognitive planning (Days 111-130). Day 115 (Create software and developer documentation source registry) is fully implemented, verified with 1,367 passed polyglot tests across all 5 CI stages, and awaiting human review.

## Environment Prerequisites Log (Upcoming Phases)
- **Item:** `apps/desktop/node_modules` (Vite / TypeScript compiler `tsc` / React packages) is not installed on the clean checkout host.
- **Affected Milestone:** Day 106/107 desktop UI bundling (`npm run build` / Vite visual preview).
- **Impact:** Does not block automated verification—Node 22 native TypeScript tests (`npm test` via `--experimental-strip-types`, 18 passed), Python packaging/AST/HTTP contract checks, and Rust/Tauri checks all pass. Running the Vite bundler or desktop GUI live preview requires human-approved frontend dependency installation (`npm install` / `pnpm install`) before packaging.
- **Owner:** Desktop Frontend / Release Engineering.
- **Item:** Nix (`nix`) and QEMU (`qemu-system-aarch64`, `qemu-system-x86_64`) are not currently installed on the host.
- **Affected Milestone:** Days 300-324 (Linux agent and SYSTEM MIND OS foundation).
- **Impact:** Not blocking Day 001-010 research/architecture; mock adapters are currently used. When approaching Day 300, isolated VM tooling or installation will be planned with explicit human approval.
- **Owner:** Platform Engineering.
