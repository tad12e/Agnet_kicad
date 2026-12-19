"""Generate a review copy for the monitor's assumed USB-C sink configuration."""
import argparse
import json
from pathlib import Path
from kicad_agent.schematic.checked_repair import checked_copy, read_nets, route, restore_alias
from kicad_agent.schematic.sexpr_summary import summarize_schematic_text
from kicad_agent.backends.sexpr import add_wire_to_schematic, delete_symbol_from_schematic

PAIRS = [(("J1", "A5"), ("R1", "1")), (("J1", "B5"), ("R2", "1"))]


RESTORED = {("U3", "1"): ("C4", "1"), ("U3", "2"): ("C5", "2"),
            ("U3", "3"): ("C4", "1"), ("U3", "4"): None, ("U3", "5"): ("C5", "1")}


def repair_usb(root, tree):
    sheet = root.parent / "power_management.kicad_sch"
    text = sheet.read_text(encoding="utf8")
    symbols = {s["reference"]: s for s in summarize_schematic_text(text)["symbols"]}
    nets = read_nets(tree)
    if symbols["J1"]["lib_id"] != "Connector:USB_C_Receptacle":
        raise ValueError("Unexpected connector")
    for ref in ("R1", "R2"):
        part = symbols[ref]
        if (part["lib_id"] != "Device:R" or part["value"] != "5.1k"
                or ("U1", "3") not in nets[ref, "2"] or ("J2", "2") not in nets[ref, "2"]):
            raise ValueError(f"Unexpected termination: {ref}")
    # Remove the segment overlapping R2 and join its existing ground endpoint.
    original = "(xy 60.96 64.77) (xy 60.96 85.0)"
    if text.count(original) != 1:
        raise ValueError("Unexpected ground routing")
    sheet.write_text(text.replace(original, "(xy 60.96 64.77) (xy 66.04 64.77)"), encoding="utf8")
    add_wire_to_schematic(str(sheet), (66.04, 64.77), (66.04, 77.47))
    add_wire_to_schematic(str(sheet), (66.04, 77.47), (60.96, 77.47))
    route(sheet, *PAIRS[0], [(60.96, 40.64)])
    route(sheet, *PAIRS[1], [(58.42, 43.18), (58.42, 69.85)])


def repair_monitor(root, tree):
    repair_usb(root, tree)
    sheet = root.parent / "power_management.kicad_sch"
    restore_alias(sheet, "Regulator_Linear:AP2112K-3.3")
    # U3 now drives +3V3. Do not declare it driven by a second power source.
    symbols = summarize_schematic_text(sheet.read_text(encoding="utf8"))["symbols"]
    flags = [s for s in symbols if s["reference"] == "#FLG01"]
    if (len(flags) != 1 or flags[0]["lib_id"] != "power:PWR_FLAG"
            or (flags[0]["x_mm"], flags[0]["y_mm"]) != (208.28, 50.8)):
        raise ValueError("Unexpected +3V3 power flag")
    if not delete_symbol_from_schematic(str(sheet), "#FLG01"):
        raise ValueError("Could not remove redundant power flag")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--usb-only", action="store_true", help="Skip U3 alias restoration")
    args = parser.parse_args()
    edit = repair_usb if args.usb_only else repair_monitor
    restored = None if args.usb_only else RESTORED
    print(json.dumps(checked_copy(args.root, args.destination, edit, PAIRS, restored), indent=2))
