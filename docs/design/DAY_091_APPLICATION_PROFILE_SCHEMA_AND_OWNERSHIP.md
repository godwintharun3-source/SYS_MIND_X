# DAY 091: Application Profile Schema, Ownership Taxonomy, and Non-Surveillance Boundary

## 1. Executive Summary & Architectural Purpose

As SYSTEM MIND X enters **Milestone 6: Application profiling and runtime boundaries (Days 091–115)**, the system transitions from temporal entity-graph tracking to high-fidelity application context intelligence. 

The primary objective of Day 091 is to define the authoritative **Application Profile Schema** and **Ownership Categories**. The system must understand installed software applications, their tripartite maintenance ownership, publisher identities, code signatures, dependencies, declared entitlements, and coarse runtime behaviour, **without invasive user surveillance**.

Operating systems on modern personal and enterprise devices are complex ecosystems containing software from disparate sources:
1. Read-only, cryptographic platform cores protected by SIP and AMFI (`SYSTEM_MANAGED`).
2. Enterprise-deployed, MDM-managed, or vendor-packaged software (`VENDOR_MANAGED`).
3. User-installed desktop GUI apps, developer runtimes, command-line tools, and project-local dependencies (`USER_MANAGED`).

Without an explicit, strongly typed schema, autonomous agents either over-reach (mutating user IDEs, browsers, and projects) or under-protect (treating unverified third-party binaries as safe system components). Furthermore, security tools frequently cross the boundary into user surveillance, scraping private documents, browser histories, and active keystrokes. SYSTEM MIND X strictly rejects this anti-pattern by enforcing a deterministic, structural non-surveillance boundary.

---

## 2. Core Architectural & Safety Invariants

```
+---------------------------------------------------------------------------------------------------+
|                                 APPLICATION PROFILE SCHEMA INVARIANTS                             |
+---------------------------------------------------------------------------------------------------+
|  INV-APP-01: Tripartite Ownership Isolation (SYSTEM_MANAGED / VENDOR_MANAGED / USER_MANAGED)      |
|  INV-APP-02: Granular Ownership Subcategorization (8 Distinct Architectural App Classes)          |
|  INV-APP-03: Comprehensive Structural Profile Contract (Identity, Signing, Provenance, Runtime)  |
|  INV-APP-04: Strict Non-Surveillance & Privacy Boundary (Zero Private Content Inspection)        |
|  INV-APP-05: Universal "Scan != Safe" Non-Negotiable Invariant (scan_proves_safe = False)         |
|  INV-APP-06: Autonomous Update Exclusion Invariant (is_excluded = True for USER_MANAGED)         |
|  INV-APP-07: Unprivileged Relational Persistence with Reversible Audit Ledger (Migration 0025)    |
|  INV-APP-08: Zero Ambient Shell Authority (shell=False, Parameterized SQL, Memory Isolation)      |
+---------------------------------------------------------------------------------------------------+
```

### Invariant Details
- **`INV-APP-01` (Tripartite Ownership Isolation):** Every application profile must be classified into exactly one root `ComponentOwnership` tier: `SYSTEM_MANAGED`, `VENDOR_MANAGED`, or `USER_MANAGED`.
- **`INV-APP-02` (Granular Ownership Subcategorization):** Within the tripartite model, applications are partitioned into 8 specific functional categories:
  - `SYSTEM_CORE`: Operating system core binaries located in protected system volumes (`/System`, `C:\Windows\System32`).
  - `SYSTEM_BUNDLED`: Default platform applications bundled by Apple (`/System/Applications/Safari.app`, `Calculator.app`).
  - `VENDOR_MANAGED`: Commercial vendor or MDM-managed software packages with enterprise signatures.
  - `USER_DESKTOP_GUI`: Interactive graphical applications installed in `/Applications` or `~/Applications`.
  - `USER_CLI_PACKAGE`: Command-line tools managed by user package managers (Homebrew, MacPorts, Nix, Pipx).
  - `DEVELOPER_RUNTIME`: Compilers, language runtimes, and SDKs (Xcode, Python, Rust, Node.js).
  - `PROJECT_WORKSPACE`: Project-isolated environments (`node_modules`, `.venv`, build targets).
  - `BACKGROUND_DAEMON_AGENT`: Persistent system agents and daemons (`LaunchDaemons`, `LaunchAgents`).
- **`INV-APP-03` (Comprehensive Structural Profile Contract):** Application profiles must capture:
  - Identity: `app_id` (canonical URN or reverse-DNS bundle identifier), `display_name`, `bundle_id`, `version`, `build_version`, `architecture`.
  - Location: `install_path`, `executable_path`, `install_scope`.
  - Publisher & Provenance: `publisher_name`, `team_id`, `signature_status`, `signing_authority`, `package_source`.
  - Security Attributes: `sandbox_status`, `declared_entitlements`, `framework_dependencies`, `dylib_dependencies`.
  - Coarse Runtime Context: `background_modes`, `network_capability`, `last_observed_active`, `quarantine_status`.
- **`INV-APP-04` (Strict Non-Surveillance & Privacy Boundary):** Application profiling is restricted strictly to executable bundle structure, metadata, signature certificates, and declared entitlements. Profiling MUST NEVER inspect user document contents, browser histories, chat messages, active window contents, keyboard inputs, or sensitive files in `/Users/<user>/Documents`, `Desktop`, `Downloads`, or `.ssh`. Any profile payload referencing private document paths or secrets is deterministically rejected.
- **`INV-APP-05` (Universal "Scan != Safe" Invariant):** The presence of an application profile, valid developer certificate, Apple notarization ticket, or clean scan NEVER certifies that an application is benign, defect-free, or safe to execute without policy mediation (`scan_proves_safe: bool = False`, enforced in SQLite via `CHECK (scan_proves_safe = 0)`).
- **`INV-APP-06` (Autonomous Update Exclusion):** `is_excluded_from_autonomous_updates` must default to `True` for all `USER_MANAGED` components to guarantee that autonomous agents never mutate developer or user applications without explicit user approval.
- **`INV-APP-07` (Relational Persistence & Audit Ledger):** Application profiles and classification transitions must be persistently recorded in SQLite migration `0025_application_profiles_and_ownership.sql` with audit timestamps and provenance sources.
- **`INV-APP-08` (Zero Ambient Shell Authority):** All profile creation, schema validation, and persistence operations must execute purely in Python memory and parameterized SQLite queries without invoking `subprocess` with `shell=True` or raw shell strings.

---

## 3. Application Profile Schema Data Contracts

```
+---------------------------------------------------------------------------------------+
|                                  ApplicationProfile                                   |
+---------------------------------------------------------------------------------------+
| - app_id: str                              (Canonical application URN or Bundle ID)   |
| - display_name: str                        (Human-readable application name)          |
| - bundle_id: Optional[str]                 (Reverse-DNS identifier, e.g. com.foo.bar) |
| - version: str                             (Semantic or marketing version string)     |
| - build_version: str                       (Internal build or bundle version)         |
| - architecture: str                        (arm64, x86_64, universal, any)            |
| - ownership: ComponentOwnership            (SYSTEM_MANAGED, VENDOR, USER_MANAGED)     |
| - category: AppProfileCategory             (8 granular functional categories)         |
| - install_scope: InstallScope              (SYSTEM_WIDE, USER_LOCAL, PROJECT_LOCAL)   |
| - install_path: str                        (Filesystem location of app bundle)        |
| - executable_path: str                     (Path to main executable binary)           |
| - publisher: PublisherIdentity             (Name, Team ID, Authority, Notarization)   |
| - package_source: PackageSource            (NATIVE, HOMEBREW, APP_STORE, etc.)        |
| - signature_status: SignatureStatus        (SIGNED_VALID, UNSIGNED, NOTARIZED, etc.)  |
| - sandbox_status: SandboxStatus            (SANDBOXED, NOT_SANDBOXED, etc.)          |
| - declared_entitlements: List[str]         (Camera, Microphone, Network-Server, etc.) |
| - framework_dependencies: List[str]        (Linked framework identifiers)             |
| - network_capability: NetworkCapability    (NONE, OUTBOUND_CLIENT, INBOUND_SERVER)    |
| - background_modes: List[str]              (LOGIN_ITEM, LAUNCH_AGENT, DAEMON, etc.)  |
| - is_excluded_from_autonomous_updates: bool(True for USER_MANAGED)                    |
| - privacy_risk_score: float                (Normalized risk based on entitlements)    |
| - scan_proves_safe: bool = False           (Charter non-negotiable invariant)         |
| - observed_at: str                         (ISO-8601 UTC observation timestamp)       |
| - provenance_source: str                   (Sensor or collector provenance tag)       |
+---------------------------------------------------------------------------------------+
```

---

## 4. Privacy & Non-Surveillance Guardrails

The `ApplicationProfileValidator` enforces the non-surveillance boundary by scanning profile metadata against forbidden telemetry patterns:
1. **Forbidden Path Patterns:** No paths referencing user personal directories (`/Users/*/Documents/*`, `/Users/*/Desktop/*`, `/Users/*/Downloads/*`, `~/.ssh/*`, `~/.aws/*`, `~/.gnupg/*`).
2. **Forbidden Data Fields:** Rejection of keystroke capture flags, audio capture streams, screen frame buffers, or clipboard content.
3. **Redaction of Sensitive Configuration:** Arguments or configuration dictionaries containing tokens, passwords, API keys, or private URLs are sanitized.

---

## 5. Database Schema: Migration 0025

The schema establishes:
1. `application_profiles`: Relational entity table storing complete application profiles with typed columns for fast index lookup and structured JSON for complex security descriptors.
2. `application_ownership_history`: Audit trail tracking re-classifications or manual user overrides with timestamps and justification.
3. Performance indexes on `device_id`, `bundle_id`, `ownership`, `category`, and `signature_status`.
4. Enforced invariant: `CHECK (scan_proves_safe = 0)`.

---

## 6. Verification and Test Strategy

The Day 091 implementation is validated by:
1. **Contract Tests:** Verifying enum cardinality, schema validation rules, dataclass immutability, and JSON roundtrip serialization.
2. **Ownership Classification Tests:** Validating that all 8 granular categories correctly map to tripartite root ownership tiers and that `USER_MANAGED` defaults to `is_excluded_from_autonomous_updates = True`.
3. **Non-Surveillance Enforcement Tests:** Verifying that attempts to construct profiles containing personal document paths or surveillance telemetry are deterministically rejected.
4. **Migration 0025 UP/DOWN Tests:** Verifying table creation, column constraints, composite indexes, `CHECK (scan_proves_safe = 0)` constraint violation rejection, and clean rollback.
5. **AST Safety & Secret Scans:** Ensuring zero `shell=True`, zero `os.system`, and zero credential leaks.
6. **Full Polyglot CI Pipeline:** Preserving 1,000+ passed tests across Python, Rust, and TypeScript.
