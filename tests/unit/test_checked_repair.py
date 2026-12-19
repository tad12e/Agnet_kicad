from pathlib import Path

import pytest

from kicad_agent.backends.sexpr import parse_sexp
from kicad_agent.schematic import checked_repair as repair


A, B, C = ("R1", "1"), ("R2", "1"), ("U1", "1")
BEFORE = {p: {p} for p in (A, B, C)}
AFTER = {A: {A, B}, B: {A, B}, C: {C}}


def test_validate_exact_pair():
    repair.validate_changes(BEFORE, AFTER, [(A, B)])


@pytest.mark.parametrize("bad", [BEFORE, {p: {A, B, C} for p in BEFORE}, {A: {A, B}, B: {A, B}}])
def test_no_missing_pins_or_accidental_short(bad):
    with pytest.raises(ValueError):
        repair.validate_changes(BEFORE, bad, [(A, B)])


def test_no_merging_live_nets():
    with pytest.raises(ValueError):
        repair.validate_changes(AFTER, AFTER, [(A, C)])


def test_duplicate_net_membership():
    node = '(node (ref "R1") (pin "1"))'
    with pytest.raises(ValueError):
        repair.read_nets(parse_sexp(f"(export (nets (net {node}) (net {node})))"))


def test_footprint_check(tmp_path, monkeypatch):
    monkeypatch.setattr(repair, "get_kicad_footprints_dir", lambda: tmp_path)
    lib = tmp_path / "Test.pretty"
    lib.mkdir()
    (lib / "Part.kicad_mod").write_text('(footprint "Part" (pad "2") (pad ""))')
    tree = parse_sexp("""(export (components (comp (ref "R1") (footprint "Test:Part")))
                          (nets (net (node (ref "R1") (pin "1")))))""")
    review = repair.footprint_issues(tree)["R1"]
    assert review["missing_pads"] == ["1"] and review["extra_pads"] == ["2"]


@pytest.mark.parametrize("warning", [True, False])
def test_verified_copy_only(tmp_path, monkeypatch, warning):
    original = tmp_path / "project.kicad_sch"
    original.write_text("(kicad_sch (lib_symbols))")
    dest = tmp_path / "review"
    issue = {"severity": "error", "type": "pin_not_connected", "sheet": "/"}
    reports = iter([[issue], [dict(issue, severity="warning")] if warning else []])
    monkeypatch.setattr(repair, "run_check", lambda *args: {"violations": next(reports)})
    monkeypatch.setattr(repair, "export", lambda path: None)
    nets = iter([BEFORE, AFTER])
    monkeypatch.setattr(repair, "read_nets", lambda tree: next(nets))
    monkeypatch.setattr(repair, "footprint_issues", lambda tree: {})

    def edit(path, tree):
        path.write_text("(kicad_sch (lib_symbols) (paper A4))")

    if warning:
        with pytest.raises(ValueError, match="introduced"):
            repair.checked_copy(original, dest, edit, [(A, B)])
        assert not dest.exists()
    else:
        repair.checked_copy(original, dest, edit, [(A, B)])
        assert "paper" in (dest / original.name).read_text()
        with pytest.raises(FileExistsError):
            repair.checked_copy(original, dest, edit, [(A, B)])
    assert "paper" not in original.read_text()


def test_stacked_pins_require_same_location_function_and_net():
    nets = {p: {("J1", "A1"), ("J1", "B1")} for p in [("J1", "A1"), ("J1", "B1")]}

    def key(pin, x=1, name="GND"):
        item = {"description": f"Symbol J1 Hidden pin {pin} [{name}, Passive, Line]",
                "pos": {"x": x, "y": 2}}
        return repair.signature({"type": "pin_not_connected", "severity": "error",
                                 "sheet": "/", "items": [item]}, nets)
    assert key("A1") == key("B1")
    assert key("A1") != key("B1", x=3)
    assert key("A1") != key("B1", name="VBUS")
    assert key("A1") != key("A2")


def test_restored_pin_requires_exact_anchor():
    x, y = ("U3", "1"), ("U3", "2")
    output = {**BEFORE, A: {A, x}, x: {A, x}, y: {y}}
    repair.validate_changes(BEFORE, output, [], {x: A, y: None})
    with pytest.raises(ValueError):
        repair.validate_changes(BEFORE, output, [], {x: B, y: None})
    with pytest.raises(ValueError):
        repair.validate_changes(BEFORE, output, [], {A: B})


def test_restore_alias_preserves_other_blocks(tmp_path, monkeypatch):
    from kicad_agent.schematic import pin_geometry
    path = tmp_path / "alias.kicad_sch"
    path.write_text('(kicad_sch (lib_symbols (symbol "Demo:Child" (extends "Base") '
                    '(property "Value" "text ) ("))) (paper "A4"))')
    definition = parse_sexp('(symbol "Child" (symbol "Child_1_1" '
                            '(pin input line (at 0 1 0) (number "1"))))')
    monkeypatch.setattr(pin_geometry, "resolve_lib_def", lambda *args: (definition, ["1"]))
    repair.restore_alias(path, "Demo:Child")
    assert 'Child_1_1' in path.read_text() and path.read_text().endswith('(paper "A4"))')
    with pytest.raises(ValueError):
        repair.restore_alias(path, "Demo:Child")
