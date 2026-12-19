"""Verify proposed schematic edits on an isolated project before publishing a copy."""
from collections import Counter
from pathlib import Path
import re
import os
import shutil
import subprocess
import tempfile

from ..backends.sexpr import parse_sexp, add_wire_to_schematic
from ..schematic.pin_geometry import placed_pins
from ..schematic.sexpr_summary import children_of, find_child, unquote, summarize_schematic_text
from ..utils.paths import get_kicad_footprints_dir
from ..verification.kicad_checks import run_check


def field(node, key):
    entry = find_child(node, key)
    return unquote(entry[1]) if entry and len(entry) > 1 else ""


def read_nets(tree):
    groups = {}
    for net in children_of(find_child(tree, "nets") or [], "net"):
        pins = frozenset((field(n, "ref"), field(n, "pin")) for n in children_of(net, "node"))
        if not pins:
            continue
        for pin in pins:
            if not all(pin) or pin in groups:
                raise ValueError(f"Invalid or duplicate pin {pin}")
            groups[pin] = pins
    if not groups:
        raise ValueError("Empty netlist")
    return groups


def validate_changes(before, after, pairs, restored=None):
    """Allow only declared joins and restored pins on their exact expected nets."""
    expected = before.copy()
    for a, b in pairs:
        if a == b or expected.get(a) != {a} or expected.get(b) != {b}:
            raise ValueError(f"Expected two isolated pins: {a}, {b}")
        expected[a] = expected[b] = frozenset((a, b))
    for pin, anchor in (restored or {}).items():
        if pin in expected or (anchor is not None and anchor not in before):
            raise ValueError(f"Invalid restored pin or anchor: {pin}, {anchor}")
        group = frozenset([pin]) if anchor is None else expected[anchor] | {pin}
        for member in group:
            expected[member] = group
    if expected != after:
        changed = [p for p in expected.keys() | after.keys() if expected.get(p) != after.get(p)]
        raise ValueError(f"Unexpected connectivity changes: {sorted(changed)}")


def export(root):
    cli = shutil.which("kicad-cli") or r"C:\Program Files\KiCad\10.0\bin\kicad-cli.exe"
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "board.net"
        subprocess.run([cli, "sch", "export", "netlist", "-o", str(out), str(root)],
                       check=True, timeout=180)
        return parse_sexp(out.read_text(encoding="utf8"))


def footprint_issues(tree):
    """Compare actual pad numbers with exported pins, without choosing a package by name."""
    library = Path(get_kicad_footprints_dir()).resolve()
    nets = read_nets(tree)
    issues = {}
    cache = {}
    for comp in children_of(find_child(tree, "components") or [], "comp"):
        ref, fp = field(comp, "ref"), field(comp, "footprint")
        lib, _, name = fp.partition(":")
        path = (library / (lib + ".pretty") / (name + ".kicad_mod")).resolve()
        if not lib or not name or library not in path.parents or not path.is_file():
            issues[ref] = {"footprint": fp, "problem": "missing library part"}
            continue
        if fp not in cache:
            mod = parse_sexp(path.read_text(encoding="utf8"))
            cache[fp] = {unquote(p[1]) for p in children_of(mod, "pad") if unquote(p[1])}
        pins = {number for owner, number in nets if owner == ref}
        if not pins:
            issues[ref] = {"footprint": fp, "problem": "no pins in exported netlist"}
        elif pins != cache[fp]:
            issues[ref] = {"footprint": fp, "missing_pads": sorted(pins - cache[fp]),
                           "extra_pads": sorted(cache[fp] - pins)}
    return issues


def copy_project(root, dest):
    """Copy the root, local subsheets and project settings, never external paths."""
    dest.mkdir()
    todo, seen = [root], set()
    while todo:
        source = todo.pop().resolve()
        if source in seen:
            continue
        rel = source.relative_to(root.parent)
        if source.suffix != ".kicad_sch":
            raise ValueError(f"Unexpected sheet {source}")
        seen.add(source)
        target = dest / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
        for sheet in summarize_schematic_text(target.read_text(encoding="utf8"))["sheets"]:
            child = Path(sheet["filename"])
            if child.is_absolute() or child.drive or child.root or ".." in child.parts or "${" in str(child):
                raise ValueError("Repair requires local, relative sheet paths")
            candidate = source.parent / child
            if candidate.resolve() != Path(os.path.abspath(candidate)):
                raise ValueError("Linked sheets are not supported")
            todo.append(candidate)
    pro = root.with_suffix(".kicad_pro")
    if pro.is_file() and not pro.is_symlink():
        shutil.copyfile(pro, dest / pro.name)
    return dest / root.name


def route(sheet, a, b, bends):
    text = sheet.read_text(encoding="utf8")
    def point(pin):
        return placed_pins(text, pin[0])["pins"][pin[1]]
    points = [point(a), *bends, point(b)]
    for start, end in zip(points, points[1:]):
        if (start[0] == end[0]) == (start[1] == end[1]):
            raise ValueError(f"Expected nonzero orthogonal segment {start} to {end}")
        add_wire_to_schematic(str(sheet), start, end)


def signature(issue, nets):
    """KiCad may choose a different representative of a stacked pin on each run."""
    items = []
    for item in issue.get("items", []):
        desc = item.get("description", "")
        pos = item.get("pos", {})
        match = re.fullmatch(r"Symbol (\S+) (?:Hidden pin|Pin) (\S+) (\[.+\])", desc)
        if issue["type"] == "pin_not_connected" and match and "x" in pos and "y" in pos:
            ref, number, signal = match.groups()
            members = nets.get((ref, number), ())
            if len(members) > 1 and all(owner == ref for owner, _ in members):
                desc = f"{ref} {sorted(members)} {signal}"
        items.append((desc, pos.get("x"), pos.get("y")))
    return (issue["sheet"], issue["type"], issue["severity"], issue.get("description"),
            tuple(sorted(items, key=str)))


def checked_copy(root, destination, edit, pairs, restored=None):
    """An edit receives a disposable copy and its initial KiCad netlist."""
    root, destination = Path(root).resolve(), Path(destination)
    if destination.exists():
        raise FileExistsError(destination)
    with tempfile.TemporaryDirectory() as temp:
        candidate = copy_project(root, Path(temp) / "project")
        before = export(candidate)
        old = run_check(candidate, "erc")["violations"]
        edit(candidate, before)
        after = export(candidate)
        initial, final = read_nets(before), read_nets(after)
        validate_changes(initial, final, pairs, restored)
        new = run_check(candidate, "erc")["violations"]
        def counts(rows):
            return Counter(v["severity"] for v in rows)

        added = Counter(signature(v, final) for v in new) - Counter(signature(v, initial) for v in old)
        if added or counts(new)["error"] >= counts(old)["error"]:
            raise ValueError(f"Repair introduced issues or failed to reduce ERC errors: "
                             f"{counts(old)} -> {counts(new)}, new: {added}")
        result = {"before": counts(old), "after": counts(new),
                  "remaining": Counter((v["sheet"] + " " + v["type"]) for v in new),
                  "footprint_review": footprint_issues(after)}
        copy_project(candidate, destination)
        return result

def restore_alias(sheet, lib_id):
    """Replace one unresolved embedded alias with its flattened installed definition."""
    from .pin_geometry import resolve_lib_def, unit_pin_positions
    from ..backends.sexpr import format_sexp

    text = sheet.read_text(encoding="utf8")
    library = find_child(parse_sexp(text), "lib_symbols")
    aliases = [node for node in children_of(library, "symbol") if unquote(node[1]) == lib_id]
    if len(aliases) != 1 or not find_child(aliases[0], "extends") or unit_pin_positions(aliases[0]):
        raise ValueError(f"Expected a single unresolved alias for {lib_id}")
    definition, _ = resolve_lib_def(*lib_id.split(":", 1))
    if not definition or not unit_pin_positions(definition) or find_child(definition, "extends"):
        raise ValueError(f"Could not resolve {lib_id}")
    definition[1] = f'"{lib_id}"'
    marker = f'(symbol "{lib_id}"'
    if text.count(marker) != 1:
        raise ValueError("Ambiguous library block")
    start = text.index(marker)
    depth = 0
    for token in re.finditer(r'"(?:\\.|[^"\\])*"|[()]', text[start:]):
        if token[0] == "(":
            depth += 1
        elif token[0] == ")":
            depth -= 1
            if depth == 0:
                end = start + token.end()
                if parse_sexp(text[start:end]) != aliases[0]:
                    raise ValueError("Unexpected alias content")
                sheet.write_text(text[:start] + format_sexp(definition) + text[end:], encoding="utf8")
                return
    raise ValueError("Unclosed library block")
