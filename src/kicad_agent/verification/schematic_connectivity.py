"""Schematic wire-connectivity verification (file or live text).

Checks that every wire/bus segment endpoint lands on a pin tip, a
junction dot, a label anchor, or a fellow wire end (elbows OK, 3+-way
meets without a junction dot and dangling ends are failures).
Unconnected pins remain non-blocking warnings. Unresolved symbol geometry or
missing document text makes verification incomplete, not passed. These checks
establish endpoint geometry only, not full ERC or circuit correctness.
"""

from __future__ import annotations

import os
from typing import Any, Dict, Optional

from ..core.actions import Action
from ..core.results import ActionResult, VerificationResult
from ..schematic.pin_geometry import endpoint_report
from .base import BaseVerifier


class SchematicConnectivityVerifier(BaseVerifier):
    """Verifies schematic wire-endpoint connectivity from document text."""

    @property
    def name(self) -> str:
        return "schematic_connectivity"

    def _load_text(self, expected: Optional[Dict[str, Any]]) -> Optional[str]:
        if not expected:
            return None
        text = expected.get("schematic_text")
        if isinstance(text, str) and text.strip():
            return text
        state = expected.get("state")
        if isinstance(state, dict):
            path = state.get("file", "")
            if path and os.path.exists(path):
                with open(path, "r", encoding="utf-8", errors="ignore") as f:
                    return f.read()
        return None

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
                message="Cannot verify connectivity on failed action",
                details={"error": str(result.error)},
            )

        try:
            text = self._load_text(expected)
        except OSError as e:
            return VerificationResult.not_verifiable(
                self.name,
                f"Cannot read schematic text for endpoint-geometry verification: {e}",
                details={"verification_scope": "endpoint_geometry", "error": str(e)},
            )
        if text is None or not text.strip():
            # Matching wire coordinates alone cannot establish that either
            # endpoint touches a pin, label, junction, or another wire.
            return VerificationResult.not_verifiable(
                self.name,
                "No schematic text available (expected['schematic_text'] "
                "or expected['state']['file']); coordinate snapshots alone "
                "cannot prove connectivity.",
                details={"verification_scope": "endpoint_geometry"},
            )

        try:
            report = endpoint_report(text)
        except ValueError as e:
            return VerificationResult(
                verifier_name=self.name,
                passed=False,
                message=f"Schematic parse failed: {e}",
            )

        errors = report["errors"]
        warnings = report["warnings"]
        stats = report["stats"]
        details = {
            "verification_scope": "endpoint_geometry",
            "errors": errors,
            "warnings": [w["message"] for w in warnings],
            "warning_details": warnings,
            "stats": stats,
        }
        if errors:
            message = "; ".join(e["message"] for e in errors[:5])
            if len(errors) > 5:
                message += f" (+{len(errors) - 5} more)"
            return VerificationResult(
                verifier_name=self.name,
                passed=False,
                message=message,
                details=details,
            )

        if stats["unresolved_libraries"] > 0:
            return VerificationResult.not_verifiable(
                self.name,
                "Endpoint-geometry verification is incomplete: pin geometry "
                "could not be resolved for some symbols. See warning_details "
                "for affected symbols; this is not an ERC result.",
                details=details,
            )

        message = (
            f"Endpoint-geometry checks passed for {stats['wire_segments']} wire segments "
            f"({stats['symbols']} symbols, {stats['junctions']} junctions, "
            f"{stats['labels']} labels); this is not ERC or circuit-intent verification"
        )
        if warnings:
            message += f"; {len(warnings)} warnings"
        return VerificationResult(
            verifier_name=self.name,
            passed=True,
            message=message,
            details=details,
        )
