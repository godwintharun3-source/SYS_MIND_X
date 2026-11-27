"""Enforces user application exclusion rules to protect user workflows and developer setups."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

from system_mind.applications.classifier import ApplicationOwnershipClassifier
from system_mind.applications.models import (
    ApplicationProfile,
    ApplicationType,
    ExclusionVerdict,
)
from system_mind.core.types import ActionContract, ComponentOwnership


@dataclass(frozen=True)
class OwnershipExclusionAuditSummary:
    """Consolidated batch evaluation report for ownership & exclusion posture."""

    total_profiles: int
    excluded_count: int
    system_eligible_count: int
    user_managed_count: int
    vendor_managed_count: int
    system_managed_count: int
    verdicts: Tuple[ExclusionVerdict, ...] = field(default_factory=tuple)
    scan_proves_safe: bool = False  # Charter Invariant SC-03: Scan != Safe

    def __post_init__(self) -> None:
        if self.scan_proves_safe is not False:
            raise ValueError("Charter Invariant Violation (SC-03): scan_proves_safe must be False.")

    def to_dict(self) -> Dict[str, Any]:
        return {
            "total_profiles": self.total_profiles,
            "excluded_count": self.excluded_count,
            "system_eligible_count": self.system_eligible_count,
            "user_managed_count": self.user_managed_count,
            "vendor_managed_count": self.vendor_managed_count,
            "system_managed_count": self.system_managed_count,
            "verdicts": [
                {
                    "target_path_or_id": v.target_path_or_id,
                    "is_excluded": v.is_excluded,
                    "ownership": v.ownership.value,
                    "reason": v.reason,
                    "matching_rule": v.matching_rule,
                    "override_permitted": v.override_permitted,
                }
                for v in self.verdicts
            ],
            "scan_proves_safe": self.scan_proves_safe,
        }


class UserAppExclusionEnforcer:
    """Enforces deterministic exclusion of user-managed and vendor-managed applications."""

    EXCLUSION_RULES = {
        "EXCL-RULE-01": "USER_MANAGED ownership exclusion: All USER_MANAGED components are excluded from autonomous updates.",
        "EXCL-RULE-02": "Application bundle exclusion: Third-party GUI applications are excluded from autonomous OS updates.",
        "EXCL-RULE-03": "Project dependency exclusion: Local virtualenvs, node_modules, and build targets are excluded.",
        "EXCL-RULE-04": "Configuration and dotfile exclusion: User dotfiles and toolchain configs are excluded from modification.",
        "EXCL-RULE-05": "Browser and IDE exclusion: Interactive browsers and development environments cannot be mutated autonomously.",
        "EXCL-RULE-06": "VENDOR_MANAGED exclusion: Vendor-managed suites must update only via vendor-managed channels.",
        "EXCL-RULE-07": "Spoofed or explicitly excluded safeguard: Claims of SYSTEM_MANAGED outside OS core roots or with explicit exclusion flag fail safe to excluded.",
    }

    @classmethod
    def evaluate_profile(cls, profile: ApplicationProfile) -> ExclusionVerdict:
        """Evaluate an ApplicationProfile against ownership and exclusion rules."""
        # Rule 3: Project Dependency
        if profile.app_type == ApplicationType.PROJECT_DEPENDENCY:
            return ExclusionVerdict(
                target_path_or_id=profile.app_id,
                is_excluded=True,
                ownership=profile.ownership,
                reason="Project dependencies and virtual environments are strictly isolated from system updates.",
                matching_rule="EXCL-RULE-03",
                override_permitted=False,
            )

        # Rule 4: Config / Dotfile / Local Dev Toolchain
        norm_path = ApplicationOwnershipClassifier.normalize_path(profile.install_path or "")
        if any(cf in norm_path for cf in ApplicationOwnershipClassifier.DEVELOPER_CONFIG_PATTERNS):
            return ExclusionVerdict(
                target_path_or_id=profile.app_id,
                is_excluded=True,
                ownership=profile.ownership,
                reason="User configuration files, dotfiles, and developer toolchains are protected from automated alteration.",
                matching_rule="EXCL-RULE-04",
                override_permitted=False,
            )

        # Rule 6: VENDOR_MANAGED components are also excluded from autonomous OS updates (SC-02)
        if profile.ownership == ComponentOwnership.VENDOR_MANAGED:
            return ExclusionVerdict(
                target_path_or_id=profile.app_id,
                is_excluded=True,
                ownership=profile.ownership,
                reason=(
                    f"Application '{profile.display_name}' is VENDOR_MANAGED and excluded from autonomous OS updates."
                ),
                matching_rule="EXCL-RULE-06",
                override_permitted=True,
            )

        # Rule 1 & 2: User Desktop App / USER_MANAGED
        if profile.ownership == ComponentOwnership.USER_MANAGED:
            return ExclusionVerdict(
                target_path_or_id=profile.app_id,
                is_excluded=True,
                ownership=profile.ownership,
                reason=f"Application '{profile.display_name}' is user-managed and excluded from autonomous system maintenance.",
                matching_rule="EXCL-RULE-01",
                override_permitted=True,
            )

        # Rule 7: Defense-in-depth for SYSTEM_MANAGED claims that contradict path or exclusion flag
        if profile.is_excluded_from_autonomous_updates:
            return ExclusionVerdict(
                target_path_or_id=profile.app_id,
                is_excluded=True,
                ownership=profile.ownership,
                reason=(
                    f"Application '{profile.display_name}' carries is_excluded_from_autonomous_updates=True; honoring exclusion."
                ),
                matching_rule="EXCL-RULE-07",
                override_permitted=True,
            )

        install_path = (profile.install_path or "").strip()
        if install_path and (
            install_path.startswith(("/", "~", "\\"))
            or (len(install_path) >= 2 and install_path[1] == ":")
        ):
            path_check = ApplicationOwnershipClassifier.classify_path(install_path)
            if path_check.ownership != ComponentOwnership.SYSTEM_MANAGED:
                return ExclusionVerdict(
                    target_path_or_id=profile.app_id,
                    is_excluded=True,
                    ownership=ComponentOwnership.USER_MANAGED,
                    reason=(
                        f"Application '{profile.display_name}' claims SYSTEM_MANAGED at non-core path '{install_path}'; failing safe to excluded."
                    ),
                    matching_rule="EXCL-RULE-07",
                    override_permitted=False,
                )

        # OS Core (Permitted for governed system maintenance)
        return ExclusionVerdict(
            target_path_or_id=profile.app_id,
            is_excluded=False,
            ownership=profile.ownership,
            reason="Component is part of the authoritative OS core and eligible for system maintenance.",
            matching_rule="SYSTEM_CORE_ELIGIBLE",
            override_permitted=True,
        )

    @classmethod
    def evaluate_path(cls, path: str) -> ExclusionVerdict:
        """Classify a path and evaluate exclusion."""
        profile = ApplicationOwnershipClassifier.classify_path(path)
        return cls.evaluate_profile(profile)

    @classmethod
    def evaluate_profiles_batch(cls, profiles: Sequence[ApplicationProfile]) -> OwnershipExclusionAuditSummary:
        """Evaluate multiple profiles deterministically with aggregate ownership counts."""
        verdicts = tuple(cls.evaluate_profile(p) for p in profiles)
        excluded_count = sum(1 for v in verdicts if v.is_excluded)
        user_count = sum(1 for p in profiles if p.ownership == ComponentOwnership.USER_MANAGED)
        vendor_count = sum(1 for p in profiles if p.ownership == ComponentOwnership.VENDOR_MANAGED)
        system_count = sum(1 for p in profiles if p.ownership == ComponentOwnership.SYSTEM_MANAGED)
        return OwnershipExclusionAuditSummary(
            total_profiles=len(profiles),
            excluded_count=excluded_count,
            system_eligible_count=len(profiles) - excluded_count,
            user_managed_count=user_count,
            vendor_managed_count=vendor_count,
            system_managed_count=system_count,
            verdicts=verdicts,
            scan_proves_safe=False,
        )

    @classmethod
    def evaluate_action_exclusion(cls, action: ActionContract) -> Tuple[bool, Optional[str]]:
        """Validate whether a planned ActionContract obeys the User-App & Vendor Exclusion Model."""
        # 1. Path-based defense-in-depth classification
        path_profile = ApplicationOwnershipClassifier.classify_path(action.target_component)

        # 2. Prevent ownership spoofing (claiming a user-managed path is unprotected SYSTEM_MANAGED)
        if path_profile.ownership == ComponentOwnership.USER_MANAGED and action.target_ownership == ComponentOwnership.SYSTEM_MANAGED:
            return False, (
                f"Component Ownership Spoofing Violation: Target '{action.target_component}' is classified as USER_MANAGED, "
                f"but contract claimed '{action.target_ownership.value}'. Modification is blocked."
            )

        # 3. Autonomous maintenance check on USER_MANAGED and VENDOR_MANAGED components (SC-02)
        is_protected = (
            action.target_ownership in (ComponentOwnership.USER_MANAGED, ComponentOwnership.VENDOR_MANAGED)
            or path_profile.ownership in (ComponentOwnership.USER_MANAGED, ComponentOwnership.VENDOR_MANAGED)
        )

        if is_protected and not action.user_approved:
            effective_tier = (
                path_profile.ownership
                if path_profile.ownership != ComponentOwnership.SYSTEM_MANAGED
                else action.target_ownership
            )
            return False, (
                f"User-App Exclusion Violation: Target '{action.target_component}' is {effective_tier.value} and excluded from autonomous "
                f"system maintenance. Explicit human approval (user_approved=True) is required."
            )

        return True, None
