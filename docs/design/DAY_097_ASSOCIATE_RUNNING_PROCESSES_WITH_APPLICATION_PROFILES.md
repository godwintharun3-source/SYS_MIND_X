# DAY 097 — Design Specification: Associate Running Processes with Known Application Profiles

## 1. Overview and Engineering Objective

Continuing **Milestone 6: Application profiling and runtime boundaries (Days 091–115)**, Day 097 establishes the runtime process-to-application association engine (`ProcessApplicationAssociator`), database migration `0028` (`process_profile_associations`), domain models (`ProcessAssociationRecord`, `ProcessAssociationRole`, `AssociationMatchStrategy`, `ApplicationProcessSummary`), packaging validator (`ProcessAssociationValidator`), developer CLI tool (`tools/detect_process_associations.py`), and test suite (`tests/test_process_application_association.py`).

Modern desktop operating systems execute complex, multi-process applications. A single user application such as a web browser, code editor, or communication suite often spawns dozens of processes:
1. **Multi-Process Architecture**: A single application (e.g. Google Chrome, Slack, Xcode) executes a primary GUI process alongside numerous helper processes, GPU renderers, network utilities, crash reporters, and sandboxed extensions. Without explicit association, system telemetry perceives an undifferentiated swarm of PID records.
2. **Component Ownership at Runtime (`SC-02`)**: Autonomous agents and maintenance services must not touch, pause, or terminate processes belonging to `USER_MANAGED` applications. Associating active processes with application profiles ensures that runtime execution inherits the application's component ownership tier (`USER_MANAGED`, `VENDOR_MANAGED`, `SYSTEM_MANAGED`).
3. **Surveillance & Ambient Shell Risks (`SC-01`, `SC-04`)**: Mapping must never scrape private user documents or cleartext credentials from process arguments, nor should it spawn ambient shell pipelines (`ps | grep`). It must operate through structured telemetry and sanitized metadata.

Day 097 solves this by providing deterministic matching heuristics (executable path identity, `.app` bundle containment, signing identifiers, canonical symlinks, and process tree ancestry), classifying process roles, calculating association confidence, enforcing ownership protections, and persisting mapping records into SQLite.

---

## 2. Invariants and Architectural Guarantees

| Invariant ID | Name | Architectural Guarantee |
|---|---|---|
| `INV-PROC-ASSOC-01` | Deterministic Matching Strategy | Every process-to-profile association explicitly records its matching strategy (`EXACT_EXECUTABLE_PATH`, `BUNDLE_CONTAINMENT`, `SIGNING_ID_MATCH`, `CANONICAL_SYMLINK_MATCH`, `ANCESTRY_HEURISTIC`, `UNASSOCIATED`) and confidence score ($0.0 \le C \le 1.0$). |
| `INV-PROC-ASSOC-02` | Bundle Containment & Helper Role Classification | Processes executing within an application's `.app` bundle hierarchy (`Contents/Frameworks/`, `Contents/PlugIns/`, `Contents/SharedSupport/`, `Contents/MacOS/`) are mapped to the enclosing application profile as `HELPER_PROCESS` with high confidence ($C \ge 0.95$). |
| `INV-PROC-ASSOC-03` | Component Ownership Protection | Processes associated with `USER_MANAGED` applications inherit `is_user_managed_protected = True`. Autonomous system agents are strictly prohibited from terminating, pausing, or modifying user-managed application processes without explicit human approval (`SC-02`). |
| `INV-PROC-ASSOC-04` | Universal 'Scan != Safe' Invariant | Enforced at SQLite schema level (`CHECK (scan_proves_safe = 0)`) and in Python dataclasses (`scan_proves_safe: bool = False`). Associating a process with an application profile or valid code signature models runtime attribution, never process benignity or freedom from memory injection (`SC-03`). |
| `INV-PROC-ASSOC-05` | Non-Surveillance & Sensitive Argument Scrubbing | Process command lines are sanitized to scrub authentication tokens, passwords, API keys, and personal document paths before recording. Keystrokes, screen contents, and document payloads are never collected (`SC-04`). |
| `INV-PROC-ASSOC-06` | Zero Ambient Shell Authority | Process association, path containment verification, and database persistence execute purely via Python standard library and parameterized SQLite without shell subprocesses (`shell=False`, no `ps | grep` shell pipelines) (`SC-01`). |
| `INV-PROC-ASSOC-07` | Relational Persistence & Cascade | Table `process_profile_associations` references `application_profiles(profile_urn)` with `ON DELETE SET NULL`, preserving historical process records even if an application profile is uninstalled. |
| `INV-PROC-ASSOC-08` | Aggregated Process Tree Summarization | Database view `v_application_active_processes` provides aggregated real-time counts, main PID, helper counts, and aggregate memory/CPU footprint per application profile. |

---

## 3. Data Contracts and Schema

### 3.1 Migration 0028: `process_profile_associations`

```sql
-- Migration: 0028_process_application_profile_associations
-- Description: Relational schema for associating active running processes with application profiles, classifying process roles, and enforcing component ownership isolation
-- Invariants: SC-02 (ownership protection), SC-03 (scan_proves_safe = 0), SC-04 (non-surveillance boundary)

-- UP
CREATE TABLE IF NOT EXISTS process_profile_associations (
    association_id TEXT PRIMARY KEY,
    device_id TEXT NOT NULL,
    pid INTEGER NOT NULL,
    ppid INTEGER NOT NULL,
    process_urn TEXT NOT NULL,
    process_name TEXT NOT NULL,
    executable_path TEXT NOT NULL,
    command_line_sanitized TEXT NOT NULL DEFAULT '',
    profile_urn TEXT,
    app_id TEXT,
    process_role TEXT NOT NULL CHECK (process_role IN (
        'MAIN_EXECUTABLE',
        'HELPER_PROCESS',
        'CHILD_WORKER',
        'BACKGROUND_DAEMON',
        'UNASSOCIATED'
    )),
    match_strategy TEXT NOT NULL CHECK (match_strategy IN (
        'EXACT_EXECUTABLE_PATH',
        'BUNDLE_CONTAINMENT',
        'SIGNING_ID_MATCH',
        'CANONICAL_SYMLINK_MATCH',
        'ANCESTRY_HEURISTIC',
        'UNASSOCIATED'
    )),
    confidence_score REAL NOT NULL CHECK (confidence_score >= 0.0 AND confidence_score <= 1.0),
    ownership TEXT NOT NULL CHECK (ownership IN ('SYSTEM_MANAGED', 'VENDOR_MANAGED', 'USER_MANAGED', 'UNKNOWN')),
    is_user_managed_protected INTEGER NOT NULL CHECK (is_user_managed_protected IN (0, 1)),
    is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    memory_rss_bytes INTEGER NOT NULL DEFAULT 0,
    cpu_percent REAL NOT NULL DEFAULT 0.0,
    associated_at TEXT NOT NULL,
    scan_proves_safe INTEGER NOT NULL DEFAULT 0 CHECK (scan_proves_safe = 0),
    FOREIGN KEY (profile_urn) REFERENCES application_profiles (profile_urn) ON DELETE SET NULL
);

CREATE INDEX IF NOT EXISTS idx_proc_assoc_profile
ON process_profile_associations (profile_urn, is_active);

CREATE INDEX IF NOT EXISTS idx_proc_assoc_app_id
ON process_profile_associations (app_id, is_active);

CREATE INDEX IF NOT EXISTS idx_proc_assoc_pid
ON process_profile_associations (device_id, pid, is_active);

CREATE INDEX IF NOT EXISTS idx_proc_assoc_role
ON process_profile_associations (process_role, ownership);

CREATE VIEW IF NOT EXISTS v_application_active_processes AS
SELECT
    profile_urn,
    app_id,
    ownership,
    is_user_managed_protected,
    COUNT(*) AS total_process_count,
    SUM(CASE WHEN process_role = 'MAIN_EXECUTABLE' THEN 1 ELSE 0 END) AS main_process_count,
    SUM(CASE WHEN process_role = 'HELPER_PROCESS' THEN 1 ELSE 0 END) AS helper_process_count,
    SUM(CASE WHEN process_role = 'CHILD_WORKER' THEN 1 ELSE 0 END) AS worker_process_count,
    SUM(memory_rss_bytes) AS total_memory_rss_bytes,
    SUM(cpu_percent) AS total_cpu_percent,
    MIN(CASE WHEN process_role = 'MAIN_EXECUTABLE' THEN pid ELSE NULL END) AS main_pid,
    MAX(associated_at) AS last_associated_at,
    0 AS scan_proves_safe
FROM process_profile_associations
WHERE is_active = 1 AND profile_urn IS NOT NULL
GROUP BY profile_urn, app_id, ownership, is_user_managed_protected;

-- DOWN
DROP VIEW IF EXISTS v_application_active_processes;
DROP INDEX IF EXISTS idx_proc_assoc_role;
DROP INDEX IF EXISTS idx_proc_assoc_pid;
DROP INDEX IF EXISTS idx_proc_assoc_app_id;
DROP INDEX IF EXISTS idx_proc_assoc_profile;
DROP TABLE IF EXISTS process_profile_associations;
```

---

## 4. Matching Strategies and Role Classification

Given a running process $P = (\text{pid}, \text{ppid}, \text{name}, \text{path}, \dots)$ and known profiles $\{ \text{Profile}_i \}$:

1. **`EXACT_EXECUTABLE_PATH`** ($C = 1.0$):
   - $P.\text{path} == \text{Profile}.\text{executable_path}$ or $P.\text{path} == \text{Profile}.\text{install_path}$.
   - Role = `MAIN_EXECUTABLE`.
2. **`BUNDLE_CONTAINMENT`** ($C = 0.95$):
   - $P.\text{path}$ starts with $\text{Profile}.\text{install_path} + "/Contents/"$.
   - Role = `HELPER_PROCESS` (if name or path contains "Helper", "Renderer", "Plugin", "Service") or `CHILD_WORKER`.
3. **`SIGNING_ID_MATCH`** ($C = 0.90$):
   - $P.\text{signing\_id} == \text{Profile}.\text{bundle\_id}$.
   - Role = `MAIN_EXECUTABLE` or `HELPER_PROCESS`.
4. **`CANONICAL_SYMLINK_MATCH`** ($C = 0.90$):
   - $\text{resolve}(P.\text{path}) == \text{resolve}(\text{Profile}.\text{executable\_path})$.
   - Role = `MAIN_EXECUTABLE`.
5. **`ANCESTRY_HEURISTIC`** ($C = 0.75$):
   - $P.\text{ppid}$ is already associated with $\text{Profile}$ and $P$ is a known child worker.
   - Role = `CHILD_WORKER`.
6. **`UNASSOCIATED`** ($C = 0.0$):
   - No rule matched.
   - Role = `UNASSOCIATED`, Ownership = `UNKNOWN`, `profile_urn = None`.
