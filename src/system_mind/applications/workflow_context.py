"""User-Approved Application Tags and Workflow Context Management Engine.

Implements user-sovereign tagging, proposed tags with human confirmation workflows,
and multi-application operational workflow context bindings.

Enforces:
- INV-TAG-01: User sovereignty and explicit approval state machine.
- INV-TAG-02 / SC-02: Component ownership sovereignty protection.
- INV-TAG-03 / SC-03: Universal 'scan_proves_safe = False' invariant.
- INV-TAG-04 / SC-04: Non-surveillance privacy boundary validation.
- INV-TAG-05 / SC-01: Zero ambient shell authority (pure Python / parameterized SQL).
- INV-TAG-06: Structured workflow context modeling and criticality.
- INV-TAG-07: Verifiable audit trail and attribution.
- INV-TAG-08: Relational integrity with cascade support.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
import hashlib
import json
import os
from pathlib import Path
import sqlite3
from typing import Any, Dict, List, Optional, Set, Tuple

from system_mind.applications.models import ApplicationProfile, ComponentOwnership


class TagApprovalState(str, Enum):
    """Lifecycle and confirmation state for application tags and bindings."""

    USER_CREATED = "USER_CREATED"
    USER_APPROVED = "USER_APPROVED"
    PROPOSED = "PROPOSED"
    REJECTED = "REJECTED"


class TagDomain(str, Enum):
    """Categorical classification domain for user application tags."""

    ORGANIZATIONAL = "ORGANIZATIONAL"
    ENVIRONMENT = "ENVIRONMENT"
    DATA_SENSITIVITY = "DATA_SENSITIVITY"
    FUNCTIONAL = "FUNCTIONAL"
    MAINTENANCE = "MAINTENANCE"


class WorkflowCriticality(str, Enum):
    """Operational criticality tier of a workflow context."""

    MISSION_CRITICAL = "MISSION_CRITICAL"
    HIGH = "HIGH"
    STANDARD = "STANDARD"
    LOW = "LOW"


class WorkflowStatus(str, Enum):
    """Operational lifecycle state of a workflow context."""

    ACTIVE = "ACTIVE"
    DORMANT = "DORMANT"
    ARCHIVED = "ARCHIVED"


# ---------------------------------------------------------------------------
# Privacy Boundary Validation (SC-04)
# ---------------------------------------------------------------------------

FORBIDDEN_USER_DIRECTORIES: Set[str] = {
    "documents",
    "desktop",
    "downloads",
    ".ssh",
    "pictures",
    "movies",
    "music",
}

FORBIDDEN_DOCUMENT_EXTENSIONS: Set[str] = {
    ".docx",
    ".doc",
    ".xlsx",
    ".xls",
    ".pptx",
    ".ppt",
    ".pdf",
    ".pages",
    ".numbers",
    ".key",
    ".txt",
    ".rtf",
    ".md",
    ".csv",
}


def validate_privacy_boundary(path_str: str) -> bool:
    """Validate that path does not invade user privacy folders or inspect personal documents.

    Enforces SC-04 / INV-TAG-04.
    Raises ValueError if path violates the non-surveillance boundary.
    """
    if not path_str:
        return True

    norm = os.path.normpath(path_str).lower()
    home = os.path.expanduser("~").lower()

    # Check for forbidden document extensions
    _, ext = os.path.splitext(norm)
    if ext in FORBIDDEN_DOCUMENT_EXTENSIONS:
        raise ValueError(
            f"SC-04 Privacy Boundary Violation: Cannot inspect user document format '{ext}' in path: {path_str}"
        )

    # Check for forbidden user directories
    if norm.startswith(home):
        rel = os.path.relpath(norm, home)
        parts = rel.split(os.sep)
        if parts and parts[0] in FORBIDDEN_USER_DIRECTORIES:
            raise ValueError(
                f"SC-04 Privacy Boundary Violation: Inspection of personal folder '{parts[0]}' "
                f"is strictly prohibited: {path_str}"
            )

    return True


# ---------------------------------------------------------------------------
# Data Models
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class ApplicationUserTag:
    """User-approved or proposed semantic tag for an application."""

    tag_id: str
    profile_urn: str
    app_id: str
    tag_name: str
    tag_domain: TagDomain
    approval_state: TagApprovalState
    actor: str
    justification: str = ""
    is_user_managed_protected: bool = True  # SC-02
    is_autonomous_mutation_allowed: bool = False  # SC-02
    scan_proves_safe: bool = False  # SC-03
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    approved_at: Optional[str] = None
    provenance_source: str = "system_mind:workflow_context"

    def __post_init__(self) -> None:
        if self.scan_proves_safe:
            raise ValueError("SC-03 Invariant Violation: scan_proves_safe must always be False")
        if self.is_autonomous_mutation_allowed:
            raise ValueError("SC-02 Invariant Violation: is_autonomous_mutation_allowed must always be False")
        norm_tag = self.tag_name.strip().lower()
        if norm_tag in ("safe", "verified_safe", "trusted_clean", "malware_free"):
            raise ValueError(f"SC-03 Invariant Violation: Tag name '{self.tag_name}' claiming safety is strictly prohibited.")

    @property
    def is_active(self) -> bool:
        """Tag is active for policy and operational contexts only if user-created or user-approved."""
        return self.approval_state in (TagApprovalState.USER_CREATED, TagApprovalState.USER_APPROVED)

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary representation."""
        return {
            "tag_id": self.tag_id,
            "profile_urn": self.profile_urn,
            "app_id": self.app_id,
            "tag_name": self.tag_name,
            "tag_domain": self.tag_domain.value,
            "approval_state": self.approval_state.value,
            "actor": self.actor,
            "justification": self.justification,
            "is_user_managed_protected": self.is_user_managed_protected,
            "is_autonomous_mutation_allowed": False,
            "scan_proves_safe": False,
            "created_at": self.created_at,
            "approved_at": self.approved_at,
            "provenance_source": self.provenance_source,
            "is_active": self.is_active,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> ApplicationUserTag:
        """Construct from dictionary."""
        return cls(
            tag_id=str(data["tag_id"]),
            profile_urn=str(data["profile_urn"]),
            app_id=str(data["app_id"]),
            tag_name=str(data["tag_name"]),
            tag_domain=TagDomain(data["tag_domain"]),
            approval_state=TagApprovalState(data["approval_state"]),
            actor=str(data["actor"]),
            justification=str(data.get("justification", "")),
            is_user_managed_protected=bool(data.get("is_user_managed_protected", True)),
            is_autonomous_mutation_allowed=False,
            scan_proves_safe=False,
            created_at=str(data["created_at"]),
            approved_at=data.get("approved_at"),
            provenance_source=str(data.get("provenance_source", "system_mind:workflow_context")),
        )

    def to_db_row(self) -> Tuple[Any, ...]:
        """Convert to tuple for SQLite insertion into application_user_tags."""
        return (
            self.tag_id,
            self.profile_urn,
            self.app_id,
            self.tag_name,
            self.tag_domain.value,
            self.approval_state.value,
            self.actor,
            self.justification,
            1 if self.is_user_managed_protected else 0,
            0,  # is_autonomous_mutation_allowed
            0,  # scan_proves_safe
            self.created_at,
            self.approved_at,
            self.provenance_source,
        )


@dataclass(frozen=True)
class ApplicationWorkflowContext:
    """Operational workflow domain coordinating related applications."""

    workflow_id: str
    workflow_name: str
    description: str = ""
    criticality: WorkflowCriticality = WorkflowCriticality.STANDARD
    status: WorkflowStatus = WorkflowStatus.ACTIVE
    owner: str = "user"
    is_user_managed_protected: bool = True
    is_autonomous_mutation_allowed: bool = False
    scan_proves_safe: bool = False
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    updated_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    provenance_source: str = "system_mind:workflow_context"

    def __post_init__(self) -> None:
        if self.scan_proves_safe:
            raise ValueError("SC-03 Invariant Violation: scan_proves_safe must always be False")
        if self.is_autonomous_mutation_allowed:
            raise ValueError("SC-02 Invariant Violation: is_autonomous_mutation_allowed must always be False")

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary representation."""
        return {
            "workflow_id": self.workflow_id,
            "workflow_name": self.workflow_name,
            "description": self.description,
            "criticality": self.criticality.value,
            "status": self.status.value,
            "owner": self.owner,
            "is_user_managed_protected": self.is_user_managed_protected,
            "is_autonomous_mutation_allowed": False,
            "scan_proves_safe": False,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "provenance_source": self.provenance_source,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> ApplicationWorkflowContext:
        """Construct from dictionary."""
        return cls(
            workflow_id=str(data["workflow_id"]),
            workflow_name=str(data["workflow_name"]),
            description=str(data.get("description", "")),
            criticality=WorkflowCriticality(data.get("criticality", WorkflowCriticality.STANDARD.value)),
            status=WorkflowStatus(data.get("status", WorkflowStatus.ACTIVE.value)),
            owner=str(data.get("owner", "user")),
            is_user_managed_protected=bool(data.get("is_user_managed_protected", True)),
            is_autonomous_mutation_allowed=False,
            scan_proves_safe=False,
            created_at=str(data["created_at"]),
            updated_at=str(data["updated_at"]),
            provenance_source=str(data.get("provenance_source", "system_mind:workflow_context")),
        )

    def to_db_row(self) -> Tuple[Any, ...]:
        """Convert to tuple for SQLite insertion into application_workflow_contexts."""
        return (
            self.workflow_id,
            self.workflow_name,
            self.description,
            self.criticality.value,
            self.status.value,
            self.owner,
            1 if self.is_user_managed_protected else 0,
            0,  # is_autonomous_mutation_allowed
            0,  # scan_proves_safe
            self.created_at,
            self.updated_at,
            self.provenance_source,
        )


@dataclass(frozen=True)
class ApplicationWorkflowBinding:
    """Binding linking an application profile to a workflow context."""

    binding_id: str
    workflow_id: str
    profile_urn: str
    app_id: str
    role_in_workflow: str = "PRIMARY"
    approval_state: TagApprovalState = TagApprovalState.USER_APPROVED
    actor: str = "user"
    is_user_managed_protected: bool = True
    is_autonomous_mutation_allowed: bool = False
    scan_proves_safe: bool = False
    bound_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    provenance_source: str = "system_mind:workflow_context"

    def __post_init__(self) -> None:
        if self.scan_proves_safe:
            raise ValueError("SC-03 Invariant Violation: scan_proves_safe must always be False")
        if self.is_autonomous_mutation_allowed:
            raise ValueError("SC-02 Invariant Violation: is_autonomous_mutation_allowed must always be False")

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary representation."""
        return {
            "binding_id": self.binding_id,
            "workflow_id": self.workflow_id,
            "profile_urn": self.profile_urn,
            "app_id": self.app_id,
            "role_in_workflow": self.role_in_workflow,
            "approval_state": self.approval_state.value,
            "actor": self.actor,
            "is_user_managed_protected": self.is_user_managed_protected,
            "is_autonomous_mutation_allowed": False,
            "scan_proves_safe": False,
            "bound_at": self.bound_at,
            "provenance_source": self.provenance_source,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> ApplicationWorkflowBinding:
        """Construct from dictionary."""
        return cls(
            binding_id=str(data["binding_id"]),
            workflow_id=str(data["workflow_id"]),
            profile_urn=str(data["profile_urn"]),
            app_id=str(data["app_id"]),
            role_in_workflow=str(data.get("role_in_workflow", "PRIMARY")),
            approval_state=TagApprovalState(data.get("approval_state", TagApprovalState.USER_APPROVED.value)),
            actor=str(data.get("actor", "user")),
            is_user_managed_protected=bool(data.get("is_user_managed_protected", True)),
            is_autonomous_mutation_allowed=False,
            scan_proves_safe=False,
            bound_at=str(data["bound_at"]),
            provenance_source=str(data.get("provenance_source", "system_mind:workflow_context")),
        )

    def to_db_row(self) -> Tuple[Any, ...]:
        """Convert to tuple for SQLite insertion into application_workflow_bindings."""
        return (
            self.binding_id,
            self.workflow_id,
            self.profile_urn,
            self.app_id,
            self.role_in_workflow,
            self.approval_state.value,
            self.actor,
            1 if self.is_user_managed_protected else 0,
            0,  # is_autonomous_mutation_allowed
            0,  # scan_proves_safe
            self.bound_at,
            self.provenance_source,
        )


# ---------------------------------------------------------------------------
# Tag & Workflow Context Manager Engine
# ---------------------------------------------------------------------------

class ApplicationTagWorkflowManager:
    """Manages user-approved application tags and workflow context bindings."""

    def __init__(self, db_conn: Optional[sqlite3.Connection] = None) -> None:
        self.conn = db_conn

    @staticmethod
    def _make_tag_id(profile_urn: str, tag_name: str) -> str:
        """Create deterministic unique tag ID."""
        raw = f"{profile_urn}:{tag_name.lower().strip()}"
        digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]
        return f"tag_{digest}"

    @staticmethod
    def _make_workflow_id(workflow_name: str) -> str:
        """Create deterministic workflow ID."""
        digest = hashlib.sha256(workflow_name.lower().strip().encode("utf-8")).hexdigest()[:16]
        return f"wf_{digest}"

    @staticmethod
    def _make_binding_id(workflow_id: str, profile_urn: str) -> str:
        """Create deterministic binding ID."""
        raw = f"{workflow_id}:{profile_urn}"
        digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]
        return f"bind_{digest}"

    def evaluate_tag_protection(self, profile: ApplicationProfile) -> Dict[str, Any]:
        """Evaluate SC-02 component ownership protection for application tags and workflow bindings."""
        is_user = profile.ownership in (ComponentOwnership.USER_MANAGED, ComponentOwnership.VENDOR_MANAGED)
        return {
            "profile_urn": profile.profile_urn,
            "app_id": profile.app_id,
            "ownership": profile.ownership.value,
            "is_user_managed_protected": is_user,
            "is_autonomous_mutation_allowed": False,  # Mandatory False (SC-02)
            "sovereignty_verdict": "PROTECTED_USER_SOVEREIGNTY" if is_user else "SYSTEM_CONTROLLED",
            "enforcement": "Autonomous tag or workflow forcing/deletion is strictly barred by policy SC-02",
        }

    # -----------------------------------------------------------------------
    # Tag Operations
    # -----------------------------------------------------------------------

    def create_user_tag(
        self,
        profile_urn: str,
        app_id: str,
        tag_name: str,
        tag_domain: TagDomain = TagDomain.ORGANIZATIONAL,
        actor: str = "user",
        justification: str = "User defined tag",
        conn: Optional[sqlite3.Connection] = None,
    ) -> ApplicationUserTag:
        """Create an active tag directly created by the human user."""
        now = datetime.now(timezone.utc).isoformat()
        tag = ApplicationUserTag(
            tag_id=self._make_tag_id(profile_urn, tag_name),
            profile_urn=profile_urn,
            app_id=app_id,
            tag_name=tag_name.strip(),
            tag_domain=tag_domain,
            approval_state=TagApprovalState.USER_CREATED,
            actor=actor,
            justification=justification,
            is_user_managed_protected=True,
            is_autonomous_mutation_allowed=False,
            scan_proves_safe=False,
            created_at=now,
            approved_at=now,
        )
        c = conn or self.conn
        if c:
            self.save_tag(tag, conn=c)
        return tag

    def propose_tag(
        self,
        profile_urn: str,
        app_id: str,
        tag_name: str,
        tag_domain: TagDomain = TagDomain.FUNCTIONAL,
        actor: str = "agent_proposal",
        justification: str = "Heuristic proposal awaiting user approval",
        conn: Optional[sqlite3.Connection] = None,
    ) -> ApplicationUserTag:
        """Submit a tag proposal awaiting human approval."""
        now = datetime.now(timezone.utc).isoformat()
        tag = ApplicationUserTag(
            tag_id=self._make_tag_id(profile_urn, tag_name),
            profile_urn=profile_urn,
            app_id=app_id,
            tag_name=tag_name.strip(),
            tag_domain=tag_domain,
            approval_state=TagApprovalState.PROPOSED,
            actor=actor,
            justification=justification,
            is_user_managed_protected=True,
            is_autonomous_mutation_allowed=False,
            scan_proves_safe=False,
            created_at=now,
            approved_at=None,
        )
        c = conn or self.conn
        if c:
            self.save_tag(tag, conn=c)
        return tag

    def approve_tag(
        self,
        profile_urn: str,
        tag_name: str,
        actor: str = "user",
        conn: Optional[sqlite3.Connection] = None,
    ) -> Optional[ApplicationUserTag]:
        """Approve a previously proposed tag, activating it for policy and workflow contexts."""
        c = conn or self.conn
        if not c:
            raise ValueError("Database connection required to approve tag")

        now = datetime.now(timezone.utc).isoformat()
        with c:
            cur = c.execute(
                """
                UPDATE application_user_tags
                SET approval_state = 'USER_APPROVED',
                    approved_at = ?,
                    actor = ?
                WHERE profile_urn = ? AND tag_name = ?
                RETURNING *
                """,
                (now, actor, profile_urn, tag_name.strip()),
            )
            row = cur.fetchone()
            if not row:
                return None
            return self._row_to_tag(row)

    def reject_tag(
        self,
        profile_urn: str,
        tag_name: str,
        actor: str = "user",
        conn: Optional[sqlite3.Connection] = None,
    ) -> Optional[ApplicationUserTag]:
        """Reject a proposed tag."""
        c = conn or self.conn
        if not c:
            raise ValueError("Database connection required to reject tag")

        with c:
            cur = c.execute(
                """
                UPDATE application_user_tags
                SET approval_state = 'REJECTED',
                    actor = ?
                WHERE profile_urn = ? AND tag_name = ?
                RETURNING *
                """,
                (actor, profile_urn, tag_name.strip()),
            )
            row = cur.fetchone()
            if not row:
                return None
            return self._row_to_tag(row)

    def delete_tag(
        self,
        profile_urn: str,
        tag_name: str,
        actor: str = "user",
        conn: Optional[sqlite3.Connection] = None,
    ) -> bool:
        """Delete an application tag."""
        c = conn or self.conn
        if not c:
            raise ValueError("Database connection required to delete tag")

        with c:
            cur = c.execute(
                "DELETE FROM application_user_tags WHERE profile_urn = ? AND tag_name = ?",
                (profile_urn, tag_name.strip()),
            )
            return cur.rowcount > 0

    def get_tags_for_profile(
        self,
        profile_urn: str,
        only_active: bool = False,
        conn: Optional[sqlite3.Connection] = None,
    ) -> List[ApplicationUserTag]:
        """Retrieve tags for an application profile."""
        c = conn or self.conn
        if not c:
            return []

        if only_active:
            cur = c.execute(
                """
                SELECT * FROM application_user_tags
                WHERE profile_urn = ? AND approval_state IN ('USER_CREATED', 'USER_APPROVED')
                ORDER BY created_at ASC
                """,
                (profile_urn,),
            )
        else:
            cur = c.execute(
                "SELECT * FROM application_user_tags WHERE profile_urn = ? ORDER BY created_at ASC",
                (profile_urn,),
            )

        return [self._row_to_tag(r) for r in cur.fetchall()]

    def save_tag(self, tag: ApplicationUserTag, conn: Optional[sqlite3.Connection] = None) -> None:
        """Persist or update an application user tag in SQLite."""
        c = conn or self.conn
        if not c:
            return

        with c:
            c.execute(
                """
                INSERT INTO application_user_tags (
                    tag_id, profile_urn, app_id, tag_name, tag_domain,
                    approval_state, actor, justification, is_user_managed_protected,
                    is_autonomous_mutation_allowed, scan_proves_safe, created_at,
                    approved_at, provenance_source
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(profile_urn, tag_name) DO UPDATE SET
                    tag_domain = excluded.tag_domain,
                    approval_state = excluded.approval_state,
                    actor = excluded.actor,
                    justification = excluded.justification,
                    approved_at = excluded.approved_at,
                    provenance_source = excluded.provenance_source
                """,
                tag.to_db_row(),
            )

    # -----------------------------------------------------------------------
    # Workflow Operations
    # -----------------------------------------------------------------------

    def create_workflow(
        self,
        workflow_name: str,
        description: str = "",
        criticality: WorkflowCriticality = WorkflowCriticality.STANDARD,
        owner: str = "user",
        conn: Optional[sqlite3.Connection] = None,
    ) -> ApplicationWorkflowContext:
        """Create an operational workflow context."""
        now = datetime.now(timezone.utc).isoformat()
        wf = ApplicationWorkflowContext(
            workflow_id=self._make_workflow_id(workflow_name),
            workflow_name=workflow_name.strip(),
            description=description,
            criticality=criticality,
            status=WorkflowStatus.ACTIVE,
            owner=owner,
            is_user_managed_protected=True,
            is_autonomous_mutation_allowed=False,
            scan_proves_safe=False,
            created_at=now,
            updated_at=now,
        )
        c = conn or self.conn
        if c:
            self.save_workflow(wf, conn=c)
        return wf

    def get_workflow(
        self,
        workflow_id: str,
        conn: Optional[sqlite3.Connection] = None,
    ) -> Optional[ApplicationWorkflowContext]:
        """Fetch a workflow context by ID or Name."""
        c = conn or self.conn
        if not c:
            return None

        cur = c.execute(
            "SELECT * FROM application_workflow_contexts WHERE workflow_id = ? OR workflow_name = ?",
            (workflow_id, workflow_id),
        )
        row = cur.fetchone()
        if not row:
            return None
        return self._row_to_workflow(row)

    def list_workflows(
        self,
        status: Optional[WorkflowStatus] = None,
        conn: Optional[sqlite3.Connection] = None,
    ) -> List[ApplicationWorkflowContext]:
        """List all workflow contexts."""
        c = conn or self.conn
        if not c:
            return []

        if status:
            cur = c.execute(
                "SELECT * FROM application_workflow_contexts WHERE status = ? ORDER BY workflow_name ASC",
                (status.value,),
            )
        else:
            cur = c.execute("SELECT * FROM application_workflow_contexts ORDER BY workflow_name ASC")

        return [self._row_to_workflow(r) for r in cur.fetchall()]

    def save_workflow(
        self,
        workflow: ApplicationWorkflowContext,
        conn: Optional[sqlite3.Connection] = None,
    ) -> None:
        """Persist or update workflow context in SQLite."""
        c = conn or self.conn
        if not c:
            return

        with c:
            c.execute(
                """
                INSERT INTO application_workflow_contexts (
                    workflow_id, workflow_name, description, criticality,
                    status, owner, is_user_managed_protected,
                    is_autonomous_mutation_allowed, scan_proves_safe,
                    created_at, updated_at, provenance_source
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(workflow_id) DO UPDATE SET
                    description = excluded.description,
                    criticality = excluded.criticality,
                    status = excluded.status,
                    updated_at = excluded.updated_at
                """,
                workflow.to_db_row(),
            )

    def bind_application_to_workflow(
        self,
        workflow_id: str,
        profile_urn: str,
        app_id: str,
        role_in_workflow: str = "PRIMARY",
        actor: str = "user",
        approval_state: TagApprovalState = TagApprovalState.USER_APPROVED,
        conn: Optional[sqlite3.Connection] = None,
    ) -> ApplicationWorkflowBinding:
        """Bind an application profile to a workflow context."""
        now = datetime.now(timezone.utc).isoformat()
        binding = ApplicationWorkflowBinding(
            binding_id=self._make_binding_id(workflow_id, profile_urn),
            workflow_id=workflow_id,
            profile_urn=profile_urn,
            app_id=app_id,
            role_in_workflow=role_in_workflow,
            approval_state=approval_state,
            actor=actor,
            is_user_managed_protected=True,
            is_autonomous_mutation_allowed=False,
            scan_proves_safe=False,
            bound_at=now,
        )
        c = conn or self.conn
        if c:
            self.save_binding(binding, conn=c)
        return binding

    def save_binding(
        self,
        binding: ApplicationWorkflowBinding,
        conn: Optional[sqlite3.Connection] = None,
    ) -> None:
        """Persist workflow binding in SQLite."""
        c = conn or self.conn
        if not c:
            return

        with c:
            c.execute(
                """
                INSERT INTO application_workflow_bindings (
                    binding_id, workflow_id, profile_urn, app_id,
                    role_in_workflow, approval_state, actor,
                    is_user_managed_protected, is_autonomous_mutation_allowed,
                    scan_proves_safe, bound_at, provenance_source
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(workflow_id, profile_urn) DO UPDATE SET
                    role_in_workflow = excluded.role_in_workflow,
                    approval_state = excluded.approval_state,
                    actor = excluded.actor
                """,
                binding.to_db_row(),
            )

    def get_workflow_bindings(
        self,
        workflow_id: Optional[str] = None,
        profile_urn: Optional[str] = None,
        conn: Optional[sqlite3.Connection] = None,
    ) -> List[ApplicationWorkflowBinding]:
        """Fetch bindings filtered by workflow_id or profile_urn."""
        c = conn or self.conn
        if not c:
            return []

        if workflow_id and profile_urn:
            cur = c.execute(
                "SELECT * FROM application_workflow_bindings WHERE workflow_id = ? AND profile_urn = ?",
                (workflow_id, profile_urn),
            )
        elif workflow_id:
            cur = c.execute(
                "SELECT * FROM application_workflow_bindings WHERE workflow_id = ? ORDER BY bound_at ASC",
                (workflow_id,),
            )
        elif profile_urn:
            cur = c.execute(
                "SELECT * FROM application_workflow_bindings WHERE profile_urn = ? ORDER BY bound_at ASC",
                (profile_urn,),
            )
        else:
            cur = c.execute("SELECT * FROM application_workflow_bindings ORDER BY bound_at ASC")

        return [self._row_to_binding(r) for r in cur.fetchall()]

    def get_workflow_summary(
        self,
        profile_urn: str,
        conn: Optional[sqlite3.Connection] = None,
    ) -> Optional[Dict[str, Any]]:
        """Fetch aggregated workflow and tag summary from v_application_workflow_summary."""
        c = conn or self.conn
        if not c:
            return None

        cur = c.execute(
            "SELECT * FROM v_application_workflow_summary WHERE profile_urn = ?",
            (profile_urn,),
        )
        row = cur.fetchone()
        if not row:
            return None

        active_tags_raw = row["active_tag_names"] or ""
        tag_list = [t for t in active_tags_raw.split(",") if t]

        return {
            "profile_urn": row["profile_urn"],
            "app_id": row["app_id"],
            "display_name": row["display_name"],
            "ownership": row["ownership"],
            "total_tags_count": int(row["total_tags_count"] or 0),
            "active_tags_count": int(row["active_tags_count"] or 0),
            "proposed_tags_count": int(row["proposed_tags_count"] or 0),
            "total_workflows_count": int(row["total_workflows_count"] or 0),
            "active_tags": tag_list,
            "scan_proves_safe": False,
        }

    # -----------------------------------------------------------------------
    # Row Helpers
    # -----------------------------------------------------------------------

    @staticmethod
    def _row_to_tag(row: sqlite3.Row) -> ApplicationUserTag:
        return ApplicationUserTag(
            tag_id=row["tag_id"],
            profile_urn=row["profile_urn"],
            app_id=row["app_id"],
            tag_name=row["tag_name"],
            tag_domain=TagDomain(row["tag_domain"]),
            approval_state=TagApprovalState(row["approval_state"]),
            actor=row["actor"],
            justification=row["justification"],
            is_user_managed_protected=bool(row["is_user_managed_protected"]),
            is_autonomous_mutation_allowed=False,
            scan_proves_safe=False,
            created_at=row["created_at"],
            approved_at=row["approved_at"],
            provenance_source=row["provenance_source"],
        )

    @staticmethod
    def _row_to_workflow(row: sqlite3.Row) -> ApplicationWorkflowContext:
        return ApplicationWorkflowContext(
            workflow_id=row["workflow_id"],
            workflow_name=row["workflow_name"],
            description=row["description"],
            criticality=WorkflowCriticality(row["criticality"]),
            status=WorkflowStatus(row["status"]),
            owner=row["owner"],
            is_user_managed_protected=bool(row["is_user_managed_protected"]),
            is_autonomous_mutation_allowed=False,
            scan_proves_safe=False,
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            provenance_source=row["provenance_source"],
        )

    @staticmethod
    def _row_to_binding(row: sqlite3.Row) -> ApplicationWorkflowBinding:
        return ApplicationWorkflowBinding(
            binding_id=row["binding_id"],
            workflow_id=row["workflow_id"],
            profile_urn=row["profile_urn"],
            app_id=row["app_id"],
            role_in_workflow=row["role_in_workflow"],
            approval_state=TagApprovalState(row["approval_state"]),
            actor=row["actor"],
            is_user_managed_protected=bool(row["is_user_managed_protected"]),
            is_autonomous_mutation_allowed=False,
            scan_proves_safe=False,
            bound_at=row["bound_at"],
            provenance_source=row["provenance_source"],
        )

    # -----------------------------------------------------------------------
    # Mock Data Generation
    # -----------------------------------------------------------------------

    @classmethod
    def generate_mock_tags_and_workflows(cls) -> Dict[str, Any]:
        """Generate canonical test tags, workflows, and bindings for offline verification."""
        mgr = cls()
        now = datetime.now(timezone.utc).isoformat()

        # Workflows
        wf_dev = ApplicationWorkflowContext(
            workflow_id=mgr._make_workflow_id("Backend Development"),
            workflow_name="Backend Development",
            description="Core software development, compilation, and testing workflow",
            criticality=WorkflowCriticality.MISSION_CRITICAL,
            status=WorkflowStatus.ACTIVE,
        )
        wf_collab = ApplicationWorkflowContext(
            workflow_id=mgr._make_workflow_id("Team Collaboration"),
            workflow_name="Team Collaboration",
            description="Asynchronous and synchronous team communication",
            criticality=WorkflowCriticality.HIGH,
            status=WorkflowStatus.ACTIVE,
        )

        # Tags
        tags = [
            ApplicationUserTag(
                tag_id=mgr._make_tag_id("urn:system_mind:app:default:com.microsoft.VSCode", "work"),
                profile_urn="urn:system_mind:app:default:com.microsoft.VSCode",
                app_id="com.microsoft.VSCode",
                tag_name="work",
                tag_domain=TagDomain.ORGANIZATIONAL,
                approval_state=TagApprovalState.USER_CREATED,
                actor="user",
                justification="Primary development editor for work projects",
                created_at=now,
                approved_at=now,
            ),
            ApplicationUserTag(
                tag_id=mgr._make_tag_id("urn:system_mind:app:default:com.microsoft.VSCode", "code-editor"),
                profile_urn="urn:system_mind:app:default:com.microsoft.VSCode",
                app_id="com.microsoft.VSCode",
                tag_name="code-editor",
                tag_domain=TagDomain.FUNCTIONAL,
                approval_state=TagApprovalState.USER_APPROVED,
                actor="agent_proposal",
                justification="Heuristic proposal approved by user",
                created_at=now,
                approved_at=now,
            ),
            ApplicationUserTag(
                tag_id=mgr._make_tag_id("urn:system_mind:app:default:com.google.Chrome", "browser-dev"),
                profile_urn="urn:system_mind:app:default:com.google.Chrome",
                app_id="com.google.Chrome",
                tag_name="browser-dev",
                tag_domain=TagDomain.ENVIRONMENT,
                approval_state=TagApprovalState.PROPOSED,
                actor="agent_proposal",
                justification="Proposed based on observed devtools usage",
                created_at=now,
                approved_at=None,
            ),
            ApplicationUserTag(
                tag_id=mgr._make_tag_id("urn:system_mind:app:default:com.tinyspeck.slackmacgap", "communication"),
                profile_urn="urn:system_mind:app:default:com.tinyspeck.slackmacgap",
                app_id="com.tinyspeck.slackmacgap",
                tag_name="communication",
                tag_domain=TagDomain.ORGANIZATIONAL,
                approval_state=TagApprovalState.USER_CREATED,
                actor="user",
                justification="Company collaboration channel",
                created_at=now,
                approved_at=now,
            ),
        ]

        # Bindings
        bindings = [
            ApplicationWorkflowBinding(
                binding_id=mgr._make_binding_id(wf_dev.workflow_id, "urn:system_mind:app:default:com.microsoft.VSCode"),
                workflow_id=wf_dev.workflow_id,
                profile_urn="urn:system_mind:app:default:com.microsoft.VSCode",
                app_id="com.microsoft.VSCode",
                role_in_workflow="PRIMARY_IDE",
                approval_state=TagApprovalState.USER_APPROVED,
                bound_at=now,
            ),
            ApplicationWorkflowBinding(
                binding_id=mgr._make_binding_id(wf_collab.workflow_id, "urn:system_mind:app:default:com.tinyspeck.slackmacgap"),
                workflow_id=wf_collab.workflow_id,
                profile_urn="urn:system_mind:app:default:com.tinyspeck.slackmacgap",
                app_id="com.tinyspeck.slackmacgap",
                role_in_workflow="PRIMARY_CHAT",
                approval_state=TagApprovalState.USER_APPROVED,
                bound_at=now,
            ),
        ]

        return {
            "workflows": [wf_dev, wf_collab],
            "tags": tags,
            "bindings": bindings,
        }
