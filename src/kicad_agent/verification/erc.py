"""Electrical Rule Check verification of backend ERC reports."""

from __future__ import annotations

from typing import Any, Dict, Optional

from ..core.actions import Action
from ..core.results import ActionResult, VerificationResult
from .base import BaseVerifier


class ERCVerifier(BaseVerifier):
    """Interpret ERC violations without substituting DRC or geometry defaults."""

    @property
    def name(self) -> str:
        return "erc"

    def verify(
        self,
        action: Action,
        result: ActionResult,
        expected: Optional[Dict[str, Any]] = None,
    ) -> VerificationResult:
        if not result.success:
            return VerificationResult(
                verifier_name=self.name,
                passed=False,
                message=f"ERC execution failed: {result.error}",
            )

        violations = result.data.get("violations")
        count = result.data.get("violations_count")
        # Connectivity-only fallbacks do not establish that electrical rules
        # were checked. Missing or inconsistent report data must not pass ERC.
        if (
            not isinstance(violations, list)
            or any(not isinstance(item, dict) for item in violations)
            or type(count) is not int
            or count < 0
            or count != len(violations)
        ):
            return VerificationResult.not_verifiable(
                self.name,
                "ERC requires a violations list and a matching non-negative "
                "integer violations_count; electrical-rule evidence is missing or invalid.",
                details=result.data,
            )

        preview = result.data.get("repair_preview", {})
        unresolved = [row for row in preview.get("connections", [])
                      if row.get("status") != "already_connected"]
        footprints = result.data.get("footprint_review", {})
        message = f"ERC reported {count} violation(s)."
        if unresolved:
            message += f" {len(unresolved)} intended connection(s) missing from the source."
        if footprints:
            message += f" Footprints requiring review: {', '.join(sorted(footprints))}."
        return VerificationResult(
            verifier_name=self.name,
            passed=count == 0 and not unresolved and not footprints,
            message=message,
            details=result.data,
            violations=violations,
        )
