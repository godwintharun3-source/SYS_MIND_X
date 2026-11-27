# Architecture Design: User-Approved Application Tags and Workflow Context (Day 102)

## 1. Context & Purpose
In SYSTEM MIND X, understanding installed applications without invasive surveillance requires coupling automated profiling with user-directed semantic organization. While automated engines can catalog bundle IDs, publisher certificates, linked frameworks, entitlements, and resource baselines (Days 091–101), only the human user possesses authoritative insight into how applications are utilized in practice—such as whether an application is dedicated to confidential work, personal entertainment, sensitive financial management, or client project engineering.

Furthermore, applications do not operate in isolation; they are deployed within **Workflow Contexts** (e.g. "Full-Stack Web Development", "Incident Response Investigation", "Podcast Audio Production").

In accordance with the System Charter:
- The AI model is a planner and explainer, not an authoritative execution environment.
- Tags affecting application classification or policy must be user-approved or user-created.
- Autonomous agents may propose tags based on telemetry, but tags remain in a `PROPOSED` state until explicitly confirmed by the user (`USER_APPROVED`).
- Component ownership boundaries (`SC-02`) mandate that user applications cannot have tags or workflow contexts autonomously altered or forced by agents.
- The universal invariant `scan_proves_safe = False` (`SC-03`) applies unconditionally: tagging an application (e.g. `work`, `internal`, `utility`) records organizational context, never that the software is safe, benign, or free of vulnerabilities.
- Non-surveillance privacy boundaries (`SC-04`) strictly prohibit reading personal user directories (`~/Documents`, `~/Desktop`, `~/Downloads`, `~/.ssh`) or document contents (`.docx`, `.pdf`, `.pages`) to infer tags.

---

## 2. Invariants & Safety Constraints

- **`INV-TAG-01` (User Sovereignty & Explicit Approval State):** Every application tag maintains an explicit `TagApprovalState` (`USER_CREATED`, `USER_APPROVED`, `PROPOSED`, `REJECTED`). Autonomous agents may only submit proposals (`PROPOSED`); tags are active in policy evaluation only when in `USER_CREATED` or `USER_APPROVED` state.
- **`INV-TAG-02` (Component Ownership Sovereignty - `SC-02`):** User-managed applications (`USER_MANAGED`, `VENDOR_MANAGED`) inherit `is_user_managed_protected = True`. Autonomous agents are barred from unilaterally mutating, deleting, or forcing tags onto user applications (`is_autonomous_mutation_allowed = False`).
- **`INV-TAG-03` (Universal 'Scan != Safe' Invariant - `SC-03`):** Enforced at SQLite schema level (`CHECK (scan_proves_safe = 0)` on `application_user_tags`, `application_workflow_contexts`, and `application_workflow_bindings`), view level (`0 as scan_proves_safe`), and Python dataclasses (`scan_proves_safe: bool = False`). Tagging or workflow contextualization records categorization, never code safety or vulnerability immunity.
- **`INV-TAG-04` (Non-Surveillance Privacy Boundary - `SC-04`):** Tag and workflow assignment must not inspect user file contents, process memory, or personal directories (`~/Documents`, `~/Desktop`, `~/Downloads`, `~/.ssh`).
- **`INV-TAG-05` (Zero Ambient Shell Authority - `SC-01`):** All tag management, workflow mapping, and queries execute in pure Python using parameterized SQLite without spawning shell processes (`tag`, `xattr`, `defaults`).
- **`INV-TAG-06` (Structured Workflow Context Modeling):** Workflows model operational domains with explicit criticality levels (`CriticalityLevel`: `MISSION_CRITICAL`, `HIGH`, `STANDARD`, `LOW`) and lifecycle states (`WorkflowStatus`: `ACTIVE`, `DORMANT`, `ARCHIVED`).
- **`INV-TAG-07` (Audit Trail & Attribution):** Every tag and workflow binding records who created or approved it (`actor`: e.g. `user`, `agent_proposal`), the approval timestamp (`approved_at`), and an optional justification/provenance string.
- **`INV-TAG-08` (Relational Referential Integrity & Cascade):** SQLite foreign keys with `ON DELETE CASCADE` ensure that deleting an `application_profile` removes its tag bindings and workflow linkages cleanly.

---

## 3. Data Taxonomy & Domain Models

### 3.1 Tag Approval State (`TagApprovalState`)
| State | Description | Active for Policy |
| :--- | :--- | :--- |
| `USER_CREATED` | Explicitly created by the user | Yes |
| `USER_APPROVED` | Proposed by system/agent, confirmed by user | Yes |
| `PROPOSED` | Suggested by system heuristics, awaiting confirmation | No |
| `REJECTED` | Proposed by system, rejected by user | No |

### 3.2 Tag Domain Categories (`TagDomain`)
| Domain | Description | Representative Examples |
| :--- | :--- | :--- |
| `ORGANIZATIONAL` | Departmental or personal classification | `work`, `personal`, `client-a`, `freelance` |
| `ENVIRONMENT` | Execution or network tier | `production`, `staging`, `local-dev`, `isolated-net` |
| `DATA_SENSITIVITY`| Sensitivity of manipulated data | `confidential`, `pii-handling`, `public-data` |
| `FUNCTIONAL` | Custom functional role | `code-editor`, `vpn-client`, `chat`, `screencast` |
| `MAINTENANCE` | Custom update or attention flag | `pinned-version`, `manual-update-only` |

### 3.3 Workflow Criticality (`WorkflowCriticality`)
- `MISSION_CRITICAL`: Unplanned downtime or disruption severely impairs core operations.
- `HIGH`: Operational slowdown or disruption impairs daily deliverables.
- `STANDARD`: Normal operational workflow.
- `LOW`: Casual, background, or non-essential workflow.

### 3.4 Workflow Status (`WorkflowStatus`)
- `ACTIVE`: Currently ongoing or regularly executed workflow.
- `DORMANT`: Infrequently used workflow retained for reference.
- `ARCHIVED`: Completed or deprecated workflow.

---

## 4. Schema Specification (Migration 0033)

```sql
-- Table: application_user_tags
CREATE TABLE IF NOT EXISTS application_user_tags (
    tag_id TEXT PRIMARY KEY,
    profile_urn TEXT NOT NULL REFERENCES application_profiles(profile_urn) ON DELETE CASCADE,
    app_id TEXT NOT NULL,
    tag_name TEXT NOT NULL,
    tag_domain TEXT NOT NULL,
    approval_state TEXT NOT NULL CHECK(approval_state IN ('USER_CREATED', 'USER_APPROVED', 'PROPOSED', 'REJECTED')),
    actor TEXT NOT NULL,
    justification TEXT NOT NULL DEFAULT '',
    is_user_managed_protected INTEGER NOT NULL DEFAULT 1 CHECK(is_user_managed_protected IN (0, 1)),
    is_autonomous_mutation_allowed INTEGER NOT NULL DEFAULT 0 CHECK(is_autonomous_mutation_allowed = 0),
    scan_proves_safe INTEGER NOT NULL DEFAULT 0 CHECK(scan_proves_safe = 0),
    created_at TEXT NOT NULL,
    approved_at TEXT,
    provenance_source TEXT NOT NULL,
    CONSTRAINT uq_app_tag UNIQUE (profile_urn, tag_name)
);

-- Table: application_workflow_contexts
CREATE TABLE IF NOT EXISTS application_workflow_contexts (
    workflow_id TEXT PRIMARY KEY,
    workflow_name TEXT NOT NULL UNIQUE,
    description TEXT NOT NULL DEFAULT '',
    criticality TEXT NOT NULL CHECK(criticality IN ('MISSION_CRITICAL', 'HIGH', 'STANDARD', 'LOW')),
    status TEXT NOT NULL CHECK(status IN ('ACTIVE', 'DORMANT', 'ARCHIVED')),
    owner TEXT NOT NULL DEFAULT 'user',
    is_user_managed_protected INTEGER NOT NULL DEFAULT 1 CHECK(is_user_managed_protected IN (0, 1)),
    is_autonomous_mutation_allowed INTEGER NOT NULL DEFAULT 0 CHECK(is_autonomous_mutation_allowed = 0),
    scan_proves_safe INTEGER NOT NULL DEFAULT 0 CHECK(scan_proves_safe = 0),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    provenance_source TEXT NOT NULL
);

-- Table: application_workflow_bindings
CREATE TABLE IF NOT EXISTS application_workflow_bindings (
    binding_id TEXT PRIMARY KEY,
    workflow_id TEXT NOT NULL REFERENCES application_workflow_contexts(workflow_id) ON DELETE CASCADE,
    profile_urn TEXT NOT NULL REFERENCES application_profiles(profile_urn) ON DELETE CASCADE,
    app_id TEXT NOT NULL,
    role_in_workflow TEXT NOT NULL DEFAULT 'PRIMARY',
    approval_state TEXT NOT NULL CHECK(approval_state IN ('USER_CREATED', 'USER_APPROVED', 'PROPOSED', 'REJECTED')),
    actor TEXT NOT NULL,
    is_user_managed_protected INTEGER NOT NULL DEFAULT 1 CHECK(is_user_managed_protected IN (0, 1)),
    is_autonomous_mutation_allowed INTEGER NOT NULL DEFAULT 0 CHECK(is_autonomous_mutation_allowed = 0),
    scan_proves_safe INTEGER NOT NULL DEFAULT 0 CHECK(scan_proves_safe = 0),
    bound_at TEXT NOT NULL,
    provenance_source TEXT NOT NULL,
    CONSTRAINT uq_workflow_app_binding UNIQUE (workflow_id, profile_urn)
);

-- View: v_application_workflow_summary
CREATE VIEW IF NOT EXISTS v_application_workflow_summary AS
SELECT
    p.profile_urn,
    p.app_id,
    p.display_name,
    p.ownership,
    COUNT(DISTINCT t.tag_id) AS total_tags_count,
    COUNT(DISTINCT CASE WHEN t.approval_state IN ('USER_CREATED', 'USER_APPROVED') THEN t.tag_id END) AS active_tags_count,
    COUNT(DISTINCT CASE WHEN t.approval_state = 'PROPOSED' THEN t.tag_id END) AS proposed_tags_count,
    COUNT(DISTINCT b.workflow_id) AS total_workflows_count,
    GROUP_CONCAT(DISTINCT CASE WHEN t.approval_state IN ('USER_CREATED', 'USER_APPROVED') THEN t.tag_name END) AS active_tag_names,
    0 AS scan_proves_safe
FROM application_profiles p
LEFT JOIN application_user_tags t ON p.profile_urn = t.profile_urn
LEFT JOIN application_workflow_bindings b ON p.profile_urn = b.profile_urn AND b.approval_state IN ('USER_CREATED', 'USER_APPROVED')
GROUP BY p.profile_urn, p.app_id, p.display_name, p.ownership;
```
