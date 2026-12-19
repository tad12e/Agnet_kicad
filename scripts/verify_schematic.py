"""Audit a project, or try declared pin connections in a new review copy."""
import argparse
import json
from pathlib import Path

from kicad_agent.schematic.circuit_intent import PROFILES, infer_sheet
from kicad_agent.schematic.reference_repair import verify_reference

from kicad_agent.schematic.wire_repair import verify_copy


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", help="Root .kicad_sch file")
    intent = parser.add_mutually_exclusive_group()
    intent.add_argument("--reference", help="Trusted same-name schematic revision with intact wiring")
    intent.add_argument("--profile", choices=PROFILES, help="Infer a two-part block's internal connection")
    intent.add_argument("--connect", action="append", default=[], metavar="R1.2=R2.1")
    parser.add_argument("--out", help="New directory for verified changes. Omit to preview.")
    args = parser.parse_args()
    if args.reference:
        report = verify_reference(args.root, args.reference, args.out)
    else:
        connections = infer_sheet(args.profile, Path(args.root)) if args.profile else args.connect
        report = verify_copy(args.root, connections, args.out)
    print(json.dumps(report, indent=2))
    return int(bool(report["remaining"] or report["footprint_review"]
                    or any(item["status"] == "review" for item in report.get("connections", []))))


if __name__ == "__main__":
    raise SystemExit(main())
