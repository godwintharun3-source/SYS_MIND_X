"""Classifier for software applications, dependencies, and component ownership."""

from __future__ import annotations

import os
import posixpath
import re
from typing import Optional

from system_mind.applications.models import (
    ApplicationProfile,
    ApplicationType,
    InstallScope,
)
from system_mind.core.types import ComponentOwnership


class ApplicationOwnershipClassifier:
    """Classifies host applications and paths into the tripartite component ownership model."""

    # Explicit immutable OS Core Paths that are SYSTEM_MANAGED.
    # Bare "/system/" is intentionally omitted so writable APFS Data volume mounts
    # ("/system/volumes/data/...") are never misclassified as OS core components.
    SYSTEM_CORE_PREFIXES = (
        "/system/applications/",
        "/system/library/",
        "/system/cryptexes/",
        "/system/volumes/preboot/cryptexes/",
        "/usr/standalone/",
        "c:\\windows\\",
        "c:\\windows\\system32\\",
        "/lib/systemd/",
        "/etc/systemd/",
    )

    # Writable macOS APFS Data volume prefixes that hold user-managed content even under /System
    APFS_WRITABLE_DATA_PREFIXES = (
        "/system/volumes/data/",
        "/system/volumes/vm/",
    )

    # Project Dependency and Environment Patterns (USER_MANAGED)
    PROJECT_DEPENDENCY_PATTERNS = (
        "node_modules",
        ".venv",
        "/venv/",
        "site-packages",
        "/target/debug/",
        "/target/release/",
        "/vendor/bundle/",
        ".gem/ruby",
    )

    # Developer Configuration, Dotfiles, and Local Toolchain Patterns (USER_MANAGED)
    DEVELOPER_CONFIG_PATTERNS = (
        ".zshrc",
        ".bashrc",
        ".bash_profile",
        ".gitconfig",
        "/.ssh/",
        "/.config/",
        "/.aws/",
        "/.cargo/",
        "/.rustup/",
        "/.pyenv/",
        "/.nvm/",
        "/.conda/",
        "/.npm/",
    )

    # User Application Directories
    USER_APP_PREFIXES = (
        "/applications/",
        "~/applications/",
        "/opt/",
        "/usr/local/cellar/",
        "/usr/local/caskroom/",
        "c:\\program files\\",
        "c:\\program files (x86)\\",
        "appdata\\local\\",
        "appdata\\roaming\\",
        "~/.local/share/applications/",
        "~/.local/bin/",
        "/home/",
    )

    @staticmethod
    def normalize_path(path: str) -> str:
        """Normalize slashes and collapse relative segments without granting System trust to Data mounts."""
        raw = path.strip().replace("\\", "/").lower()
        if not raw:
            return ""
        if raw.startswith("~/"):
            tail = posixpath.normpath(raw[2:])
            normalized = "~/" if tail == "." else f"~/{tail.lstrip('/')}"
        elif raw == "~":
            normalized = "~"
        else:
            normalized = posixpath.normpath(raw)
            normalized = re.sub(r"^/+", "/", normalized)
        return normalized

    @classmethod
    def classify_path(cls, path: str) -> ApplicationProfile:
        """Classify a given path or application bundle into an ApplicationProfile."""
        normalized_path = cls.normalize_path(path)

        # 1. Check Project Dependencies (Highest precedence for workspace safety)
        if any(pat in normalized_path for pat in cls.PROJECT_DEPENDENCY_PATTERNS):
            return ApplicationProfile(
                app_id=f"dep:{os.path.basename(path)}",
                display_name=os.path.basename(path) or "Project Dependency",
                app_type=ApplicationType.PROJECT_DEPENDENCY,
                install_scope=InstallScope.PROJECT_LOCAL,
                install_path=path,
                executable_path=path,
                ownership=ComponentOwnership.USER_MANAGED,
                managed_by="project_package_manager",
                is_excluded_from_autonomous_updates=True,
            )

        # 2. Check Developer Dotfiles and Configs
        if any(pat in normalized_path for pat in cls.DEVELOPER_CONFIG_PATTERNS):
            return ApplicationProfile(
                app_id=f"config:{os.path.basename(path)}",
                display_name=os.path.basename(path) or "User Configuration",
                app_type=ApplicationType.DEVELOPER_TOOLCHAIN,
                install_scope=InstallScope.USER_LOCAL,
                install_path=path,
                executable_path=path,
                ownership=ComponentOwnership.USER_MANAGED,
                managed_by="user_customization",
                is_excluded_from_autonomous_updates=True,
            )

        # 3. Check System Core OS Components (must reside on immutable OS volume, never APFS Data volume)
        # Note: /System/Applications/ is OS core, whereas /Applications/ and /System/Volumes/Data/... are user-managed
        if not normalized_path.startswith(cls.APFS_WRITABLE_DATA_PREFIXES) and any(
            normalized_path.startswith(prefix.replace("\\", "/")) for prefix in cls.SYSTEM_CORE_PREFIXES
        ):
            return ApplicationProfile(
                app_id=f"system:{os.path.basename(path)}",
                display_name=os.path.basename(path) or "OS Core Component",
                app_type=ApplicationType.SYSTEM_CORE,
                install_scope=InstallScope.SYSTEM_WIDE,
                install_path=path,
                executable_path=path,
                ownership=ComponentOwnership.SYSTEM_MANAGED,
                managed_by="os_vendor",
                is_excluded_from_autonomous_updates=False,
            )

        # 4. Check User Applications (e.g. /Applications/Google Chrome.app, Slack, VS Code)
        # Invariant 1: Fail-safe default to USER_MANAGED
        app_name = os.path.basename(path.rstrip("/\\")).replace(".app", "").replace(".exe", "")
        is_system_wide = (
            normalized_path.startswith(("/applications/", "/system/volumes/data/applications/"))
            or "program files" in normalized_path
        )
        return ApplicationProfile(
            app_id=f"userapp:{app_name.lower().replace(' ', '_')}",
            display_name=app_name or "User Application",
            app_type=ApplicationType.USER_DESKTOP_APP,
            install_scope=InstallScope.SYSTEM_WIDE if is_system_wide else InstallScope.USER_LOCAL,
            install_path=path,
            executable_path=path,
            ownership=ComponentOwnership.USER_MANAGED,
            managed_by="user_installer",
            is_excluded_from_autonomous_updates=True,
        )
