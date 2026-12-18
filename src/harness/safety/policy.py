from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

RiskLevel = Literal["read", "write", "exec"]


class SafetyPolicy:
    """Controls workspace path boundaries and tool approval requirements."""

    def __init__(
        self,
        workspace_root: Path,
        auto_approve_read: bool = True,
        auto_approve_write: bool = False,
        auto_approve_exec: bool = False,
        restrict_to_workspace: bool = True,
        excluded_roots: tuple[Path, ...] = (),
    ) -> None:
        self.workspace_root = workspace_root.resolve()
        self.auto_approve_read = auto_approve_read
        self.auto_approve_write = auto_approve_write
        self.auto_approve_exec = auto_approve_exec
        self.restrict_to_workspace = restrict_to_workspace
        self.excluded_roots = excluded_roots

    def resolve_path(self, raw_path: str) -> Path:
        """Resolve a path and enforce workspace containment if enabled."""
        candidate = Path(raw_path)
        resolved = (
            candidate.resolve()
            if candidate.is_absolute()
            else (self.workspace_root / candidate).resolve()
        )
        if self.restrict_to_workspace:
            try:
                resolved.relative_to(self.workspace_root)
            except ValueError as exc:
                raise PermissionError(
                    f"Path '{raw_path}' resolves outside workspace '{self.workspace_root}'"
                ) from exc
        if any(resolved.is_relative_to(root) for root in self.excluded_roots):
            raise PermissionError(f"Path '{raw_path}' is in private GameDevHarness storage")
        return resolved

    def requires_approval(
        self, risk_level: RiskLevel, arguments: dict[str, Any] | None = None
    ) -> bool:
        if risk_level == "read":
            return not self.auto_approve_read
        if risk_level == "write":
            return not self.auto_approve_write
        if risk_level == "exec":
            return not self.auto_approve_exec
        return True
