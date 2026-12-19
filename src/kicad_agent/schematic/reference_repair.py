"""Recover omitted KiCad wires and junctions from a trusted revision of the same design."""
from collections import Counter
from pathlib import Path
import tempfile

from .checked_repair import copy_project, export, footprint_issues, read_nets, signature
from .sexpr_summary import parse_sexp, uuid_of
from ..verification.kicad_checks import run_check


def split_sheet(text):
    tree = parse_sexp(text)
    if not tree or tree[0] != "kicad_sch" or not uuid_of(tree):
        raise ValueError("Expected a KiCad schematic with a root UUID")
    fixed, geometry = [], {}
    for block in tree[1:]:
        if not isinstance(block, list) or not block or block[0] not in ("wire", "junction"):
            fixed.append(block)
            continue
        uid = uuid_of(block)
        if not uid or uid in geometry:
            raise ValueError("Missing or duplicate wire/junction UUID")
        geometry[uid] = block
    return fixed, geometry


def missing_geometry(current, trusted):
    fixed, actual = split_sheet(current)
    expected, target = split_sheet(trusted)
    if fixed != expected:
        raise ValueError("Sheet identity, components, labels or other non-wire data differ")
    if any(target.get(uid) != block for uid, block in actual.items()):
        raise ValueError("An existing wire or junction differs from the reference")
    return [{"kind": node[0], "uuid": uid}
            for uid, node in target.items() if uid not in actual]


def compare_nets(before, after):
    """A restoration may join split nets but may never disconnect existing pins."""
    original, restored = read_nets(before), read_nets(after)
    if original.keys() != restored.keys():
        raise ValueError("Reference changes the exported pin inventory")
    if any(not group <= restored[pin] for pin, group in original.items()):
        raise ValueError("Reference separates an existing connection")
    return [sorted(f"{ref}.{number}" for ref, number in group)
            for group in sorted(set(restored.values()), key=sorted)
            if any(original[pin] != group for pin in group)]


def verify_reference(source, reference, destination=None):
    """Only restore exact deletions. Keep project settings and all source files intact."""
    if destination is not None and Path(destination).exists():
        raise FileExistsError(destination)
    with tempfile.TemporaryDirectory() as temp:
        root = copy_project(Path(source).resolve(), Path(temp) / "candidate")
        trusted = copy_project(Path(reference).resolve(), Path(temp) / "reference")
        sheets = {p.relative_to(root.parent): p for p in root.parent.rglob("*.kicad_sch")}
        expected = {p.relative_to(trusted.parent): p for p in trusted.parent.rglob("*.kicad_sch")}
        if root.name != trusted.name or sheets.keys() != expected.keys():
            raise ValueError("Reference must have the same project name and sheet hierarchy")
        changes = []
        for name, sheet in sheets.items():
            missing = missing_geometry(sheet.read_text(encoding="utf8"), expected[name].read_text(encoding="utf8"))
            if missing:
                changes.append({"sheet": str(name), "restored": missing})
        before = export(root)
        old = run_check(root, "erc")["violations"]
        after, rows = before, old
        joined = []
        if changes:
            # All existing blocks were compared above. Use the exact approved record order.
            for change in changes:
                name = Path(change["sheet"])
                sheets[name].write_bytes(expected[name].read_bytes())
            after = export(root)
            joined = compare_nets(before, after)
            rows = run_check(root, "erc")["violations"]
            initial, final = read_nets(before), read_nets(after)
            added = Counter(signature(v, final) for v in rows) - Counter(signature(v, initial) for v in old)
            if added:
                raise ValueError(f"Reference restoration introduced ERC issues: {list(added)[:3]}")
            if not joined and len(rows) >= len(old):
                raise ValueError("No electrical improvement from restoring the missing geometry")
        report = {"original_issues": old, "before": Counter(v["severity"] for v in old),
                  "after": Counter(v["severity"] for v in rows), "remaining": rows,
                  "restored_geometry": changes, "joined_pin_groups": joined,
                  "footprint_review": footprint_issues(after), "saved": None}
        if changes and destination is not None:
            report["saved"] = str(copy_project(root, Path(destination)))
        return report
