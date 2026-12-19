"""Read-only engineering tools for an external MCP client. No model calls."""
from collections import Counter
from pathlib import Path
import re
import tempfile

from ..schematic.checked_repair import copy_project, export, field
from ..schematic.circuit_intent import PROFILES, infer_sheet
from ..schematic.pin_geometry import resolve_lib_def, resolve_symbol_pins_detailed
from ..schematic.sexpr_summary import (children_of, find_child, parse_sexp, property_value,
                                      summarize_symbol)
from ..schematic.wire_repair import verify_copy


def schema(name, description, props):
    return {"name": name, "description": description, "input_schema": {
        "type": "object", "properties": props, "additionalProperties": False}}


STRING = {"type": "string", "minLength": 1}
TOOLS = [
    schema("get_component_details",
           "Inspect one placed reference on the active saved sheet, or a library ID before placement. "
           "Returns pin functions, electrical types, power pins, footprint and datasheet field when present. "
           "No datasheet is downloaded. Supply exactly one of reference and lib_id.",
           {"reference": STRING, "lib_id": STRING, "unit": {"type": "integer", "minimum": 1}}),
    schema("trace_schematic_nets",
           "Export the saved schematic hierarchy with KiCad and trace exact net membership. "
           "Filter by reference, reference plus pin, or exact net name. Open the root first.",
           {"reference": STRING, "pin": STRING, "net": STRING,
            "offset": {"type": "integer", "minimum": 0},
            "limit": {"type": "integer", "minimum": 1, "maximum": 50}}),
    schema("preview_schematic_repair",
           "Audit saved sheets and footprint pads. Optionally test explicit isolated pin pairs "
           "or a known two-part profile on a temporary copy. Never edits the open project. "
           "Review remaining ERC findings before proposing changes.",
           {"connections": {"type": "array", "maxItems": 12,
                            "items": STRING, "description": "Intended pairs, e.g. R1.2=D1.2"},
            "profile": {"type": "string", "enum": list(PROFILES)}}),
]
TOOLS[0]["input_schema"]["oneOf"] = [{"required": ["reference"]}, {"required": ["lib_id"]}]
NAMES = frozenset(tool["name"] for tool in TOOLS)


def component(path, args):
    ref, lib_id = args.get("reference"), args.get("lib_id")
    if bool(ref) == bool(lib_id):
        raise ValueError("Specify exactly one reference or lib_id")
    unit = args.get("unit", 1)
    text, instance = None, None
    x = y = rotation = 0
    if ref:
        text = path.read_text(encoding="utf8")
        matches = []
        for node in children_of(parse_sexp(text), "symbol"):
            info = summarize_symbol(node)
            if info["reference"] == ref and ("unit" not in args or info.get("unit", 1) == unit):
                matches.append((node, info))
        if len(matches) != 1:
            raise ValueError(f"Found {len(matches)} instances of {ref}. Check active sheet and unit.")
        instance, info = matches[0]
        if info.get("unsupported_transform"):
            raise ValueError("Mirroring or alternate body style requires manual inspection")
        unit, lib_id = info.get("unit", 1), info["lib_id"]
        x, y, rotation = info["x_mm"], info["y_mm"], info["rotation"]
    if not re.fullmatch(r"[\w.+ -]+:[^:/\\]+", lib_id) or lib_id.split(":")[0] in (".", ".."):
        raise ValueError("Expected a KiCad library ID such as Device:LED")
    definition, _ = resolve_lib_def(*lib_id.split(":", 1), unit=unit, sch_text=text)
    if not definition:
        raise ValueError(f"Symbol definition unavailable for {lib_id}")
    pins = resolve_symbol_pins_detailed(lib_id, x, y, rotation, unit, text) or {}
    if not pins:
        raise ValueError(f"No resolved pins for {lib_id} unit {unit}")
    def prop(name):
        return property_value(instance or [], name) or property_value(definition, name)
    return {"reference": ref, "lib_id": lib_id, "unit": unit, "value": prop("Value"),
            "footprint": property_value(instance or [], "Footprint") if ref else prop("Footprint"),
            "datasheet_field": prop("Datasheet"), "description": prop("Description"),
            "coordinates": "sheet_mm" if ref else "relative_mm_y_down",
            "power_pins": [n for n, p in pins.items() if p["type"] in ("power_in", "power_out")],
            "pins": pins}


def trace(tree, args):
    ref, pin, target = (args.get(k) for k in ("reference", "pin", "net"))
    if pin and not ref:
        raise ValueError("A pin filter requires a reference")
    offset, limit = args.get("offset", 0), args.get("limit", 20)
    if not 1 <= limit <= 50 or offset < 0:
        raise ValueError("Invalid result range")
    block = find_child(tree, "nets")
    if block is None:
        raise ValueError("Missing KiCad netlist data")
    nets = []
    for net in children_of(block, "net"):
        name = field(net, "name")
        if target and name != target:
            continue
        members = [{"reference": field(node, "ref"), "pin": field(node, "pin"),
                    "function": field(node, "pinfunction"), "type": field(node, "pintype")}
                   for node in children_of(net, "node")]
        if ref and not any(m["reference"] == ref and (not pin or m["pin"] == pin) for m in members):
            continue
        nets.append({"name": name, "members": members})
    return {"total": len(nets), "nets": nets[offset:offset+limit],
            "next_offset": offset+limit if offset+limit < len(nets) else None}


def inspect(name, args, schematic):
    if name == "get_component_details":
        return component(Path(schematic) if schematic else None, args)
    source = Path(schematic).resolve()
    if name == "trace_schematic_nets":
        with tempfile.TemporaryDirectory() as tmp:
            root = copy_project(source, Path(tmp) / "project")
            return trace(export(root), args)
    if name != "preview_schematic_repair":
        raise ValueError("Unknown inspection tool")
    if "profile" in args and "connections" in args:
        raise ValueError("Use either profile or connections")
    pairs = infer_sheet(args["profile"], source) if "profile" in args else args.get("connections", [])
    if len(pairs) > 12:
        raise ValueError("Preview at most 12 connections per call")
    result = verify_copy(source, pairs)
    remaining = result.pop("remaining")
    result.pop("original_issues")
    result.update(source_modified=False, remaining_by_sheet=Counter(
        f"{v['sheet']} {v['severity']} {v['type']}" for v in remaining),
        examples=remaining[:5], remaining_count=len(remaining))
    return result
