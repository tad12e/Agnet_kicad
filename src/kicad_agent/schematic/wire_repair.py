"""Plan and verify conservative wire repairs using declared two-pin connections."""
from collections import Counter
from pathlib import Path
import re
import tempfile

from .checked_repair import (copy_project, export, field, footprint_issues, read_nets,
                             route, signature, validate_changes)
from .pin_geometry import placed_pins
from .sexpr_summary import children_of, find_child, summarize_schematic_text
from ..verification.kicad_checks import run_check


def parse_pairs(connections):
    if not isinstance(connections, list):
        raise ValueError("Expected a list of connections")
    pairs = []
    for expr in connections:
        if not isinstance(expr, str) or expr.count("=") != 1:
            raise ValueError("Use REF.PIN=REF.PIN")
        pair = tuple(tuple(side.strip().rsplit(".", 1)) for side in expr.split("="))
        if any(len(p) != 2 or not all(p) for p in pair) or pair[0] == pair[1]:
            raise ValueError(f"Invalid pin pair: {expr}")
        if any(set(pair).intersection(other) for other in pairs):
            raise ValueError("Each pin may belong to only one proposed two-pin net")
        pairs.append(pair)
    return pairs


def open_pins(rows):
    pins = set()
    for row in rows:
        if row["type"] != "pin_not_connected" or row["severity"] != "error":
            continue
        for item in row.get("items", []):
            match = re.match(r"Symbol (\S+) Pin (\S+) ", item.get("description", ""))
            if match:
                pins.add(match.groups())
    return pins


def find_sheet(root, pair):
    matches = {pin: [] for pin in pair}
    for sheet in root.parent.rglob("*.kicad_sch"):
        text = sheet.read_text(encoding="utf8")
        for sym in summarize_schematic_text(text)["symbols"]:
            for pin in pair:
                if sym["reference"] == pin[0]:
                    matches[pin].append(sheet)
    if any(len(files) != 1 for files in matches.values()) or matches[pair[0]] != matches[pair[1]]:
        raise ValueError("Missing, repeated, multi-unit or cross-sheet reference")
    sheet = matches[pair[0]][0]
    text = sheet.read_text(encoding="utf8")
    points = []
    for ref, number in pair:
        pins = placed_pins(text, ref)["pins"]
        if number not in pins or list(pins.values()).count(pins[number]) != 1:
            raise ValueError("Unresolved or stacked pin")
        points.append(pins[number])
    return sheet, points


def bends(start, end):
    x, y = start
    u, v = end
    if start == end:
        raise ValueError("Coincident pin locations")
    if x == u or y == v:
        return [[]]
    return [[(u, y)], [(x, v)]]


def names(tree):
    return {field(net, "name"): frozenset((field(n, "ref"), field(n, "pin"))
             for n in children_of(net, "node"))
            for net in children_of(find_child(tree, "nets") or [], "net")}


def check_trial(tree, trial, rows, updated, pair):
    before, after = read_nets(tree), read_nets(trial)
    validate_changes(before, after, [pair])
    old_names, new_names = names(tree), names(trial)
    for name, members in old_names.items():
        if not members.intersection(pair) and new_names.get(name) != members:
            raise ValueError(f"Changed unrelated net {name}")
    if not any(pins == set(pair) and name.startswith("Net-(") for name, pins in new_names.items()):
        raise ValueError("Proposed wire picked up a label or named net")
    added = Counter(signature(v, after) for v in updated) - Counter(signature(v, before) for v in rows)
    if added:
        raise ValueError(f"New ERC issues: {list(added)[:3]}")
    if set(pair).intersection(open_pins(updated)):
        raise ValueError("ERC still reports an open pin")
    if sum(v["severity"] == "error" for v in updated) >= sum(v["severity"] == "error" for v in rows):
        raise ValueError("No reduction in ERC errors")


def verify_copy(source, connections, destination=None):
    """Preview in isolation. Publish only an improved copy to a new directory."""
    pairs = parse_pairs(connections)
    if destination is not None and Path(destination).exists():
        raise FileExistsError(destination)
    with tempfile.TemporaryDirectory() as tmp:
        root = copy_project(Path(source).resolve(), Path(tmp) / "project")
        tree = export(root)
        rows = run_check(root, "erc")["violations"]
        baseline = list(rows)
        initial_footprints = footprint_issues(tree)
        results = []
        accepted = []
        for expr, pair in zip(connections, pairs):
            entry = {"connection": expr, "status": "review"}
            results.append(entry)
            nets = read_nets(tree)
            if nets.get(pair[0]) == set(pair):
                entry["status"] = "already_connected"
                continue
            loose = {next(iter(pins)) for name, pins in names(tree).items()
                     if name.startswith("unconnected-(") and len(pins) == 1}
            if not set(pair) <= (loose & open_pins(rows)):
                entry["reason"] = "Both pins must be isolated and flagged open by ERC"
                continue
            try:
                sheet, points = find_sheet(root, pair)
                options = bends(*points)
            except ValueError as exc:
                entry["reason"] = str(exc)
                continue
            original = sheet.read_bytes()
            for corners in options:
                try:
                    route(sheet, *pair, corners)
                    trial = export(root)
                    updated = run_check(root, "erc")["violations"]
                    check_trial(tree, trial, rows, updated, pair)
                except ValueError as exc:
                    sheet.write_bytes(original)
                    entry["reason"] = str(exc)
                    continue
                tree, rows = trial, updated
                accepted.append(expr)
                entry.pop("reason", None)
                entry.update(status="verified", sheet=str(sheet.relative_to(root.parent)),
                             points=[points[0], *corners, points[1]])
                break
        report = {"original_issues": baseline,
                  "before": Counter(v["severity"] for v in baseline),
                  "after": Counter(v["severity"] for v in rows),
                  "connections": results, "remaining": rows,
                  "footprint_review": initial_footprints, "saved": None}
        if accepted and destination is not None:
            report["saved"] = str(copy_project(root, Path(destination)))
        return report
