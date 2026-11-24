# DAY 094 — Design Specification: Extract Publisher, Signing, and Notarization Evidence

## 1. Overview and Engineering Objective

Continuing **Milestone 6: Application profiling and runtime boundaries (Days 091–115)**, Day 094 establishes the authoritative, unprivileged macOS code signing and notarization evidence extraction engine (`SigningEvidenceExtractor`), associated data models, packaging validator, developer CLI, and test suite.

Prior to Day 094, the system used heuristic classification (e.g. `bundle_id.startswith("com.apple.")`) to assign initial signing authority and signature status in `gui_inventory.py` and `cli_inventory.py`. Day 094 bridges this gap by introducing deep, passive introspection of cryptographic signatures, Apple Developer ID identities, Team IDs, cdhashes (Code Directory hashes), hardened runtime enforcement, Gatekeeper notarization tickets, and declared entitlements for both graphical application bundles (`.app`) and command-line binaries.

Crucially, this introspection is performed under strict non-surveillance and zero ambient authority boundaries:
1. **Zero Ambient Shell Authority (`SC-01`)**: All native introspection executes `/usr/bin/codesign` and `/usr/sbin/spctl` directly via `subprocess.run(..., shell=False, timeout=5.0)` with absolute binary paths. No shell interpreters (`sh`, `bash`, `zsh`) or ambient shell expansions are permitted.
2. **Component Ownership Preservation (`SC-02`)**: A valid Apple Developer ID signature, notarization ticket, or Mac App Store receipt does **not** alter an application's ownership tier. An application installed in `/Applications` or `~/Applications` classified as `USER_MANAGED` remains `is_excluded_from_autonomous_updates = True`. SYSTEM MIND X never autonomously updates, replaces, or mutates user-managed applications.
3. **Universal 'Scan != Safe' Invariant (`SC-03`)**: A valid cryptographic signature and Apple notarization ticket attest solely to the binary's origin and tamper-evident transit. They do **not** vouch for the application's runtime safety, benign intent, or absence of vulnerabilities. `scan_proves_safe = False` is enforced across all models, database records, and reports.
4. **Strict Non-Surveillance Privacy Boundary (`SC-04`)**: The evidence extractor strictly rejects inspecting files or folders residing inside personal user directories (`~/Documents`, `~/Desktop`, `~/Downloads`, `~/Pictures`, `~/Music`, `~/Movies`), private credentials (`~/.ssh`, `~/.aws`, `~/.gnupg`), browser caches, or personal document formats.

---

## 2. Invariants and Architectural Guarantees

| Invariant ID | Name | Architectural Guarantee |
|---|---|---|
| `INV-SIG-01` | Safe Subprocess Execution | Native tools (`/usr/bin/codesign`, `/usr/sbin/spctl`) are invoked strictly with `shell=False`, absolute paths, verified binary existence, and strict execution timeouts (max 5.0s). Ambient shell interpreters are forbidden. |
| `INV-SIG-02` | Non-Surveillance Boundary | The extractor enforces privacy boundaries by rejecting any inspection request targeting user document directories, cloud storage roots, personal home subdirectories, or private credentials. |
| `INV-SIG-03` | Universal 'Scan != Safe' | Every evidence record, profile, and audit snapshot contains `scan_proves_safe: bool = False`. Neither valid signatures nor Apple notarization grant execution immunity. |
| `INV-SIG-04` | Authoritative Authority Classification | Signing authorities are deterministically classified into `APPLE_PLATFORM`, `DEVELOPER_ID`, `SELF_SIGNED`, `ADHOC`, `UNTRUSTED`, or `UNKNOWN` based on the parsed X.509 certificate chain. |
| `INV-SIG-05` | Publisher Identity & Team ID Normalization | Team IDs are extracted as 10-character alphanumeric strings (or normalized system identifiers). Common names and publisher identities are sanitized and stripped of control characters. |
| `INV-SIG-06` | Entitlements Extraction & Parsing | Declared entitlements are retrieved via `codesign -d --entitlements :- <path>`, parsed safely using `plistlib`, and flattened into typed entitlement keys without ambient command piping. |
| `INV-SIG-07` | Component Ownership Protection | Profile enrichment preserves `ownership = USER_MANAGED` and `is_excluded_from_autonomous_updates = True`. Cryptographic verification never silently converts a user application into an auto-updatable component. |
| `INV-SIG-08` | Deterministic Mock & Platform Fallback | Full mock capability and graceful non-Darwin fallbacks ensure complete testability and CI execution in Linux and Windows environments without native macOS tooling. |

---

## 3. Data Contracts and Pipeline Architecture

### 3.1 `SigningEvidence` Dataclass

```python
@dataclass(frozen=True)
class SigningEvidence:
    """Authoritative cryptographic signature and notarization evidence."""
    target_path: str
    target_type: str  # "BUNDLE" | "BINARY"
    bundle_id: Optional[str] = None
    executable_path: Optional[str] = None
    authority: SigningAuthority = SigningAuthority.UNKNOWN
    status: SignatureStatus = SignatureStatus.UNKNOWN
    publisher_name: str = ""
    team_id: str = ""
    cdhash: Optional[str] = None
    is_hardened_runtime: bool = False
    notarization_status: NotarizationStatus = NotarizationStatus.UNKNOWN
    declared_entitlements: List[str] = field(default_factory=list)
    authorities: List[str] = field(default_factory=list)
    is_valid: bool = False
    collected_at: str = field(default_factory=...)
    evidence_source: str = "macos:codesign_spctl"
    scan_proves_safe: bool = False
```

### 3.2 Pipeline Integration Flow

```
+-------------------------------------------------------------------------------+
|                      Application Profile or File Path                         |
+-------------------------------------------------------------------------------+
                                        |
                                        v
+-------------------------------------------------------------------------------+
|                    Non-Surveillance Privacy Boundary Check                    |
|   (Rejects ~/Documents, ~/Desktop, ~/Downloads, ~/.ssh, ~/.aws, etc.)        |
+-------------------------------------------------------------------------------+
                                        |
                    +-------------------+-------------------+
                    | (Bundle Path)                         | (Binary Path)
                    v                                       v
+---------------------------------------+ +-------------------------------------+
|   codesign -dv --verbose=4 <bundle>   | |  codesign -dv --verbose=4 <binary>  |
|   codesign -d --entitlements :-       | |  codesign -d --entitlements :-      |
|   spctl --assess --type execute       | |  spctl --assess --type execute      |
+---------------------------------------+ +-------------------------------------+
                    \                                       /
                     \                                     /
                      v                                   v
+-------------------------------------------------------------------------------+
|                        SigningEvidenceExtractor                               |
|   - Parse certificates: Apple Inc., Developer ID, Ad-hoc, Unsigned            |
|   - Extract Team ID, cdhash, Hardened Runtime, Entitlements                   |
|   - Query Gatekeeper Notarization Ticket (spctl)                              |
+-------------------------------------------------------------------------------+
                                        |
                                        v
+-------------------------------------------------------------------------------+
|                         SigningEvidence Data Record                           |
|       (authority, status, publisher, team_id, cdhash, scan_proves_safe=False)  |
+-------------------------------------------------------------------------------+
                                        |
                                        v
+-------------------------------------------------------------------------------+
|                    ApplicationProfile Enrichment & Audit                      |
|   - Updates profile.publisher_name, profile.team_id                           |
|   - Updates profile.signing_authority, profile.signature_status               |
|   - Preserves ComponentOwnership.USER_MANAGED and update exclusion            |
+-------------------------------------------------------------------------------+
```

---

## 4. Subprocess Safety and Command Parsing

### 4.1 Native Codesign Verification
- Tool: `/usr/bin/codesign`
- Flags: `-dv --verbose=4 <path>` (Metadata introspection: output on `stderr`)
- Flags: `-v --strict <path>` (Cryptographic seal check: returncode 0 = valid)
- Flags: `-d --entitlements :- <path>` (Entitlements XML: output on `stdout`)

### 4.2 Gatekeeper Notarization Assessment
- Tool: `/usr/sbin/spctl`
- Flags: `--assess --type execute --verbose <path>`
- Return codes:
  - 0: Accepted (`source=Notarized Developer ID`, `source=Apple System`, or `source=Mac App Store`)
  - 3: Rejected / Not Notarized

---

## 5. Verification and Acceptance

1. **Unit & Contract Tests (`tests/test_signing_evidence.py`)**:
   - Verification of codesign metadata parser across diverse outputs (Apple System, Developer ID, Ad-hoc, Unsigned).
   - Verification of entitlements XML extractor with safe `plistlib` parsing.
   - Verification of spctl assessment parser across accepted, rejected, and unassessed targets.
   - Non-surveillance privacy boundary rejection tests (`SC-04`).
   - Component ownership preservation tests (`SC-02`).
   - Universal `scan_proves_safe = False` checks (`SC-03`).
   - Subprocess safety and timeout handling (`SC-01`).
2. **Packaging Validator (`src/system_mind/packaging/signing_evidence.py`)**:
   - Programmatic verification of all 8 design invariants (`INV-SIG-01` to `INV-SIG-08`).
3. **Developer CLI (`tools/detect_signing_evidence.py`)**:
   - Audits, scans live/mock targets, and enriches profiles with formatted JSON output.
