# DAY 108 — Architecture Design Note: Renamed, Unsigned & Partially Installed Applications

**Component:** Application Bundle Anomaly Inspector (`ApplicationAnomalyInspector`), Hardened `GuiAppInventoryCollector`, and Cross-Engine Resilience Tests  
**Layer:** Layer 4 / Layer 6 (Application Profiling & Deterministic Anomaly Classification)  
**Date:** 2026-11-26  
**Status:** Approved for Implementation

---

## 1. Context & Purpose

Days 091–107 built the eleven-facet `ApplicationProfileDetail` ecosystem, Profile API, desktop UI, and privacy controls under the assumption of clean, well-formed `.app` bundles. Real-world hosts contain edge-case bundles:
1. **Renamed Applications:** Bundles whose `.app` folder name or install path changed (e.g., `/Applications/MyEditorCopy.app` with internal `CFBundleIdentifier = com.microsoft.VSCode`), renamed `CFBundleExecutable` binaries, or third-party/user copies claiming spoofed `com.apple.*` bundle identifiers outside `/System/`.
2. **Unsigned & Broken-Signature Applications:** Homebrew/developer/local utilities with no `Contents/_CodeSignature`, ad-hoc signatures (`SignatureStatus.ADHOC`), tampered cryptographic seals (`SignatureStatus.SIGNED_INVALID`), or missing Gatekeeper notarization tickets.
3. **Partially Installed Applications:** Interrupted installations, `.appdownload` / `.partial` / `.download` staging bundles, `.app` directories missing `Contents/Info.plist`, bundles with missing declared executables (`CFBundleExecutable` absent on disk), zero-byte/truncated Mach-O executables, and broken `@rpath` dynamic library dependencies.

Day 108 delivers:
> **Test renamed, unsigned and partially installed applications.**  
> Understand installed applications, ownership, publishers, dependencies, permissions and observed behaviour without invasive user surveillance.

---

## 2. Findings & Hardening Changes Identified

Inspection of `src/system_mind/applications/gui_inventory.py` revealed three real bugs on edge-case bundles:
1. **Speculative `NOTARIZED` Assignment on Unsigned Bundles:** `GuiAppInventoryCollector.scan_single_bundle()` previously assigned `SignatureStatus.NOTARIZED` and `SigningAuthority.DEVELOPER_ID` to all non-Apple bundles without inspecting `Contents/_CodeSignature` or invoking signing verification. Fix: inspect `Contents/_CodeSignature` presence; bundles lacking a code signature directory default honestly to `SignatureStatus.UNSIGNED` / `SigningAuthority.UNKNOWN`, while third-party signed bundles remain `SignatureStatus.UNKNOWN` until verified via `SigningEvidenceExtractor`.
2. **Spoofed `com.apple.*` Ownership Leakage:** `classify_ownership_and_category()` previously classified any bundle with `bundle_id.startswith("com.apple.")` as `SYSTEM_MANAGED` even when placed in user-writable `/Applications/` or `~/Applications/`. Fix: require `/System/` ancestry (or genuine preinstalled system root) for `SYSTEM_MANAGED`; otherwise fail-safe to `USER_MANAGED` (`is_excluded_from_autonomous_updates = True`) and annotate spoof/relocation metadata.
3. **Incomplete Rename & Partial-Install Visibility:** `compute_deltas()` ignored `install_path`, `display_name`, and `install_completeness` transitions, and `scan_single_bundle()` recorded no metadata distinguishing partial missing/truncated executables, missing `Info.plist` stubs, or folder-to-plist rename drift. Fix: annotate structural metadata (`install_completeness`, `executable_exists`, `is_partial_install`, `is_renamed_bundle`, `has_code_signature`) on `ApplicationProfile`, update `compute_deltas()`, and add read-only `ApplicationAnomalyInspector` in `src/system_mind/applications/anomalous_apps.py` to report incomplete/corrupt `.app` stubs without breaking `scan_single_bundle() -> None` contracts.

---

## 3. Invariants & Safety Constraints

- **`INV-ANOM-01` (Zero Ambient Shell Authority — `SC-01`)**: Structural anomaly inspection uses pure Python `pathlib`, `plistlib`, and Mach-O magic-byte header reads (4–8 bytes only). Never invokes shell commands or launches untrusted binaries.
- **`INV-ANOM-02` (Fail-Safe Ownership Sovereignty — `SC-02`)**: Renamed, unsigned, ad-hoc, and partially installed user applications default strictly to `ComponentOwnership.USER_MANAGED` with `is_excluded_from_autonomous_updates = True` and `is_user_managed_protected = True`. Autonomous systems may never auto-update, overwrite, or delete them.
- **`INV-ANOM-03` (Universal 'Scan != Safe' — `SC-03`)**: Enforced across `AnomalousApplicationFinding`, `AnomalousApplicationReport`, `AnomalousAppsAuditResult`, and enriched profiles (`scan_proves_safe = False`). Absence of structural anomalies does not prove runtime safety.
- **`INV-ANOM-04` (Non-Surveillance Privacy Boundary — `SC-04`)**: Inspection paths must pass `validate_usage_path_boundary` (personal folders `~/Documents`, `~/Desktop`, `~/Downloads`, `~/Pictures`, `~/Music`, `~/Movies`, `~/.ssh`, `~/.aws`, `~/.gnupg`, `~/.kube` and personal document extensions rejected with `ValueError`).
- **`INV-ANOM-05` (Zero Unrestricted Execution)**: Unsigned, tampered, or partially installed binaries are inspected statically/metadata-only and never executed (`NG-04`).
- **`INV-ANOM-06` (Honest Unsupported / Permission-Denied Behaviour — `AG-05`)**: Non-macOS targets and unreadable `PermissionError` directories produce explicit degraded/unreadable findings (`UNREADABLE_BUNDLE` / `UNSUPPORTED_CODESIGN`) cleanly rather than crashing or fabricating trust evidence.

---

## 4. Inputs, Outputs, Errors & Unsupported Behavior

| Aspect | Specification |
| :--- | :--- |
| **Inputs** | Filesystem scan roots (`List[Path]`), individual `.app` bundle / binary paths, optional baseline `List[ApplicationProfile]` for rename tracking, `mock: bool` flag, and optional `SigningEvidenceExtractor`. |
| **Outputs** | `AnomalousApplicationReport` containing typed `AnomalousApplicationFinding` records across `ApplicationAnomalyCategory` (`RENAMED_BUNDLE`, `RENAMED_EXECUTABLE`, `UNSIGNED_BUNDLE`, `ADHOC_SIGNED`, `BROKEN_SIGNATURE`, `PARTIAL_MISSING_PLIST`, `PARTIAL_MISSING_EXECUTABLE`, `PARTIAL_TRUNCATED_BINARY`, `PARTIAL_STAGING_BUNDLE`, `SPOOFED_SYSTEM_BUNDLE_ID`, `UNREADABLE_BUNDLE`), plus `GuiAppInventoryResult` & `GuiAppInventoryDelta`. |
| **Permissions Required** | Read-only directory traversal (`os.scandir` / `Path.iterdir`) in unprivileged user space; no root/sudo or Full Disk Access overrides. |
| **Error States** | Protected privacy path -> `ValueError("SC-04 ...")`; missing scan root -> ignored gracefully with empty/partial summary; unreadable directory (`PermissionError`) -> explicit `UNREADABLE_BUNDLE` finding; `corrupt Info.plist` -> explicit `PARTIAL_CORRUPT_PLIST` finding. |
| **Unsupported Platform** | Non-macOS targets report static structural Mach-O / plist / `_CodeSignature` checks accurately while native `codesign`/`spctl` live checks degrade to non-Darwin fallback (`SigningAuthority.UNKNOWN`, `NotarizationStatus.UNKNOWN`) unless running under verified mocks. |
