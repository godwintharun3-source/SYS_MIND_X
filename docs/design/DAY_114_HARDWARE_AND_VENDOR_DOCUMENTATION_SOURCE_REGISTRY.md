# DAY 114 — Hardware and Vendor Documentation Source Registry

## 1. Objective & Scope
Create a strongly typed, safety-segregated **Hardware and Vendor Documentation Source Registry** (`src/system_mind/knowledge/hardware_vendor_registry.py`) and reversible SQLite schema (`Migration 0041`) extending Milestone 7 (`ENG-11`) atop Day 111 (`trust_policy.py`), Day 112 (`ingestion.py`), and Day 113 (`os_connectors.py`).

The registry catalogs authoritative silicon, hardware-subsystem, and OEM vendor documentation sources (CPU/SoC, Unified Memory, GPU/Display, NVMe/Storage, Battery/Thermal, Network, USB/Thunderbolt, UEFI/TPM 2.0 security specs) with strict `VENDOR_MANAGED` / `SYSTEM_MANAGED` provenance, architecture/platform applicability (`ARM64_APPLE_SILICON`, `X86_64`, `CROSS_ARCH`), and mandatory routing through Day 111 `KnowledgeIngestionPolicyEngine` and Day 112 `DocumentationIngestor`.

## 2. Architecture & Design
1. **Typed Registry Entries (`HardwareVendorSourceSpec`)**:
   - Captures `vendor_id`, `vendor_name`, `vendor_domain`, `hardware_subsystem` (`HardwareSubsystem`), `architecture_scope` (`HardwareArchScope`), `platform_scope` (`DocumentPlatformScope`), `ownership_class` (`VENDOR_MANAGED` / `SYSTEM_MANAGED`), `claimed_trust_level`, `verification_method`, `source_uri`, `content_format`, `product_name`, `product_version`, `doc_version`, and `freshness_ttl_hours`.
   - Enforces non-goals & charter invariants at construction: `is_autonomous_flashing_allowed = False` (`NG-01`), `can_execute_firmware = False` (`NG-04`), `can_bypass_policy_gate = False` (`SC-02`), `scan_proves_safe = False` (`SC-03`), and rejects `USER_MANAGED` misclassification.
2. **Pre-Registration & Sync Admission Guards**:
   - Rejects non-HTTPS remote URLs, private/loopback SSRF IPs, `SC-04` personal paths, and firmware/binary/executable extensions (`.efi`, `.rom`, `.bin`, `.pkg`, `.dmg`, `.iso`, `.exe`, `.sh`).
   - Allows extending verified OEM/silicon vendor domains (`EXTENDED_HARDWARE_VENDOR_DOMAINS`: `arm.com`, `intel.com`, `amd.com`, `nvidia.com`, `nvmexpress.org`, `usb.org`, `uefi.org`, `trustedcomputinggroup.org`) only through an explicit policy config, while unapproved third-party vendor URLs still fail safe downward via `KnowledgeIngestionPolicyEngine`.
3. **Architecture & Platform Matrix Filtering**:
   - `evaluate_availability(spec, *, host_platform, host_arch, mock_mode)` evaluates whether an entry is `AVAILABLE`, `MOCK_ONLY`, `UNSUPPORTED_ARCH`, or `UNSUPPORTED_PLATFORM` without fabricating hardware compatibility.
   - `sync_source()` and `sync_mock_catalog()` persist definitions and sync audit events into Migration `0041` tables (`hardware_vendor_doc_sources`, `hardware_vendor_sync_events`, `v_hardware_vendor_doc_registry`) strictly via `DocumentationIngestor`.

## 3. Core Invariants
- **`INV-HWREG-01` (No Unattended Firmware Flashing / Zero Execution, `NG-01` / `SC-01` / `NG-04`)**: Hardware/vendor documentation is strictly passive reference text; `is_autonomous_flashing_allowed = False` and `can_execute_firmware = False` are immutable in Python and SQLite.
- **`INV-HWREG-02` (Ownership & Policy Segregation, `SC-02`)**: Vendor documentation entries cannot bypass deterministic policy gates (`can_bypass_policy_gate = False`) or authorize user-app updates.
- **`INV-HWREG-03` (Mandatory Firewall Funnel & Anti-Spoofing)**: Every synced vendor document goes through `KnowledgeIngestionPolicyEngine` + `DocumentationIngestor`; rogue/unlisted domains fail safe to `UNTRUSTED_EXTERNAL` / `QUARANTINED`, and prompt injections / secret leaks are quarantined/denied.
- **`INV-HWREG-04` (Universal `Scan != Safe` & Privacy Perimeter, `SC-03` / `SC-04`)**: `scan_proves_safe = False` (`CHECK (scan_proves_safe = 0)`) and zero personal user paths.

## 4. Explicit I/O, Error States, Permission Requirements & Platform Behavior
| Condition | Status / Error | Behavior |
|---|---|---|
| Verified Apple Silicon / Kernel / Windows vendor spec matching host | `AVAILABLE` / `INGESTED` | Cataloged + synced via `DocumentationIngestor` without elevated privileges |
| Mock catalog sync (`mock_mode=True`) | `MOCK_ONLY` | Deterministic offline vendor specs tagged `MOCK_ONLY` |
| X86_64 OEM/TPM spec queried on ARM64 macOS host | `UNSUPPORTED_ARCH` / `UNSUPPORTED_PLATFORM` | Surfaced honestly as not applicable to current hardware |
| Rogue non-allowlisted domain / HTTP / SSRF / `.efi`/`.bin` | `ValueError` or `REJECTED` / `QUARANTINED` | Blocked at registration or downgraded/rejected by firewall |
| `SC-04` personal folder / prompt injection / secret leak | `REJECTED` / `QUARANTINED` | Denied before read or quarantined cleanly with warnings |
