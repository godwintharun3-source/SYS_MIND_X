# Developer Tooling Boundary (`tools/`)

**Architectural Scope:** Cross-Cutting Developer Tooling & Invariant Checkers  
**Primary Technologies:** Python 3.10+, Bash/Zsh  
**Owner:** Developer Productivity & Release Engineering  

---

## 1. Scope & Purpose
The `tools/` workspace contains developer-facing automation, gate verification scripts, local testing utilities, and the 365-day plan progress tracker (`day_tracker.py`).

## 2. Permitted Dependencies
- **Outbound:** `src/` (for gate and policy verification), `schemas/`, `monorepo.json`.
- **Inbound:** Developer terminal invocations and CI/CD pipelines.

## 3. Boundary Invariants
1. **No Production Runtime Inclusion:** Tools code is strictly for local developer workflows and CI verification; it must never be bundled into the production daemon or UI release packages.
2. **Deterministic Verification:** Release gate checks and day tracking scripts must report truthful, evidence-backed results without mocking away failures.
3. **Host Safety:** Developer tools must not modify host macOS configurations, security settings, or system extensions without explicit approval.

## 4. Developer Tools Catalog

| Script / Tool | Primary Purpose | Invocation Example |
|---------------|-----------------|--------------------|
| `tools/dev_setup.py` | Local development bootstrap & prerequisite diagnostics | `python3 tools/dev_setup.py check` |
| `tools/setup_dev.sh` | Unprivileged POSIX shell wrapper for macOS / Linux | `./tools/setup_dev.sh` |
| `tools/setup_dev.ps1` | Unprivileged PowerShell wrapper for Windows 11 | `.\tools\setup_dev.ps1` |
| `tools/ci_runner.py` | Local multi-tier CI pipeline runner & dependency auditor | `python3 tools/ci_runner.py all` |
| `tools/mock_platform_cli.py` | Mock platform adapter inspection, telemetry & matrix audit | `python3 tools/mock_platform_cli.py inspect` |
| `tools/clean_clone_verifier.py` | Clean-clone bootstrap verification and telemetry recorder | `python3 tools/clean_clone_verifier.py` |
| `tools/detect_macos.py` | macOS product version, build, architecture & host identity | `python3 tools/detect_macos.py` |
| `tools/detect_cpu.py` | macOS CPU model, core counts, P/E topology & hardware cache | `python3 tools/detect_cpu.py` |
| `tools/detect_memory.py` | macOS memory capacity, VM page breakdown, swap & pressure | `python3 tools/detect_memory.py` |
| `tools/detect_storage.py` | macOS storage volumes, APFS container, SSV seal & FileVault | `python3 tools/detect_storage.py` |
| `tools/detect_battery.py` | macOS battery state, power source, charging dynamics & health | `python3 tools/detect_battery.py` |
| `tools/detect_network.py` | macOS network interfaces, link states, routing & DNS metadata | `python3 tools/detect_network.py` |
| `tools/detect_gpu.py` | macOS GPU model, core count, Metal support & display inventory | `python3 tools/detect_gpu.py` |
| `tools/detect_usb.py` | macOS USB controllers, device descriptors & peripheral inventory | `python3 tools/detect_usb.py` |
| `tools/detect_processes.py` | macOS process table, PID, owner, resource usage & role telemetry | `python3 tools/detect_processes.py` |
| `tools/detect_services.py` | macOS launchd services, status, ownership & login-item inventory | `python3 tools/detect_services.py` |
| `tools/detect_apps.py` | macOS installed application bundles, versions & bundle identifiers | `python3 tools/detect_apps.py` |
| `tools/detect_signatures.py` | macOS application signatures, CDHash & Gatekeeper notarization | `python3 tools/detect_signatures.py` |
| `tools/detect_fsevents.py` | macOS FSEvents filesystem change notifications inspection | `python3 tools/detect_fsevents.py` |
| `tools/monitor_fsevents.py` | macOS FSEvents-based filesystem change notification monitor | `python3 tools/monitor_fsevents.py` |
| `tools/detect_endpoint_security.py` | macOS Endpoint Security feasibility, entitlement limits & fallbacks | `python3 tools/detect_endpoint_security.py` |
| `tools/detect_swift_bridge.py` | macOS native Swift companion bridge telemetry & user session audit | `python3 tools/detect_swift_bridge.py` |
| `tools/detect_user_agent.py` | macOS least-privilege user agent launchd service status & plist inspector | `python3 tools/detect_user_agent.py` |
| `tools/detect_collector_health.py` | macOS telemetry collector health, timeout & partial-data reporter | `python3 tools/detect_collector_health.py` |
| `tools/detect_observations.py` | macOS telemetry observation source timestamp & confidence inspector | `python3 tools/detect_observations.py` |
| `tools/detect_privacy_filter.py` | macOS telemetry privacy filter, path masking & metadata sanitization | `python3 tools/detect_privacy_filter.py` |
| `tools/detect_inventory.py` | Read-only macOS unified system inventory, capacity & health aggregator | `python3 tools/detect_inventory.py` |
| `tools/detect_collector_tests.py` | macOS telemetry collector unit tests & safety invariants auditor | `python3 tools/detect_collector_tests.py` |
| `tools/detect_integration_faults.py` | macOS integration fault tests & permission denials auditor | `python3 tools/detect_integration_faults.py` |
| `tools/detect_collector_stability.py` | macOS collector stability, bounded queue & sustained volume auditor | `python3 tools/detect_collector_stability.py` |
| `tools/detect_permissions.py` | macOS permission prompts, documentation & required entitlements auditor | `python3 tools/detect_permissions.py` |
| `tools/run_macos_companion.py` | Released read-only macOS companion agent runner, snapshot & milestone auditor | `python3 tools/run_macos_companion.py --snapshot` |
| `tools/detect_stable_identity.py` | Stable device identifier resolution, digital twin entity URN derivation & packaging auditor | `python3 tools/detect_stable_identity.py --audit` |
| `tools/detect_database_entities.py` | Digital twin database entity models, schema migration & packaging auditor | `python3 tools/detect_database_entities.py --audit` |
| `tools/detect_graph_persistence.py` | Digital twin graph-node & graph-edge persistence models, roundtrip & packaging auditor | `python3 tools/detect_graph_persistence.py --audit` |
| `tools/detect_system_observations.py` | Timestamped system observation records, temporal querying, state reconstruction & packaging auditor | `python3 tools/detect_system_observations.py --audit` |
| `tools/detect_system_events.py` | Append-only system event storage, cryptographic hash chaining, trigger immutability & packaging auditor | `python3 tools/detect_system_events.py --audit` |
| `tools/detect_entity_ingestion.py` | Digital twin entity relationship ingestion from collectors, process lineage, app ownership & packaging auditor | `python3 tools/detect_entity_ingestion.py --audit` |
| `tools/detect_temporal_validity.py` | Digital twin temporal validity intervals, domain TTLs, freshness scoring, stale markers & packaging auditor | `python3 tools/detect_temporal_validity.py --audit` |
| `tools/detect_state_snapshots.py` | Digital twin point-in-time state snapshots, deterministic digests, topology comparison & packaging auditor | `python3 tools/detect_state_snapshots.py --audit` |
| `tools/detect_observation_deltas.py` | Consecutive system observation change detection, attribute deltas, semantic classification & packaging auditor | `python3 tools/detect_observation_deltas.py --audit` |
| `tools/detect_state_reconciliation.py` | System-state reconciliation after collector gaps, temporal healing, confidence discounting & packaging auditor | `python3 tools/detect_state_reconciliation.py --audit` |
| `tools/detect_application_lifecycle.py` | Application installation, removal & lifecycle tracking, FSEvents mapping, historical reconstruction & packaging auditor | `python3 tools/detect_application_lifecycle.py --audit` |
| `tools/detect_process_lifecycle.py` | Process start and exit tracking, PID reuse handling, Endpoint Security event mapping & packaging auditor | `python3 tools/detect_process_lifecycle.py --audit` |
| `tools/detect_file_lifecycle.py` | File creation, modification & deletion tracking from monitored roots, privacy exclusion enforcement & packaging auditor | `python3 tools/detect_file_lifecycle.py --audit` |
| `tools/detect_fact_provenance.py` | Digital-twin fact provenance metadata, cryptographic evidence verification, tier filtering & packaging auditor | `python3 tools/detect_fact_provenance.py --audit` |
| `tools/detect_observation_scoring.py` | Observation confidence and source-quality scoring, penalty tracking, multi-sensor corroboration & packaging auditor | `python3 tools/detect_observation_scoring.py --audit` |
| `tools/detect_hardware_os_queries.py` | Current and historical hardware and OS state queries, security posture, staleness tracking & packaging auditor | `python3 tools/detect_hardware_os_queries.py --audit` |
| `tools/detect_app_process_queries.py` | Application-to-process relationship queries, multi-process trees, unassociated processes & packaging auditor | `python3 tools/detect_app_process_queries.py --audit` |
| `tools/detect_file_app_queries.py` | File-to-application relationship queries, runtime mutations, footprint summaries & packaging auditor | `python3 tools/detect_file_app_queries.py --audit` |
| `tools/detect_historical_timeline.py` | Historical timeline API, multi-dimensional filters, forensic incident windowing & packaging auditor | `python3 tools/detect_historical_timeline.py --audit` |
| `tools/detect_database_retention.py` | Database retention policies, WAL checkpoint vacuum compaction, online hot backups & packaging auditor | `python3 tools/detect_database_retention.py --audit` |
| `tools/detect_out_of_order_events.py` | Out-of-order & duplicate event handling, deduplication cache, state monotonicity & packaging auditor | `python3 tools/detect_out_of_order_events.py --audit` |
| `tools/detect_missing_events.py` | Missing event detection, unobserved inception/termination reconciliation, sequence gaps & packaging auditor | `python3 tools/detect_missing_events.py --audit` |
| `tools/benchmark_twin_performance.py` | Digital twin state-query and event-ingestion performance benchmarks & packaging auditor | `python3 tools/benchmark_twin_performance.py --audit` |
| `tools/generate_twin_consistency_report.py` | Digital twin structural, relational, temporal, and cryptographic consistency reporting & packaging auditor | `python3 tools/generate_twin_consistency_report.py --audit` |
| `tools/run_digital_twin.py` | Persistent macOS digital-twin Milestone 5 release CLI, coordinator & packaging auditor | `python3 tools/run_digital_twin.py --audit-milestone` |
| `tools/detect_application_profile.py` | Application profile schema, ownership categories, non-surveillance boundary inspector & packaging auditor | `python3 tools/detect_application_profile.py --audit` |
| `tools/detect_gui_applications.py` | GUI application inventory, bundle identifiers, package provenance & delta tracking inspector | `python3 tools/detect_gui_applications.py --audit` |
| `tools/detect_cli_tools.py` | Command-line tool inventory, package provenance (Homebrew/Cargo/pipx) & architecture inspector | `python3 tools/detect_cli_tools.py --audit` |
| `tools/detect_signing_evidence.py` | Application publisher, code signing, cdhash, entitlements & Gatekeeper notarization inspector | `python3 tools/detect_signing_evidence.py --audit` |
| `tools/detect_version_tracking.py` | Application version tracking, downgrade anomaly auditing, update ownership governance & packaging auditor | `python3 tools/detect_version_tracking.py --audit` |
| `tools/detect_application_directories.py` | Application bundle to installed files and support directory mapping, footprint estimation & packaging auditor | `python3 tools/detect_application_directories.py --audit` |
| `tools/detect_process_associations.py` | Running process to known application profile association, role classification, ownership protection & packaging auditor | `python3 tools/detect_process_associations.py --audit` |
| `tools/detect_application_dependencies.py` | Application declared and observed dependency mapping, Mach-O parser, ABI protection & packaging auditor | `python3 tools/detect_application_dependencies.py --audit` |
| `tools/detect_resource_baselines.py` | Application empirical resource-use baselines, execution states, deviation evaluation & packaging auditor | `python3 tools/detect_resource_baselines.py --audit` |
| `tools/detect_application_permissions.py` | Application permissions, declared entitlements, Info.plist privacy descriptions & packaging auditor | `python3 tools/detect_application_permissions.py --audit` |
| `tools/detect_application_purpose.py` | Application purpose classifications, multi-signal evidence labels & packaging auditor | `python3 tools/detect_application_purpose.py --audit` |
| `tools/detect_application_tags.py` | User-approved application tags, workflow operational contexts & packaging auditor | `python3 tools/detect_application_tags.py --audit` |
| `tools/detect_application_behaviour.py` | Application empirical behaviour baseline records, facets, lifecycle states & packaging auditor | `python3 tools/detect_application_behaviour.py --audit` |
| `tools/detect_application_deviations.py` | Application behavioral deviations without disruptive blocking, anomaly scoring & packaging auditor | `python3 tools/detect_application_deviations.py --audit` |
| `tools/detect_application_profile_detail.py` | Unified 360-degree application profile detail API, inventory overview, metrics & packaging auditor | `python3 tools/detect_application_profile_detail.py --audit` |
| `tools/detect_application_inventory_ui.py` | Application inventory & profile UI sandbox boundary, wire alignment & mock HTTP auditor | `python3 tools/detect_application_inventory_ui.py --audit` |
| `tools/detect_usage_privacy.py` | Application usage metadata privacy controls, policy/purge & redaction auditor | `python3 tools/detect_usage_privacy.py --audit` |
| `tools/detect_anomalous_applications.py` | Renamed, unsigned & partially installed application inspector & packaging auditor | `python3 tools/detect_anomalous_applications.py --audit` |
| `tools/detect_ownership_exclusions.py` | Application ownership classification, user/vendor exclusions & spoof-defense auditor | `python3 tools/detect_ownership_exclusions.py --audit` |
| `tools/run_application_context_milestone.py` | Milestone 6 application context intelligence release coordinator & certification auditor | `python3 tools/run_application_context_milestone.py --audit-milestone` |
| `tools/detect_knowledge_trust_policy.py` | Knowledge-source trust levels, ingestion policy firewall & migration 0038 auditor | `python3 tools/detect_knowledge_trust_policy.py --audit` |
| `tools/detect_documentation_ingestion.py` | Documentation ingestion with source provenance, version lineage & migration 0039 auditor | `python3 tools/detect_documentation_ingestion.py --audit` |
| `tools/detect_os_documentation_connectors.py` | OS documentation connector interfaces across platform matrix & migration 0040 auditor | `python3 tools/detect_os_documentation_connectors.py --audit` |
| `tools/detect_hardware_vendor_registry.py` | Hardware and vendor documentation source registry & migration 0041 auditor | `python3 tools/detect_hardware_vendor_registry.py --audit` |
| `tools/detect_software_developer_registry.py` | Software and developer documentation source registry & migration 0042 auditor | `python3 tools/detect_software_developer_registry.py --audit` |
| `tools/migrate.py` | SQLite database migration & integrity auditor | `python3 tools/migrate.py status` |
| `tools/test_runner.py` | Unified polyglot test orchestrator (Pytest, Cargo, Vitest) | `python3 tools/test_runner.py --all` |
| `tools/lint.py` | AST zero-ambient-shell checker & multi-tier static linter | `python3 tools/lint.py` |
| `tools/check_secrets.py` | High-entropy secret and credential file scanner | `python3 tools/check_secrets.py` |
| `tools/generate_types.py` | Canonical JSON Schema cross-language type generator | `python3 tools/generate_types.py --check` |
| `tools/day_tracker.py` | 365-day plan progress state machine & gate reviewer | `python3 tools/day_tracker.py status` |

