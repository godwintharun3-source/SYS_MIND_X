# DAY 096 — Design Specification: Map Application Bundles to Installed Files and Support Directories

## 1. Overview and Engineering Objective

Continuing **Milestone 6: Application profiling and runtime boundaries (Days 091–115)**, Day 096 establishes the comprehensive application bundle and support directory mapping engine (`ApplicationDirectoryMapper`), domain models (`ApplicationDirectoryEntry`, `ApplicationFootprintSummary`, `DirectoryCategory`), database migration `0027` (`application_directory_mappings`), packaging validator (`DirectoryMappingValidator`), developer CLI tool (`tools/detect_application_directories.py`), and test suite (`tests/test_application_directory_mapping.py`).

Modern desktop operating systems distribute software across complex directory hierarchies. On macOS, a single user application is rarely self-contained within `/Applications/Example.app`:
1. **Scattered Support Files**: In addition to the main `.app` bundle, applications create persistent files in `/Library/Application Support`, `~/Library/Application Support`, `~/Library/Containers` (for sandboxed apps), `~/Library/Preferences`, `~/Library/Caches`, `~/Library/Logs`, `~/Library/Saved Application State`, `~/Library/WebKit`, and LaunchAgents/LaunchDaemons.
2. **Maintenance & Isolation Boundaries**: Without complete visibility into all directories owned by an application, cleanup or uninstall operations risk leaving orphaned daemons or caches, or worse, autonomous system maintenance tasks risk touching or modifying files owned by `USER_MANAGED` applications, violating component ownership boundaries (`SC-02`).
3. **Surveillance Risks**: Naive directory search or indexing risks crawling personal user files (e.g. `~/Documents`, `~/Desktop`, `~/Downloads`), inspecting private encryption keys, or reading file contents. The system mind architecture strictly requires a non-surveillance boundary (`SC-04`): inspecting metadata (paths, sizes, file counts, existence) without opening, inspecting, or exfiltrating user file contents.

Day 096 solves this by providing a deterministic, non-surveillance directory mapping engine that resolves both GUI `.app` bundles and CLI tools to their standard installed files and support directories, calculates footprint metrics, enforces ownership protection, and persists mapping facts into SQLite.

---

## 2. Invariants and Architectural Guarantees

| Invariant ID | Name | Architectural Guarantee |
|---|---|---|
| `INV-DIR-01` | Deterministic Directory Categorization | Every discovered path is classified into a strictly typed `DirectoryCategory` (`BUNDLE_ROOT`, `APPLICATION_SUPPORT`, `PREFERENCES`, `CACHES`, `LOGS`, `CONTAINER`, `GROUP_CONTAINER`, `LAUNCH_AGENT`, `SAVED_STATE`, `WEBKIT_STORAGE`, `CLI_BINARY`, `CLI_CONFIG`, `CLI_DATA`, `OTHER`). |
| `INV-DIR-02` | Non-Surveillance Privacy Boundary | Mapping strictly rejects any path inside personal user directories (`~/Documents`, `~/Desktop`, `~/Downloads`, `~/Pictures`, `~/Music`, `~/Movies`, `~/.ssh`, `~/.aws`, `~/.gnupg`) and document file extensions. Only structural metadata (existence, size, file count) is collected; private document contents are never opened or scraped (`SC-04`). |
| `INV-DIR-03` | Universal 'Scan != Safe' Invariant | Enforced at SQLite schema level (`CHECK (scan_proves_safe = 0)`) and in Python dataclasses (`scan_proves_safe: bool = False`). Discovering support directories or calculating disk footprints models file system state, never application safety or benign intent (`SC-03`). |
| `INV-DIR-04` | Component Ownership Protection | Support directories and configuration files belonging to `USER_MANAGED` applications remain strictly protected under user sovereignty; automated system maintenance must never mutate or purge user-managed application data without explicit human approval (`SC-02`). |
| `INV-DIR-05` | Zero Ambient Shell Authority | Directory discovery, path resolution, and disk footprint estimation are performed using pure Python standard library APIs (`pathlib.Path`, `os.scandir`) without executing shell utilities (`du`, `find`, `ls`, `rm`) (`SC-01`). |
| `INV-DIR-06` | Traversal & Symlink Safety | Directory traversal enforces recursion depth limits (default `max_depth = 5`) and maximum file iteration limits (default `max_files = 10,000`), skips symlink loops, and catches `PermissionError` and `FileNotFoundError` without crashing. |
| `INV-DIR-07` | Dual-Scope Topology Resolution | Mapping discovers and segregates system-wide locations (`/Library/...`, `/Applications/...`) from per-user locations (`~/Library/...`, `~/Applications/...`, `~/Library/Containers/...`), accurately marking `is_user_level`. |
| `INV-DIR-08` | Relational Referential Integrity | Table `application_directory_mappings` references `application_profiles(profile_urn)` with `ON DELETE CASCADE` and composite indexes for fast lookups by profile, app ID, and path. |

---

## 3. Data Contracts and Schema

### 3.1 Migration 0027: `application_directory_mappings`

```sql
-- Migration: 0027_application_directory_mappings
-- Description: Relational schema for mapping application bundles to installed files, support directories, containers, preferences, and caches
-- Invariants: SC-03 (scan_proves_safe = 0), SC-04 (non-surveillance boundary)

-- UP
CREATE TABLE IF NOT EXISTS application_directory_mappings (
    mapping_id TEXT PRIMARY KEY,
    profile_urn TEXT NOT NULL,
    app_id TEXT NOT NULL,
    directory_type TEXT NOT NULL CHECK (directory_type IN (
        'BUNDLE_ROOT',
        'APPLICATION_SUPPORT',
        'PREFERENCES',
        'CACHES',
        'LOGS',
        'CONTAINER',
        'GROUP_CONTAINER',
        'LAUNCH_AGENT',
        'SAVED_STATE',
        'WEBKIT_STORAGE',
        'CLI_BINARY',
        'CLI_CONFIG',
        'CLI_DATA',
        'OTHER'
    )),
    path TEXT NOT NULL,
    is_user_level INTEGER NOT NULL CHECK (is_user_level IN (0, 1)),
    path_exists INTEGER NOT NULL CHECK (path_exists IN (0, 1)),
    estimated_size_bytes INTEGER NOT NULL DEFAULT 0,
    file_count INTEGER NOT NULL DEFAULT 0,
    discovered_at TEXT NOT NULL,
    scan_proves_safe INTEGER NOT NULL DEFAULT 0 CHECK (scan_proves_safe = 0),
    FOREIGN KEY (profile_urn) REFERENCES application_profiles (profile_urn) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_app_dir_map_profile
ON application_directory_mappings (profile_urn, directory_type);

CREATE INDEX IF NOT EXISTS idx_app_dir_map_app_id
ON application_directory_mappings (app_id, directory_type);

CREATE INDEX IF NOT EXISTS idx_app_dir_map_path
ON application_directory_mappings (path);

CREATE VIEW IF NOT EXISTS v_application_footprint_summary AS
SELECT
    profile_urn,
    app_id,
    COUNT(*) AS total_directories_mapped,
    SUM(CASE WHEN path_exists = 1 THEN 1 ELSE 0 END) AS existing_directories_count,
    SUM(estimated_size_bytes) AS total_estimated_size_bytes,
    SUM(file_count) AS total_file_count,
    MAX(discovered_at) AS last_mapped_at,
    0 AS scan_proves_safe
FROM application_directory_mappings
GROUP BY profile_urn, app_id;

-- DOWN
DROP VIEW IF EXISTS v_application_footprint_summary;
DROP INDEX IF EXISTS idx_app_dir_map_path;
DROP INDEX IF EXISTS idx_app_dir_map_app_id;
DROP INDEX IF EXISTS idx_app_dir_map_profile;
DROP TABLE IF EXISTS application_directory_mappings;
```

---

## 4. Directory Resolution Heuristics across macOS Topology

For a given application with bundle ID (e.g. `com.google.Chrome` or `org.mozilla.firefox`), display name (e.g. `Google Chrome`), and install path:

1. **`BUNDLE_ROOT`**:
   - The primary `.app` bundle path (e.g. `/Applications/Google Chrome.app`).
2. **`APPLICATION_SUPPORT`**:
   - System-wide: `/Library/Application Support/{display_name}` and `/Library/Application Support/{bundle_id}`.
   - User-level: `~/Library/Application Support/{display_name}` and `~/Library/Application Support/{bundle_id}`.
3. **`PREFERENCES`**:
   - System-wide: `/Library/Preferences/{bundle_id}.plist`.
   - User-level: `~/Library/Preferences/{bundle_id}.plist`.
4. **`CACHES`**:
   - System-wide: `/Library/Caches/{bundle_id}`.
   - User-level: `~/Library/Caches/{bundle_id}`.
5. **`LOGS`**:
   - System-wide: `/Library/Logs/{display_name}` and `/Library/Logs/{bundle_id}`.
   - User-level: `~/Library/Logs/{display_name}` and `~/Library/Logs/{bundle_id}`.
6. **`CONTAINER`**:
   - Sandboxed applications: `~/Library/Containers/{bundle_id}`.
7. **`GROUP_CONTAINER`**:
   - App Groups: `~/Library/Group Containers/{group_id}` or `~/Library/Group Containers/*.{bundle_id}`.
8. **`LAUNCH_AGENT`**:
   - System-wide: `/Library/LaunchAgents/{bundle_id}*.plist` and `/Library/LaunchDaemons/{bundle_id}*.plist`.
   - User-level: `~/Library/LaunchAgents/{bundle_id}*.plist`.
9. **`SAVED_STATE`**:
   - `~/Library/Saved Application State/{bundle_id}.savedState`.
10. **`WEBKIT_STORAGE`**:
    - `~/Library/WebKit/{bundle_id}` and `~/Library/HTTPStorages/{bundle_id}`.
11. **CLI Tool Support Directories (XDG-Compliant)**:
    - Config: `~/.config/{tool_name}`.
    - Data: `~/.local/share/{tool_name}`.
    - Cache: `~/.cache/{tool_name}`.

---

## 5. Non-Surveillance Privacy Boundary (`SC-04`)

The mapper implements strict privacy validation:
1. **Forbidden Directories**: Any path located in or resolving to `~/Documents`, `~/Desktop`, `~/Downloads`, `~/Pictures`, `~/Music`, `~/Movies`, `~/.ssh`, `~/.aws`, `~/.gnupg`, or `~/.kube` raises a `ValueError` with `SC-04 Invariant Violation`.
2. **Prohibited File Extensions**: Files ending in `.docx`, `.xlsx`, `.pptx`, `.pdf`, `.pages`, `.key`, `.numbers`, etc., are strictly excluded from mapped application binaries.
3. **Zero Content Inspection**: Only filesystem metadata (`st_size`, `st_mode`, entry counts) is read. No files are opened for content reading or payload scraping.
