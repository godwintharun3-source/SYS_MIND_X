# DAY 115 — Software and Developer Documentation Source Registry

## 1. Objective & Scope
Create a strongly typed, privacy- and ownership-segregated **Software and Developer Documentation Source Registry** (`src/system_mind/knowledge/software_developer_registry.py`) and reversible SQLite schema (`Migration 0042`) extending Milestone 7 (`ENG-11`) atop Days 111–114.

The registry catalogs authoritative language runtime, compiler/toolchain, package manager, SDK, database engine, and explicitly consented workspace documentation (Python/PyPI, Rust/Cargo, Node/TypeScript, Homebrew, Tauri, Apple Swift/Xcode, SQLite, local repository specs) with version pinning, ecosystem metadata, `SC-02` autonomous-update exclusions for `USER_MANAGED` / `VENDOR_MANAGED` tools, and mandatory routing through Day 111 `KnowledgeIngestionPolicyEngine` and Day 112 `DocumentationIngestor`.

## 2. Architecture & Design
1. **Typed Registry Entries (`SoftwareDeveloperSourceSpec`)**:
   - Captures `source_id`, `ecosystem` (`DeveloperEcosystem`), `category` (`SoftwareDocCategory`), `package_or_tool_name`, `version_constraint`, `platform_scope`, `ownership_class` (`ComponentOwnership`), `is_excluded_from_autonomous_updates`, `claimed_trust_level`, `verification_method`, `source_uri`, `content_format`, `publisher_name`, `publisher_domain`, `user_consent_granted`, `freshness_ttl_hours`, and optional local `mock_body`.
   - Enforces non-negotiable boundaries at construction:
     - If `ownership_class in (USER_MANAGED, VENDOR_MANAGED)`, `is_excluded_from_autonomous_updates` MUST be `True` (`SC-02`).
     - `can_install_or_modify_packages = False` (`SC-02` / zero silent `pip`/`cargo`/`npm`/`brew` mutation).
     - `can_execute_samples = False` (`SC-01` / `NG-04` — embedded CLI examples in docs remain passive text).
     - `can_bypass_policy_gate = False` (`SC-02`) and `scan_proves_safe = False` (`SC-03`).
2. **Trust Tiers & Consent Enforcement**:
   - Official language/runtime/package-index documentation uses `VENDOR_VERIFIED` (`TLS_ALLOWLISTED_VENDOR`) over HTTPS (`docs.python.org`, `doc.rust-lang.org`, `formulae.brew.sh`, `pypi.org`, `crates.io`, `developer.apple.com`, plus opt-in `EXTENDED_SOFTWARE_DEVELOPER_DOMAINS`: `nodejs.org`, `typescriptlang.org`, `tauri.app`, `sqlite.org`, `pytest.org`, `go.dev`, `docs.docker.com`).
   - Workspace project docs use `USER_APPROVED_WORKSPACE` with explicit `user_consent_granted=True`, rejecting consentless workspace files or `SC-04` personal folders (`~/Documents`, `~/Desktop`, `~/Downloads`, `~/.ssh`).
3. **Mandatory Firewall & Versioned Ingestion Funnel**:
   - `sync_source()` and `sync_all()` upsert entries in Migration `0042` (`software_developer_doc_sources`, `software_developer_sync_events`, `v_software_developer_doc_registry`) and ingest strictly via `DocumentationIngestor` so HTML sanitization, full-body injection/secret screening, SHA-256 deduplication, and `supersedes_version_id` version tracking apply uniformly.

## 3. Core Invariants
- **`INV-SWREG-01` (Zero Package Auto-Update / Zero Sample Execution, `SC-01` / `SC-02` / `NG-04`)**: `can_install_or_modify_packages = False`, `can_execute_samples = False`, and `USER_MANAGED`/`VENDOR_MANAGED` tools enforce `is_excluded_from_autonomous_updates = True`.
- **`INV-SWREG-02` (Explicit Consent & Non-Surveillance Perimeter, `SC-04`)**: Local workspace docs require `user_consent_granted = True`, non-surveillance paths outside personal folders, and reject executable/credential formats (`.sh`, `.exe`, `.env`, `.pem`, `.key`, `.sqlite`).
- **`INV-SWREG-03` (Mandatory Firewall Funnel & Rogue Domain Defense)**: All docs pass through `KnowledgeIngestionPolicyEngine`; unapproved domains fail safe downward to `UNTRUSTED_EXTERNAL` / `QUARANTINE`, and docs containing `curl ... | bash` prompt injections are quarantined with `can_ground_planner = False`.
- **`INV-SWREG-04` (Universal `Scan != Safe`, `SC-03`)**: `scan_proves_safe = False` / `CHECK (scan_proves_safe = 0)` across all models, tables, views, and audit reports.

## 4. Explicit I/O, Error States, Permission Requirements & Platform Behavior
| Condition | Output / Error | Behavior |
|---|---|---|
| Verified language/SDK/toolchain source (`docs.python.org`, `doc.rust-lang.org`, `formulae.brew.sh`, etc.) | `INGESTED` / `DEDUPLICATED` | Stored with `is_excluded_from_autonomous_updates=True` (for user/vendor tools), zero package execution |
| Mock catalog sync (`mock_mode=True`) | `MOCK_ONLY`, `ingested_count=6` | Deterministic offline developer/workspace doc specs without network fetches |
| `USER_MANAGED` entry with `is_excluded_from_autonomous_updates=False` | `ValueError` / `sqlite3.IntegrityError` | Rejected deterministically (`SC-02`) |
| `http://`, `.sh`/`.env`/`.pem`, `SC-04` personal folder (`~/Documents`, `~/.ssh`), or unconsented workspace | `ValueError` or `REJECTED` / `QUARANTINED` | Blocked pre-registration or downgraded/quarantined by firewall |
| Platform / privileges | Cross-platform pure Python & SQLite | Requires zero elevated permissions across macOS, Windows, and Linux |
