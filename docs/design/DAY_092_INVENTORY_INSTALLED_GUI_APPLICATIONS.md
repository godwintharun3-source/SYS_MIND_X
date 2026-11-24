# DAY 092: Inventory Installed GUI Applications and Application Identifiers

## 1. Executive Summary & Architectural Purpose

Continuing **Milestone 6: Application profiling and runtime boundaries (Days 091–115)**, Day 092 focuses on the discovery, structural introspection, and inventory tracking of installed Graphical User Interface (GUI) applications.

On macOS and modern desktop platforms, GUI applications represent the primary vector through which human users interact with software, web services, and peripheral devices. However, applications originate from diverse distribution channels with radically different trust profiles:
- Read-only Apple platform core bundles in `/System/Applications` (`SYSTEM_MANAGED`).
- Commercial enterprise software deployed via MDM or signed PKG installers (`VENDOR_MANAGED`).
- User-installed applications in `/Applications` or `~/Applications` sourced from the Mac App Store, Homebrew Casks, manual DMGs, or developer builds (`USER_MANAGED`).

Day 092 implements the **`GuiAppInventoryCollector`** to perform read-only, non-invasive discovery of application bundles (`.app`), extracting reverse-DNS identifiers (`CFBundleIdentifier`), marketing versions, build numbers, Mach-O binary architectures, code signing provenance, App Sandbox status, and package manager provenance. Crucially, all discovered applications are transformed into authoritative **`ApplicationProfile`** records (established in Day 091) and persistently recorded in SQLite migration `0025_application_profiles_and_ownership.sql` without violating user privacy or surveillance boundaries.

---

## 2. Core Architectural & Safety Invariants

```
+---------------------------------------------------------------------------------------------------+
|                            GUI APPLICATION INVENTORY SAFETY INVARIANTS                            |
+---------------------------------------------------------------------------------------------------+
|  INV-GUI-01: Read-Only Passive Bundle Discovery (/Applications, /System/Applications, ~/Apps)     |
|  INV-GUI-02: Structural Metadata Extraction (CFBundleIdentifier, Name, Version, Executable)       |
|  INV-GUI-03: Package Manager & Distribution Provenance (App Store, Homebrew Cask, Preinstalled)  |
|  INV-GUI-04: Sandbox & Security Posture Introspection (App Sandbox status, Declared Entitlements) |
|  INV-GUI-05: Deterministic Tripartite Ownership Mapping (SYSTEM_MANAGED / VENDOR / USER_MANAGED)  |
|  INV-GUI-06: Strict Non-Surveillance & Privacy Perimeter (No Personal Content Inspection)        |
|  INV-GUI-07: Universal "Scan != Safe" Non-Negotiable Invariant (scan_proves_safe = False)         |
|  INV-GUI-08: Zero Ambient Shell Authority (shell=False, Parameterized SQLite Upsert)             |
+---------------------------------------------------------------------------------------------------+
```

### Invariant Details
- **`INV-GUI-01` (Read-Only Passive Bundle Discovery):** Scans standard application directories without creating files, modifying permissions, executing binaries, or invoking privileged shell processes.
- **`INV-GUI-02` (Structural Metadata Extraction):** Parses `.app/Contents/Info.plist` safely using `plistlib`, extracting `CFBundleIdentifier`, display names, version numbers, build strings, and relative executable binaries.
- **`INV-GUI-03` (Package Manager Provenance):** Detects installation origin deterministically:
  - `MAC_APP_STORE`: Presence of `Contents/_MASReceipt/receipt`.
  - `HOMEBREW_CASK`: Symlink target pointing into `/opt/homebrew/Caskroom` or `/usr/local/Caskroom`.
  - `SYSTEM_PREINSTALLED`: Presence inside `/System/Applications` or `/System/Library`.
  - `MANUAL_DMG_PKG`: Default for third-party bundles in `/Applications`.
- **`INV-GUI-04` (Sandbox & Security Posture Introspection):** Inspects whether application declares App Sandbox containment (`com.apple.security.app-sandbox`) or hardened runtime without modifying system attributes.
- **`INV-GUI-05` (Deterministic Ownership Mapping):**
  - Applications in `/System/` or Apple pre-installed bundles are assigned `SYSTEM_MANAGED`.
  - Commercial MDM or managed packages are assigned `VENDOR_MANAGED`.
  - User desktop applications in `/Applications` or `~/Applications` are assigned `USER_MANAGED` and flagged with `is_excluded_from_autonomous_updates = True`.
- **`INV-GUI-06` (Strict Non-Surveillance & Privacy Boundary):** Scanning is strictly confined to `.app` bundle directories. The collector NEVER scans user document folders (`Documents`, `Desktop`, `Downloads`, `~/.ssh`), never opens user files, and never collects keystrokes, browser histories, or screen contents.
- **`INV-GUI-07` (Universal "Scan != Safe" Invariant):** The presence of a valid bundle, Apple developer signature, or notarization ticket NEVER implies that an application is benign or safe to execute without policy enforcement (`scan_proves_safe = False`, reinforced by SQLite `CHECK (scan_proves_safe = 0)`).
- **`INV-GUI-08` (Zero Ambient Shell Authority):** All filesystem traversals, plist decodings, and database operations execute purely in Python memory and parameterized SQL with `shell=False`.

---

## 3. Data Contracts & Architecture

```
+---------------------------------------------------------------------------------------+
|                               GuiAppInventoryCollector                                |
+---------------------------------------------------------------------------------------+
| + scan(mock: bool = False, roots: List[Path] = None) -> GuiAppInventoryResult         |
| + scan_single_bundle(bundle_path: Path) -> Optional[ApplicationProfile]               |
| + detect_package_source(bundle_path: Path) -> PackageSource                           |
| + detect_architecture(executable_path: Path) -> str                                   |
| + compute_deltas(prev: List[ApplicationProfile], curr: List[AppProfile]) -> Delta   |
| + persist_to_database(engine: ApplicationProfileEngine, device_id: str, ...) -> int   |
+---------------------------------------------------------------------------------------+
                                          |
                                          v
+---------------------------------------------------------------------------------------+
|                                 GuiAppInventoryResult                                 |
+---------------------------------------------------------------------------------------+
| - collection_timestamp: str                                                           |
| - collection_method: str                                                              |
| - host_platform: str                                                                  |
| - profiles: List[ApplicationProfile]                                                  |
| - total_count: int                                                                    |
| - system_managed_count: int                                                           |
| - vendor_managed_count: int                                                           |
| - user_managed_count: int                                                             |
| - scan_proves_safe: bool = False                                                      |
+---------------------------------------------------------------------------------------+
```

---

## 4. Incremental Delta Tracking

When running periodic or triggered inventory scans, `compute_deltas` compares consecutive snapshots:
- **`added`**: Newly installed applications (bundle ID or path newly observed).
- **`updated`**: Applications where version, build number, or executable hash changed.
- **`removed`**: Previously observed applications no longer present on filesystem.
- **`unchanged_count`**: Number of static bundles.

This enables downstream digital-twin event emission (`APPLICATION_INSTALLED`, `APPLICATION_UPGRADED`, `APPLICATION_REMOVED`) without redundant full-table re-writes.

---

## 5. Verification & Test Plan

1. **Unit Tests:** Mock mode inventory generating realistic macOS GUI application profiles across Apple platform, vendor, and user tiers.
2. **Bundle Parsing Tests:** Synthetic `.app` bundle directory structures verifying `Info.plist` parsing, fallback bundle identifiers, version strings, and executable location.
3. **Package Source Attribution Tests:** Verification of Mac App Store (`_MASReceipt`), Homebrew Cask, System Preinstalled, and Manual DMG detection.
4. **Delta Calculation Tests:** Verification of added, updated, removed, and unchanged application transitions.
5. **Database Persistence Tests:** End-to-end upsert into SQLite migration `0025` table `application_profiles`, verifying index usage and `CHECK (scan_proves_safe = 0)`.
6. **Privacy & Non-Surveillance Boundary Tests:** Proving that personal document folders are omitted from default search roots and that personal document paths are rejected.
7. **Packaging & CLI Tests:** Verification of `GuiApplicationInventoryValidator.audit()` and `tools/detect_gui_applications.py` across all execution flags.
