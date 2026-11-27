# DAY 109 — Application Ownership Classification & User-App Exclusions

## 1. Objective & Architectural Scope
Harden and exhaustively test SYSTEM MIND X's tripartite application ownership classification (`SYSTEM_MANAGED`, `VENDOR_MANAGED`, `USER_MANAGED`) and deterministic user-application exclusion gates without introducing parallel implementations, ambient shell authority, or invasive surveillance.

## 2. Hardening Gaps Closed (Existing Implementation Inspection)
Inspection of the existing ownership/exclusion stack surfaced concrete defects in:
1. **`src/system_mind/applications/classifier.py` (`ApplicationOwnershipClassifier.classify_path`)**:
   - **APFS Data Volume & Path Traversal Bypass**: `SYSTEM_CORE_PREFIXES` previously included bare `"/system/"` without path normalization (`..` collapse) or excluding writable APFS Data mounts (`/System/Volumes/Data/...`). As a result, user applications installed under `/System/Volumes/Data/Applications/...` or unnormalized traversal paths (`/System/Library/../../Applications/...`) could be misclassified as `SYSTEM_MANAGED` with `is_excluded_from_autonomous_updates=False`.
   - **Developer Toolchain Coverage**: Added toolchain path patterns (`/.cargo/`, `/.rustup/`, `/.pyenv/`, `/.nvm/`, `/.conda/`) to `DEVELOPER_CONFIG_PATTERNS`.
2. **`src/system_mind/applications/exclusion.py` (`UserAppExclusionEnforcer`)**:
   - **`VENDOR_MANAGED` Exclusion Gap**: `evaluate_profile()` previously checked `USER_MANAGED` and fell through `ComponentOwnership.VENDOR_MANAGED` to `SYSTEM_CORE_ELIGIBLE` (`is_excluded=False`), contradicting `SC-02` and `VersionHistoryTracker.evaluate_update_permission(VENDOR_MANAGED)`.
   - **Spoofed/Excluded Claimed-System Profiles**: `evaluate_profile()` now fails safe (`EXCL-RULE-07`) when `is_excluded_from_autonomous_updates=True` or when a profile claiming `SYSTEM_MANAGED` points to an `install_path` outside immutable OS core prefixes.
   - **Action Exclusion Coverage**: `evaluate_action_exclusion()` now blocks unattended (`user_approved=False`) actions targeting either `USER_MANAGED` or `VENDOR_MANAGED` components and catches `SYSTEM_MANAGED`/`VENDOR_MANAGED` spoofing on user-managed paths.
3. **`src/system_mind/applications/gui_inventory.py` (`classify_ownership_and_category`)**:
   - Normalizes `.`/`..` path segments before evaluating OS system prefixes so traversal paths outside `/System/` cannot gain `SYSTEM_MANAGED` status.
4. **`src/system_mind/applications/profile.py` (`record_ownership_transition`)**:
   - Updates `is_excluded_from_autonomous_updates = 1` when transitioning a profile into either `USER_MANAGED` or `VENDOR_MANAGED`.
5. **`src/system_mind/updates/validator.py` (`SystemUpdatePolicyValidator.validate_proposal`)**:
   - Enforces `SC-02` consistency between `proposal.ownership`, `UpdateTierSpecification.ownership`, and path classification of `proposal.target_components`, preventing `OS_SECURITY_HOTFIX` tier spoofing from touching `USER_MANAGED` or `VENDOR_MANAGED` targets.

## 3. Core Invariants
- **`INV-OWN-01` (Fail-Safe Ownership Default, `SC-02`)**: Unknown, unverified, APFS Data-volume, third-party, vendor-managed, project-local, and developer-toolchain paths fail safe to protected ownership (`USER_MANAGED` or `VENDOR_MANAGED`) with `is_excluded_from_autonomous_updates = True`.
- **`INV-OWN-02` (Path Normalization & Traversal Immunity)**: Classification and exclusion gates collapse `..`/`.` segments and block `/System/Volumes/Data/...` prior to immutable OS root matching.
- **`INV-OWN-03` (Action & Update-Proposal Alignment, `SC-02`)**: Neither `UserAppExclusionEnforcer.evaluate_action_exclusion()` nor `SystemUpdatePolicyValidator.validate_proposal()` permits autonomous (`user_approved=False` / `is_autonomous_caller=True`) mutation of `USER_MANAGED` or `VENDOR_MANAGED` targets, even when tier or `target_ownership` fields are spoofed.
- **`INV-OWN-04` (Universal `Scan != Safe`, `SC-03`)**: Audit/classification summaries enforce `scan_proves_safe = False`; exclusion classification records update governance, never code safety.
- **`INV-OWN-05` (Zero Ambient Shell & Non-Surveillance, `SC-01` / `SC-04`)**: Pure Python path/metadata classification only; zero shell subprocesses, zero file execution, and no inspection of personal folder contents.

## 4. Explicit I/O, Error, Permission & Platform Behavior
| Condition / Input | Output / Behavior | Error / Fallback Semantics |
|---|---|---|
| Immutable OS Core path (`/System/Applications/...`, `/System/Library/...`, `/System/Cryptexes/...`, `/System/Volumes/Preboot/Cryptexes/...`, `C:\Windows\System32\...`, `/lib/systemd/...`) | `SYSTEM_MANAGED`, `is_excluded=False` (still subject to update tier/signature/consent gates) | Empty/unknown path fails safe to `USER_MANAGED` (`is_excluded=True`) |
| APFS writable data path (`/System/Volumes/Data/...`) or traversal (`/System/Library/../../Applications/...`) | Classified as `USER_MANAGED`, `is_excluded=True` | Never promoted to `SYSTEM_MANAGED` |
| `VENDOR_MANAGED` app or firmware suite | `ExclusionVerdict(is_excluded=True, matching_rule="EXCL-RULE-06")` | Autonomous action/update rejected without explicit user approval |
| Spoofed `ActionContract` or `SystemUpdateProposal` (`USER_MANAGED` path labeled `SYSTEM_MANAGED`, or tier/ownership mismatch) | Deterministic violation string (`permitted=False` / `allowed=False`) | Raises no unhandled exception; returns explicit denial rationale |
| Audit summary dataclass with `scan_proves_safe=True` | `ValueError` (`SC-03`) | Hard charter invariant block |
| Privileged OS permissions / non-macOS host | Zero elevated privileges needed; Windows & Linux prefixes supported | Unknown OS paths fail safe to `USER_MANAGED` + `is_excluded=True` |
