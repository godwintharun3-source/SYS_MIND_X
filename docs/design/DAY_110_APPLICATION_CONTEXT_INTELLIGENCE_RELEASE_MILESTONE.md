# DAY 110 — Application Context Intelligence Milestone 6 Release Architecture

## 1. Objective & Scope
Certify and release **Milestone 6: Application context intelligence** (Days 091–110), synthesizing installed GUI/CLI inventory, tripartite component ownership (`SYSTEM_MANAGED`, `VENDOR_MANAGED`, `USER_MANAGED`), publisher/signing/notarization evidence, version downgrade auditing, bundle/support directory footprints, running process associations, Mach-O/declared dependency graphs, resource baselines, permissions/entitlements, evidence-labeled purpose classification, user-approved workflow tags, behavioural baselines, non-disruptive deviation detection, the unified 360-degree Profile Detail API, sandboxed desktop UI, usage metadata privacy controls, anomalous bundle hardening, and ownership/exclusion tests.

## 2. Release Coordinator & Packaging Verification Design
Following the Day 064 (`macos_companion_release.py`) and Day 090 (`digital_twin_release.py` / `coordinator.py`) release pattern without duplicating existing business logic:
1. **`src/system_mind/applications/milestone_release.py` (`ApplicationContextMilestoneCoordinator`)**:
   - Composes existing subsystems (`DatabaseMigrator`, `ApplicationProfileEngine`, `ApplicationProfileDetailApi`, `UsagePrivacyController`, `UserAppExclusionEnforcer`) behind a single read/audit coordinator.
   - `get_status()` summarizes persistent counts across Milestone 6 schema tables (profiles, ownership exclusions, CLI tools, version history, directory mappings, process associations, dependency edges, resource baselines, permissions, purposes, user tags, workflow contexts, behaviour baselines, deviations, privacy policies/redactions) and runs `PRAGMA integrity_check` + WAL check.
   - `seed_mock_tripartite_dataset()` populates an isolated synthetic `:memory:` / temporary SQLite database covering `SYSTEM_MANAGED`, `VENDOR_MANAGED`, and `USER_MANAGED` profiles and linked facets strictly for deterministic CLI/CI validation without inspecting personal folders.
   - `generate_milestone_report()` yields a frozen `ApplicationContextMilestoneReport` verifying `0025`–`0037` migrations, `SC-01`..`SC-05`, `AG-01`–`AG-08`, and `scan_proves_safe = False`.
2. **`src/system_mind/packaging/application_context_release.py` (`ApplicationContextReleaseValidator`)**:
   - Audits all **21** `src/system_mind/applications/` domain modules and Milestone 6 CLI tools with AST `SC-01` static checks (`shell=True`, `os.system`, etc.).
   - Audits all **13** Milestone 6 database migrations (`0025`–`0037`) for existence and reversible `-- UP` / `-- DOWN` sections.
   - Audits all **20** Milestone 6 packaging validators (`DAY 091`–`DAY 110`), **20** design notes, release report (`docs/records/APPLICATION_CONTEXT_INTELLIGENCE_MILESTONE_6_REPORT.md`), desktop UI modules, and runtime charter invariants (`SC-02`, `SC-03`, `SC-04`).
3. **`tools/run_application_context_milestone.py`**:
   - Developer/release CLI offering `--audit-milestone`, `--seed-mock`, `--summary`, `--in-memory`, `--db-path`, `--markdown`, `--json`, and `--output`.

## 3. Core Charter & Release Invariants
- **`INV-REL6-01` (Zero Ambient Shell & Static Safety, `SC-01`)**: Release coordinator, packaging validator, and CLI never invoke `shell=True` or ambient OS execution.
- **`INV-REL6-02` (Ownership Segregation Preservation, `SC-02` / `AG-03`)**: Coordinator reports verify all `USER_MANAGED` and `VENDOR_MANAGED` applications retain autonomous-update exclusions via `UserAppExclusionEnforcer.evaluate_profiles_batch()`.
- **`INV-REL6-03` (Universal `Scan != Safe`, `SC-03`)**: `ApplicationContextCoordinatorConfig`, `ApplicationContextStatusSummary`, `ApplicationContextMilestoneReport`, and `ApplicationContextReleaseAuditResult` reject `scan_proves_safe=True` at instantiation (`ValueError`).
- **`INV-REL6-04` (Non-Surveillance Boundary, `SC-04` / `NG-02`)**: Synthetic mock fixtures and API views contain zero personal folders (`~/Documents`, `~/Desktop`, `~/Downloads`, `~/.ssh`), keystrokes, clipboard, or screen captures.
- **`INV-REL6-05` (Honest Capability & Environment Labeling, `AG-05`)**: Non-macOS targets and unentitled TCC probes degrade to `UNSUPPORTED` / `DENIED_TCC`; Vite bundler execution (`npm run build`) on this clean checkout without `apps/desktop/node_modules` is documented honestly as unrun while Node 22 `--experimental-strip-types` TypeScript tests execute cleanly.

## 4. Explicit I/O, Error, Permission & Platform Matrix
| Input / Condition | Output / Behavior | Error / Fallback Semantics |
|---|---|---|
| `ApplicationContextReleaseValidator.audit()` | Returns `ApplicationContextReleaseAuditResult(valid=..., scan_proves_safe=False)` | Lists exact missing files, AST violations, migration rollback gaps, or invariant failures |
| `ApplicationContextMilestoneCoordinator` (`:memory:` or WAL SQLite) | Applies migrations `0001`–`0037`; aggregates counts & privacy/exclusion posture | Missing optional tables degrade counts to `0`; `PRAGMA integrity_check` failure reflected honestly |
| `scan_proves_safe=True` on any release dataclass | Raises `ValueError` immediately (`SC-03`) | Hard charter enforcement; never bypassed |
| Unprivileged host / no sudo / no `node_modules` | Coordinator & Python/Rust/Node22 TS tests run unprivileged | Bundler step documented in `docs/BLOCKERS.md` (`AG-05`), never faked |
