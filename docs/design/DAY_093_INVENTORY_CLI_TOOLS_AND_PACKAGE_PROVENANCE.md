# Day 093 Design Specification: Inventory Command-Line Tools and Package-Manager Provenance

**Document ID:** `DAY-093-DESIGN`  
**Milestone:** Milestone 6: Application profiling and runtime boundaries (Days 091–115)  
**Status:** Approved for Implementation  
**Author:** SYSTEM MIND Engineering Agent  
**Date:** 2026-11-24  

---

## 1. Context and Problem Statement

Following the establishment of the unified application profile schema (Day 091, ADR-102) and installed GUI application inventory (Day 092, ADR-103), Day 093 addresses the second foundational application domain: **command-line tools (`USER_CLI_PACKAGE`, `DEVELOPER_RUNTIME`, and `SYSTEM_CORE`) and their package-manager provenance**.

In modern macOS and Unix developer environments, command-line tools constitute the critical operational fabric used by both users and system processes. Unlike macOS GUI applications—which are structured within self-contained `.app` bundles with declarative `Contents/Info.plist` manifests—CLI tools reside as standalone executables, symlinks, or scripts scattered across various binary search paths (`/usr/bin`, `/bin`, `/usr/sbin`, `/sbin`, `/opt/homebrew/bin`, `/usr/local/bin`, `~/.cargo/bin`, `~/.local/bin`, etc.).

Understanding these tools, their package-manager origins (e.g. Homebrew formulae, Cargo crates, pipx virtualenvs, system-preinstalled binaries), their executable formats, and their ownership boundaries is essential for the SYSTEM MIND X digital twin and governance engine. Crucially, this must be accomplished **without invasive user surveillance, without running untrusted binaries with arbitrary execution privileges, without spawning ambient shell processes, and without violating autonomous update exclusion boundaries (`SC-02`)**.

---

## 2. Inviolable Architectural Invariants

| Invariant ID | Rule Title | Architectural Requirement | Safety Constraint |
| :--- | :--- | :--- | :--- |
| **`INV-CLI-01`** | **Standard Binary Search Path Traversal** | The collector discovers CLI tools exclusively across designated, well-known binary directories (`/usr/bin`, `/bin`, `/usr/sbin`, `/sbin`, `/opt/homebrew/bin`, `/opt/homebrew/sbin`, `/usr/local/bin`, `/usr/local/sbin`, `~/.cargo/bin`, `~/.local/bin`). Arbitrary directory traversal or search across personal folders is strictly prohibited. | `SC-04` (Privacy Boundary) |
| **`INV-CLI-02`** | **Package-Manager Provenance Resolution** | The collector deterministically attributes each discovered CLI binary to its package manager (`SYSTEM_PREINSTALLED`, `HOMEBREW_FORMULA`, `CARGO`, `PIPX`, `NPM_GLOBAL`, `STANDALONE_BINARY`) by introspecting filesystem location, symlink targets (e.g. `Cellar` paths), and known package metadata roots without invoking package manager CLI commands (`brew`, `cargo`, `npm`). | `SC-01` (Zero Ambient Shell) |
| **`INV-CLI-03`** | **Safe Mach-O and Script Introspection** | Binary architectures (`arm64`, `x86_64`, `universal`) and script interpreters (shebang `#!`) are inspected strictly through direct byte-level header reads. Executing the binary (e.g. `rg --version`) or invoking shell utilities (`file`, `lipo`) is strictly prohibited. | `SC-01`, `SC-03` |
| **`INV-CLI-04`** | **Symlink Resolution & Canonical Footprint** | For symlinks in standard PATH locations (e.g. `/opt/homebrew/bin/rg` -> `../Cellar/ripgrep/14.1.0/bin/rg`), both the exposed link path and the canonical target are recorded. Formula name and version are parsed from canonical path hierarchies when available. | `INV-APP-03` |
| **`INV-CLI-05`** | **Ownership Mapping & Autonomous Update Exclusion** | All user-installed tools (`HOMEBREW_FORMULA`, `CARGO`, `PIPX`, `NPM_GLOBAL`, `STANDALONE_BINARY`) map to `USER_MANAGED` and default to `is_excluded_from_autonomous_updates = True`. System binaries map to `SYSTEM_MANAGED`. SYSTEM MIND X will never autonomously update or alter user toolchains. | `SC-02` (User App Protection) |
| **`INV-CLI-06`** | **Strict Non-Surveillance Privacy Boundary** | The collector deterministically rejects inspecting personal user directories (`Documents`, `Desktop`, `Downloads`, `Pictures`, `Music`, `Movies`), private credentials (`~/.ssh`, `~/.aws`, `~/.gnupg`), shell histories (`.zsh_history`, `.bash_history`), or environment secrets (`.env`). | `SC-04` (Non-Surveillance) |
| **`INV-CLI-07`** | **Universal 'Scan != Safe' Invariant** | Every data contract, dataclass, audit record, and database row records `scan_proves_safe = False`. Discovering or profiling an installed CLI tool records presence and configuration, never software trustworthiness or benign execution intent. | `SC-03` (Scan != Safe) |
| **`INV-CLI-08`** | **Incremental Inventory Delta Tracking** | Sequential collector sweeps compute state transitions (`added`, `updated`, `removed`, `unchanged_count`) based on canonical paths, file sizes, modification timestamps, and target resolutions. | `INV-DT-05` |
| **`INV-CLI-09`** | **Relational Schema Persistence** | CLI tool profiles map cleanly into the Day 091 `ApplicationProfile` schema and persist to local SQLite (`application_profiles` table, migration `0025`) using parameterized queries without shell subprocesses. | `SC-01`, `INV-APP-07` |

---

## 3. Data Contracts and Schemas

### 3.1 CliBinaryType Enum

```python
class CliBinaryType(str, Enum):
    """Classification of CLI executable binary formats."""
    MACHO_ARM64 = "MACHO_ARM64"
    MACHO_X86_64 = "MACHO_X86_64"
    MACHO_UNIVERSAL = "MACHO_UNIVERSAL"
    SHELL_SCRIPT = "SHELL_SCRIPT"
    PYTHON_SCRIPT = "PYTHON_SCRIPT"
    NODE_SCRIPT = "NODE_SCRIPT"
    RUBY_SCRIPT = "RUBY_SCRIPT"
    PERL_SCRIPT = "PERL_SCRIPT"
    GENERIC_SCRIPT = "GENERIC_SCRIPT"
    ELF_BINARY = "ELF_BINARY"
    PE_BINARY = "PE_BINARY"
    UNKNOWN = "UNKNOWN"
```

### 3.2 CliToolProfile Contract

```python
@dataclass(frozen=True)
class CliToolProfile:
    """Strongly typed profile for an installed command-line tool executable."""
    tool_name: str
    symlink_path: str
    canonical_path: str
    is_symlink: bool
    symlink_target: str
    package_source: PackageSource
    package_name: str
    package_version: str
    binary_type: CliBinaryType
    architecture: str  # "arm64", "x86_64", "universal", "script", "unknown"
    ownership: ComponentOwnership
    category: AppProfileCategory
    install_scope: InstallScope
    file_size_bytes: int
    modified_epoch_ms: int
    is_excluded_from_autonomous_updates: bool = True
    metadata: Dict[str, Any] = field(default_factory=dict)
    observed_at: str = ""
    provenance_source: str = "cli_inventory_collector"
    scan_proves_safe: bool = False  # Inviolable SC-03
```

### 3.3 CliToolInventoryResult Contract

```python
@dataclass(frozen=True)
class CliToolInventoryResult:
    """Snapshot report of discovered command-line tools across scanned roots."""
    tools: List[CliToolProfile] = field(default_factory=list)
    total_tools: int = 0
    system_managed_count: int = 0
    user_managed_count: int = 0
    by_package_source: Dict[str, int] = field(default_factory=dict)
    by_binary_type: Dict[str, int] = field(default_factory=dict)
    scanned_roots: List[str] = field(default_factory=list)
    observed_at: str = ""
    provenance_source: str = "cli_inventory_collector"
    scan_proves_safe: bool = False  # Inviolable SC-03
```

### 3.4 CliToolInventoryDelta Contract

```python
@dataclass(frozen=True)
class CliToolInventoryDelta:
    """State transitions between consecutive CLI tool inventory snapshots."""
    added: List[CliToolProfile] = field(default_factory=list)
    updated: List[CliToolProfile] = field(default_factory=list)
    removed: List[str] = field(default_factory=list)
    unchanged_count: int = 0
    previous_scan_timestamp: str = ""
    current_scan_timestamp: str = ""
    scan_proves_safe: bool = False  # Inviolable SC-03
```

---

## 4. Package Manager Provenance Detection Algorithm

The collector determines provenance through filesystem spatial hierarchy and symlink target analysis:

1. **System Preinstalled (`SYSTEM_PREINSTALLED`):**
   - File path starts with `/usr/bin`, `/bin`, `/usr/sbin`, `/sbin`, or `/System/`.
   - Owned by `SYSTEM_MANAGED`, categorized as `AppProfileCategory.SYSTEM_CORE` or `SYSTEM_BUNDLED`.

2. **Homebrew Formula (`HOMEBREW_FORMULA`):**
   - File resides in `/opt/homebrew/bin`, `/opt/homebrew/sbin`, `/usr/local/bin`, or `/usr/local/sbin`.
   - If symlink: destination points to `../Cellar/<formula>/<version>/...` or `/opt/homebrew/Cellar/<formula>/<version>/...`.
   - Formula name and version are extracted directly from the path segments:
     `Cellar/<formula_name>/<version_string>/bin/<binary_name>`
   - Categorized as `AppProfileCategory.USER_CLI_PACKAGE` and `ComponentOwnership.USER_MANAGED`.

3. **Cargo Crate (`CARGO`):**
   - File resides in `~/.cargo/bin` or path contains `/.cargo/bin/`.
   - Attributed to Rust Cargo package manager.
   - Categorized as `AppProfileCategory.DEVELOPER_RUNTIME` and `ComponentOwnership.USER_MANAGED`.

4. **Pipx Environment (`PIPX`):**
   - Symlink destination points to `~/.local/pipx/venvs/<package>/bin/...` or path matches Pipx layout.
   - Categorized as `AppProfileCategory.USER_CLI_PACKAGE` and `ComponentOwnership.USER_MANAGED`.

5. **Global Node Modules (`NPM_GLOBAL`):**
   - Symlink destination points to `lib/node_modules/<package>/...`.
   - Categorized as `AppProfileCategory.USER_CLI_PACKAGE` and `ComponentOwnership.USER_MANAGED`.

6. **Standalone User Binary (`STANDALONE_BINARY`):**
   - Binary resides in `~/.local/bin` or user PATH without identified package manager metadata.
   - Categorized as `AppProfileCategory.USER_CLI_PACKAGE` and `ComponentOwnership.USER_MANAGED`.

---

## 5. Binary Introspection & Format Detection

Binary format introspection reads only the initial header bytes without execution:

1. **Mach-O Universal / Fat Binary:**
   - Magic bytes `0xcafebabe` or `0xbebafeca`.
   - Architecture: `universal`. Binary type: `CliBinaryType.MACHO_UNIVERSAL`.
2. **Mach-O 64-bit Little-Endian:**
   - Magic bytes `0xcffaedfe`. Offset 4 CPU type read:
     - `0x0100000c`: `arm64` -> `CliBinaryType.MACHO_ARM64`.
     - `0x01000007`: `x86_64` -> `CliBinaryType.MACHO_X86_64`.
3. **Executable Script (Shebang):**
   - Starts with `#!` (`0x2321`):
     - `python` in line -> `CliBinaryType.PYTHON_SCRIPT`, architecture: `script`.
     - `bash`, `sh`, `zsh` in line -> `CliBinaryType.SHELL_SCRIPT`, architecture: `script`.
     - `node` in line -> `CliBinaryType.NODE_SCRIPT`, architecture: `script`.
     - `ruby` in line -> `CliBinaryType.RUBY_SCRIPT`, architecture: `script`.
     - `perl` in line -> `CliBinaryType.PERL_SCRIPT`, architecture: `script`.
     - other -> `CliBinaryType.GENERIC_SCRIPT`, architecture: `script`.
4. **ELF Binary:**
   - Magic bytes `\x7fELF` (`0x7f454c46`) -> `CliBinaryType.ELF_BINARY`.

---

## 6. Verification and Test Strategy

The Day 093 implementation will be verified via:
1. **Mock and Live Scan Verification:** Testing synthetic and live CLI directories with various formats.
2. **Header Introspection Unit Tests:** Testing Mach-O arm64, x86_64, universal, and script headers.
3. **Package Manager Resolution Unit Tests:** Validating Homebrew Cellar, Cargo, Pipx, and System paths.
4. **Non-Surveillance Boundary Tests:** Proving rejection of `~/Documents`, `~/Desktop`, `~/.ssh`.
5. **Delta Computation Tests:** Verifying added, updated, removed, and unchanged tracking.
6. **Database Persistence Integration Tests:** Persisting CLI tool profiles to migration 0025 `application_profiles`.
7. **Packaging & Safety Audit Tests:** Validating zero ambient shell invocations and `scan_proves_safe = False`.
8. **Polyglot CI Pipeline:** Running all 5 CI pipeline stages to ensure zero regressions across Python, Rust, and TypeScript.
