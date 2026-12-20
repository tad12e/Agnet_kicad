"""Shared pin-group validation for Inspector and checked repairs."""
from .sexpr_summary import children_of, find_child, unquote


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
