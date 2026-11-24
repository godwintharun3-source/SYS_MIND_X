# Architecture Design: Application Purpose Classification with Evidence Labels (Day 101)

## 1. Context & Purpose
In SYSTEM MIND X, understanding installed applications without invasive user surveillance requires structured, verifiable functional role categorization. An AI-native operating system supervisor must understand what an application is designed to do (e.g., whether it is a developer IDE, web browser, communication client, or system utility) to properly contextualize its behavior, resource demands, and permission requirements.

However, in accordance with the System Charter:
- The AI model is a planner and explainer, not an authoritative execution environment.
- Classification must not rely on ungrounded LLM guesswork or hallucinations.
- The deterministic classification engine must be grounded in multi-signal evidence extracted from verified application artifacts (declarative metadata, code signatures, linked frameworks, entitlements, and execution locations).
- Every assigned purpose must carry explicit, auditable **evidence labels**.
- Component ownership boundaries (`SC-02`) must ensure user applications cannot have their classification altered by autonomous agents to bypass security policies.
- The universal invariant `scan_proves_safe = False` (`SC-03`) applies unconditionally: identifying an application's purpose records functional intent, never that the application is safe, benign, or free of vulnerabilities.
- Non-surveillance privacy boundaries (`SC-04`) strictly prohibit inspecting personal user folders or document files during classification.

---

## 2. Invariants & Safety Constraints

- **`INV-PURPOSE-01` (Deterministic Multi-Signal Synthesis):** Purpose classifications are derived deterministically by evaluating evidence labels across bundle metadata (`LSApplicationCategoryType`), bundle ID conventions, publisher/code signature, linked dependencies, entitlements, and package sources.
- **`INV-PURPOSE-02` (Granular Evidence Attribution):** Every assigned primary or secondary purpose must link to at least one typed, weighted `PurposeEvidenceLabel` detailing the exact metadata key, framework, entitlement, or bundle pattern that justified the classification.
- **`INV-PURPOSE-03` (Component Ownership Sovereignty - `SC-02`):** Classifications for `USER_MANAGED` and `VENDOR_MANAGED` applications inherit `is_user_managed_protected = True`. Autonomous agents are barred from mutating or reclassifying user applications (`is_autonomous_mutation_allowed = False`).
- **`INV-PURPOSE-04` (Universal 'Scan != Safe' Invariant - `SC-03`):** Enforced at SQLite schema level (`CHECK (scan_proves_safe = 0)` on `application_purpose_classifications` and `application_purpose_evidence_labels`), view level (`0 as scan_proves_safe`), and Python dataclasses (`scan_proves_safe: bool = False`). Purpose classification records capability role, never safety, benign intent, or freedom from compromise.
- **`INV-PURPOSE-05` (Non-Surveillance Privacy Boundary - `SC-04`):** Evidence extraction is restricted to application bundles (`/Applications`, `/System/Applications`, `~/Applications`), system libraries, and package receipts. Inspecting personal user folders (`~/Documents`, `~/Desktop`, `~/Downloads`, `~/.ssh`) or user document formats (`.docx`, `.pdf`, `.pages`) is strictly prohibited.
- **`INV-PURPOSE-06` (Zero Ambient Shell Authority - `SC-01`):** All classification algorithms, plist parsing, heuristic weighting, and SQLite queries execute in pure Python using parameterized SQL without spawning shell processes (`defaults`, `mdfind`, `sudo`).
- **`INV-PURPOSE-07` (Multi-Category & Disambiguation Resolution):** Applications spanning multiple domains (e.g. Chrome is primarily `WEB_BROWSER` but secondarily `DEVELOPER_TOOL`) designate a `primary_purpose` with the highest composite evidence score and aggregate remaining valid categories in `secondary_purposes`.
- **`INV-PURPOSE-08` (Relational Integrity & Cascade):** Foreign key constraints ensure that deleting an `application_profile` cascades to delete its purpose classification and all associated evidence labels.

---

## 3. Capability & Classification Taxonomy

### 3.1 Purpose Categories (`PurposeCategory`)
| Category | Description | Representative Examples |
| :--- | :--- | :--- |
| `DEVELOPER_TOOL` | IDEs, compilers, debuggers, version control, terminals, build tools | Xcode, VS Code, Git, Terminal, iTerm2, Docker |
| `WEB_BROWSER` | Desktop web browsing engines and browsers | Safari, Google Chrome, Firefox, Brave, Arc |
| `COMMUNICATION` | Chat, email, video conferencing, team collaboration | Slack, Zoom, Microsoft Teams, Discord, Signal, Mail |
| `PRODUCTIVITY` | Document editing, spreadsheets, note taking, project planning | Pages, Numbers, Keynote, MS Office, Notion, Obsidian |
| `CREATIVE_MEDIA` | Audio/video editing, image processing, 3D modeling, players | Photoshop, Final Cut Pro, Blender, Logic Pro, Spotify, VLC |
| `SYSTEM_UTILITY` | System diagnostics, archivers, launchers, password managers | Activity Monitor, Disk Utility, Raycast, Alfred, 1Password |
| `SECURITY_ADMINISTRATION` | Firewalls, network analyzers, security suites, VPNs | Wireshark, Little Snitch, Malwarebytes, OpenVPN |
| `DATABASE_BACKEND` | Local database servers, caches, database management clients | Postgres, MySQL, Redis, TablePlus, DBeaver |
| `GAMING_ENTERTAINMENT` | Interactive games, game engines, game store clients | Steam, Unity, Epic Games Launcher, Minecraft |
| `BACKGROUND_SERVICE` | Background daemons, sync agents, helpers | launchd daemons, cloud file sync background agents |
| `UNKNOWN_UNCLASSIFIED` | Applications lacking sufficient corroborating evidence | Custom in-house or unclassified binaries |

### 3.2 Evidence Sources (`EvidenceSource`)
| Source | Weight | Extraction Mechanism |
| :--- | :--- | :--- |
| `BUNDLE_METADATA` | High ($0.9$) | `LSApplicationCategoryType` in `Info.plist` (e.g., `public.app-category.developer-tools`) |
| `CODE_SIGNING` | Strong ($0.8$) | Publisher name, Team ID, Apple system anchor |
| `BUNDLE_IDENTIFIER` | Moderate ($0.7$) | Reverse domain identifier prefixes (`com.apple.dt.*`, `com.google.Chrome.*`) |
| `FILE_SYSTEM_LOCATION` | Moderate ($0.6$) | Installation paths (`/Applications/Utilities`, `/usr/bin`, `~/.cargo/bin`) |
| `DECLARED_ENTITLEMENT` | Strong ($0.75$) | Entitlements (`allow-jit`, `network.client`, `device.camera`) |
| `DEPENDENCY_LINKAGE` | High ($0.85$) | Linked Mach-O frameworks (`WebKit`, `AVFoundation`, `Metal`, `XCTest`) |
| `PROCESS_HIERARCHY` | Strong ($0.75$) | Observed child process roles (`WEB_CONTENT_WORKER`, `RENDERER`) |
| `PACKAGE_ECOSYSTEM` | High ($0.8$) | Package manager provenance (Homebrew formula, cargo, pipx) |
| `USER_SPECIFIED` | Authoritative ($1.0$) | Explicit user confirmation or override |

---

## 4. Multi-Signal Scoring Algorithm

For each candidate `PurposeCategory` $C$, the composite evidence score $S(C)$ is calculated as:
$$S(C) = 1.0 - \prod_{e \in E_C} (1.0 - w_e \cdot c_e)$$
where:
- $E_C$ is the set of observed evidence labels pointing to category $C$.
- $w_e \in [0.0, 1.0]$ is the source confidence weight.
- $c_e \in [0.0, 1.0]$ is the specific label indicator confidence.

The category with $\max S(C)$ is selected as `primary_purpose`. Any other category where $S(C) \ge 0.40$ is appended to `secondary_purposes`. If no category exceeds $0.30$, `primary_purpose` defaults to `UNKNOWN_UNCLASSIFIED`.

---

## 5. Schema Specification (Migration 0032)

```sql
-- Table: application_purpose_classifications
CREATE TABLE IF NOT EXISTS application_purpose_classifications (
    classification_urn TEXT PRIMARY KEY,
    profile_urn TEXT NOT NULL REFERENCES application_profiles(profile_urn) ON DELETE CASCADE,
    primary_purpose TEXT NOT NULL,
    secondary_purposes_json TEXT NOT NULL DEFAULT '[]',
    confidence_score REAL NOT NULL CHECK(confidence_score >= 0.0 AND confidence_score <= 1.0),
    classification_method TEXT NOT NULL,
    ownership TEXT NOT NULL,
    is_user_managed_protected INTEGER NOT NULL DEFAULT 1,
    is_autonomous_mutation_allowed INTEGER NOT NULL DEFAULT 0 CHECK(is_autonomous_mutation_allowed = 0),
    scan_proves_safe INTEGER NOT NULL DEFAULT 0 CHECK(scan_proves_safe = 0),
    privacy_boundary_validated INTEGER NOT NULL DEFAULT 1 CHECK(privacy_boundary_validated = 1),
    classified_at TEXT NOT NULL,
    provenance_source TEXT NOT NULL,
    UNIQUE(profile_urn)
);

-- Table: application_purpose_evidence_labels
CREATE TABLE IF NOT EXISTS application_purpose_evidence_labels (
    label_id TEXT PRIMARY KEY,
    profile_urn TEXT NOT NULL REFERENCES application_profiles(profile_urn) ON DELETE CASCADE,
    source TEXT NOT NULL,
    category_indicator TEXT NOT NULL,
    tag TEXT NOT NULL,
    description TEXT NOT NULL,
    confidence_weight REAL NOT NULL CHECK(confidence_weight >= 0.0 AND confidence_weight <= 1.0),
    scan_proves_safe INTEGER NOT NULL DEFAULT 0 CHECK(scan_proves_safe = 0),
    observed_at TEXT NOT NULL,
    provenance_source TEXT NOT NULL
);

-- View: v_application_purpose_summary
CREATE VIEW IF NOT EXISTS v_application_purpose_summary AS
SELECT
    c.classification_urn,
    c.profile_urn,
    p.app_id,
    p.display_name,
    c.primary_purpose,
    c.secondary_purposes_json,
    c.confidence_score,
    c.classification_method,
    c.ownership,
    c.is_user_managed_protected,
    c.is_autonomous_mutation_allowed,
    0 AS scan_proves_safe,
    c.privacy_boundary_validated,
    COUNT(e.label_id) AS total_evidence_count,
    c.classified_at
FROM application_purpose_classifications c
JOIN application_profiles p ON c.profile_urn = p.profile_urn
LEFT JOIN application_purpose_evidence_labels e ON c.profile_urn = e.profile_urn
GROUP BY c.classification_urn;
```
