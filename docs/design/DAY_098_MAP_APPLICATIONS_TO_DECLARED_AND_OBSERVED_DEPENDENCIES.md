# DAY 098 — Map Applications to Declared and Observed Dependencies

## 1. Architectural Purpose & Context
In macOS systems, software applications rarely execute as isolated monolithic binaries. They rely upon an intricate web of shared system libraries (`/System/Library/Frameworks`, `/usr/lib/libSystem.B.dylib`), bundled third-party frameworks (`.app/Contents/Frameworks`), dynamically loaded modules (`dlopen`), package-manager runtimes (Homebrew formulas, pipx virtualenvs, Cargo toolchains), and auxiliary helper services.

Understanding an application's operational boundaries, vulnerability surface, and stability risks requires mapping both:
1. **Declared Dependencies**: Statically linked libraries, dynamic frameworks, and runpaths recorded in the binary's Mach-O load commands (`LC_LOAD_DYLIB`, `LC_LOAD_WEAK_DYLIB`, `LC_REEXPORT_DYLIB`, `LC_RPATH`) or application bundle descriptors.
2. **Observed Dependencies**: Dynamically loaded modules, shared caches, and runtime frameworks detected in active process address space during execution.

### Architectural Challenges
- **The ABI Fragility & Update Trap (`SC-02`)**: Autonomous package managers or OS maintenance agents often update shared libraries (e.g., OpenSSL, SQLite, Python) without realizing that a user-managed application depends on a specific major ABI version. Mutating a shared library can silently break user desktop software.
- **The "Scan != Safe" Fallacy (`SC-03`)**: Resolving an application's dependencies and verifying that all linked frameworks exist does **not** prove the application is safe, benign, or immune to exploitation (e.g., dynamic library hijacking, DYLD injection).
- **The Surveillance Threat (`SC-04`)**: Dependency inspection must never be used as a pretext to scan user personal documents (`~/Documents`, `~/Desktop`) or inspect process memory payloads.
- **Ambient Shell Vulnerabilities (`SC-01`)**: Introspecting binary linkage must avoid ambient shell pipelines (`otool -L ... | grep ...`). It must execute via pure Python binary parsing and safe, bounded `subprocess.run` with `shell=False`.

---

## 2. Core Architectural Invariants

| Invariant ID | Rule Name | Description |
|---|---|---|
| **INV-DEP-01** | Dual-Mode Dependency Introspection | Captures both statically declared Mach-O load command dependencies and runtime-observed active dynamic libraries. |
| **INV-DEP-02** | Strongly Typed Dependency Taxonomy | Classifies dependencies into explicit categories (`SYSTEM_FRAMEWORK`, `BUNDLED_FRAMEWORK`, `USER_SHARED_LIBRARY`, `PACKAGE_DEPENDENCY`, `DYNAMIC_PLUGIN`, `UNKNOWN`) and linkage types (`DYNAMIC_LINK`, `WEAK_LINK`, `REEXPORT`, `RUNTIME_LOAD`). |
| **INV-DEP-03** | Component Ownership & ABI Protection (`SC-02`) | Dependencies of `USER_MANAGED` applications inherit `is_user_managed_protected = True`. Autonomous agents are barred from updating, replacing, or deleting shared libraries relied upon by user applications without explicit human approval. |
| **INV-DEP-04** | Universal "Scan != Safe" Invariant (`SC-03`) | Enforced at SQLite schema level (`CHECK (scan_proves_safe = 0)` on `application_dependency_mappings`) and Python dataclasses (`scan_proves_safe: bool = False`). |
| **INV-DEP-05** | Non-Surveillance Privacy Boundary (`SC-04`) | Prohibits searching inside personal user directories (`~/Documents`, `~/Desktop`, `~/Downloads`, `~/.ssh`). Only standard system, application bundle, and package-manager paths are inspected. Library memory contents are never exfiltrated. |
| **INV-DEP-06** | Zero Ambient Shell Authority (`SC-01`) | Mach-O binary parsing executes using pure Python standard library byte-level header inspection, with safe bounded native tool execution (`/usr/bin/otool -L`, `shell=False`, timeout 5s) on Darwin, and deterministic mock fallbacks. |
| **INV-DEP-07** | RPATH & Bundle Resolution | Resolves dynamic linker runpaths (`@rpath`, `@executable_path`, `@loader_path`) relative to application bundle structures and verifies filesystem existence (`path_exists`). |
| **INV-DEP-08** | Relational Persistence & Aggregation | Database migration 0029 establishes `application_dependency_mappings` with foreign key cascade to `application_profiles(profile_urn)` and aggregated view `v_application_dependency_summary`. |

---

## 3. Data Contracts & Enums

### 3.1 `DependencyCategory`
```python
class DependencyCategory(str, Enum):
    """Categorization of an application dependency."""
    SYSTEM_FRAMEWORK = "SYSTEM_FRAMEWORK"       # macOS system frameworks (/System/Library/Frameworks, /usr/lib)
    BUNDLED_FRAMEWORK = "BUNDLED_FRAMEWORK"     # Embedded in .app/Contents/Frameworks
    USER_SHARED_LIBRARY = "USER_SHARED_LIBRARY" # User-installed shared libs (/usr/local/lib, /opt/homebrew)
    PACKAGE_DEPENDENCY = "PACKAGE_DEPENDENCY"   # Explicit package manager dependency
    DYNAMIC_PLUGIN = "DYNAMIC_PLUGIN"           # Dynamically loaded plugin/bundle
    UNKNOWN = "UNKNOWN"
```

### 3.2 `DetectionNature`
```python
class DetectionNature(str, Enum):
    """How the dependency relationship was identified."""
    DECLARED = "DECLARED"   # Statically declared in Mach-O headers or metadata
    OBSERVED = "OBSERVED"   # Observed loaded at runtime in active process
    BOTH = "BOTH"           # Statically declared and verified active at runtime
```

### 3.3 `LinkageType`
```python
class LinkageType(str, Enum):
    """Linkage mechanism between application and dependency."""
    DYNAMIC_LINK = "DYNAMIC_LINK"   # LC_LOAD_DYLIB standard dynamic link
    WEAK_LINK = "WEAK_LINK"         # LC_LOAD_WEAK_DYLIB weak/optional link
    REEXPORT = "REEXPORT"           # LC_REEXPORT_DYLIB re-exported library
    RUNTIME_LOAD = "RUNTIME_LOAD"   # dlopen / runtime loaded dynamic module
```

### 3.4 `ApplicationDependencyEntry`
```python
@dataclass(frozen=True)
class ApplicationDependencyEntry:
    """Strongly typed entry modeling a declared or observed application dependency."""
    mapping_id: str
    device_id: str
    profile_urn: str
    app_id: str
    dependency_name: str
    dependency_path: str
    resolved_path: Optional[str]
    dependency_category: DependencyCategory
    detection_nature: DetectionNature
    linkage_type: LinkageType
    is_system_provided: bool
    is_user_managed_protected: bool
    path_exists: bool
    version_compatibility: str = ""
    mapped_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    scan_proves_safe: bool = False
```

### 3.5 `ApplicationDependencySummary`
```python
@dataclass(frozen=True)
class ApplicationDependencySummary:
    """Aggregated dependency footprint summary for an application profile."""
    profile_urn: str
    app_id: str
    total_dependency_count: int
    system_framework_count: int
    bundled_framework_count: int
    user_shared_library_count: int
    package_dependency_count: int
    declared_count: int
    observed_count: int
    missing_dependency_count: int
    is_user_managed_protected: bool
    last_mapped_at: str
    scan_proves_safe: bool = False
```

---

## 4. Relational Storage Specification (Migration 0029)

### 4.1 Table `application_dependency_mappings`
```sql
CREATE TABLE IF NOT EXISTS application_dependency_mappings (
    mapping_id TEXT PRIMARY KEY,
    device_id TEXT NOT NULL,
    profile_urn TEXT NOT NULL REFERENCES application_profiles(profile_urn) ON DELETE CASCADE,
    app_id TEXT NOT NULL,
    dependency_name TEXT NOT NULL,
    dependency_path TEXT NOT NULL,
    resolved_path TEXT,
    dependency_category TEXT NOT NULL,
    detection_nature TEXT NOT NULL,
    linkage_type TEXT NOT NULL,
    is_system_provided INTEGER NOT NULL CHECK (is_system_provided IN (0, 1)),
    is_user_managed_protected INTEGER NOT NULL CHECK (is_user_managed_protected IN (0, 1)),
    path_exists INTEGER NOT NULL CHECK (path_exists IN (0, 1)),
    version_compatibility TEXT,
    mapped_at TEXT NOT NULL,
    scan_proves_safe INTEGER NOT NULL CHECK (scan_proves_safe = 0)
);

CREATE INDEX IF NOT EXISTS idx_app_deps_profile ON application_dependency_mappings(profile_urn);
CREATE INDEX IF NOT EXISTS idx_app_deps_app_id ON application_dependency_mappings(app_id);
CREATE INDEX IF NOT EXISTS idx_app_deps_category ON application_dependency_mappings(dependency_category);
CREATE INDEX IF NOT EXISTS idx_app_deps_path ON application_dependency_mappings(dependency_path);
```

### 4.2 Aggregated View `v_application_dependency_summary`
```sql
CREATE VIEW IF NOT EXISTS v_application_dependency_summary AS
SELECT
    profile_urn,
    app_id,
    COUNT(*) AS total_dependency_count,
    SUM(CASE WHEN dependency_category = 'SYSTEM_FRAMEWORK' THEN 1 ELSE 0 END) AS system_framework_count,
    SUM(CASE WHEN dependency_category = 'BUNDLED_FRAMEWORK' THEN 1 ELSE 0 END) AS bundled_framework_count,
    SUM(CASE WHEN dependency_category = 'USER_SHARED_LIBRARY' THEN 1 ELSE 0 END) AS user_shared_library_count,
    SUM(CASE WHEN dependency_category = 'PACKAGE_DEPENDENCY' THEN 1 ELSE 0 END) AS package_dependency_count,
    SUM(CASE WHEN detection_nature IN ('DECLARED', 'BOTH') THEN 1 ELSE 0 END) AS declared_count,
    SUM(CASE WHEN detection_nature IN ('OBSERVED', 'BOTH') THEN 1 ELSE 0 END) AS observed_count,
    SUM(CASE WHEN path_exists = 0 THEN 1 ELSE 0 END) AS missing_dependency_count,
    MAX(is_user_managed_protected) AS is_user_managed_protected,
    MAX(mapped_at) AS last_mapped_at,
    0 AS scan_proves_safe
FROM application_dependency_mappings
GROUP BY profile_urn, app_id;
```

---

## 5. Mach-O Load Command Resolution Engine

### 5.1 Pure Python Mach-O Parser
Mach-O binaries (32-bit, 64-bit, and Fat/Universal architectures) declare dynamic library dependencies in load commands:
- `LC_LOAD_DYLIB` (`0x0c`): Standard dynamic library link.
- `LC_LOAD_WEAK_DYLIB` (`0x18 | 0x80000000` = `0x80000018`): Weakly linked library.
- `LC_REEXPORT_DYLIB` (`0x1f | 0x80000000` = `0x8000001f`): Re-exported library.
- `LC_RPATH` (`0x1c | 0x80000000` = `0x8000001c`): Runpath search path.

A pure Python byte parser traverses Mach-O headers and extracts dependency strings directly from binary offsets, ensuring 100% operation across platforms without spawning subprocesses or requiring native Darwin tooling.

### 5.2 RPATH & Variable Expansion
Dynamic library paths frequently contain variable tokens:
- `@executable_path`: Expands to the directory containing the primary binary.
- `@loader_path`: Expands to the directory containing the loading binary/framework.
- `@rpath`: Expands against registered `LC_RPATH` entries or default framework directories (`/Applications/Foo.app/Contents/Frameworks`).

`ApplicationDependencyMapper.resolve_dependency_path` resolves these variables to absolute canonical filesystem paths and validates existence.

---

## 6. Runtime Component Ownership Protection (`SC-02`)

When evaluating an operation targeting a shared library:
1. `ApplicationDependencyMapper.evaluate_dependency_protection(dependency_path)` queries all applications depending on `dependency_path`.
2. If **any** dependent application is `USER_MANAGED` or `VENDOR_MANAGED`, `is_user_managed_protected` is marked `True`.
3. The evaluation returns:
   - `is_autonomous_update_allowed = False`
   - `is_autonomous_deletion_allowed = False`
   - `rationale`: Explicit reference to `SC-02` and dependent user applications.
