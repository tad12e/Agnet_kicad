"""Offline checks for controlled PCB and schematic value synchronization."""
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import patch
import sys

import pytest
import kicad_agent

pkg = ModuleType("sync_test")
pkg.__path__ = [str(Path(__file__).resolve().parents[2]/"plugin")]
engine = ModuleType("sync_test.kicad_agent")
engine.__path__ = list(kicad_agent.__path__)
with patch.dict(sys.modules, {"sync_test":pkg,"sync_test.kicad_agent":engine}):
    from sync_test import sync_model as m

PCB = b'(kicad_pcb (footprint "lib:R" (property "Reference" "R1") (property "Value" "1k") (path "/abc") (pad "1" smd (net "X"))))'
SCH = b'(kicad_sch\r\n(lib_symbols (symbol "R" (property "Value" "2k")))\r\n(symbol (uuid "abc") (property "Reference" "R1") (property "Value" "2k"))\r\n)'
NET = b'(export (components (comp (ref R1) (value "2k") (footprint "lib:R") (tstamps "abc"))) (nets (net (name "X") (node (ref R1) (pin 1)))))'


def tree(b):
    return m.r.parse_sexp(b.decode())


@pytest.fixture
def plan(tmp_path):
    pcb = tmp_path/"P.kicad_pcb"
    pcb.write_bytes(PCB)
    pcb.with_suffix(".kicad_sch").write_bytes(SCH)
    with patch.object(m.r,"netlist",return_value=tree(NET)):
        return m.analyze(pcb)


def test_both_directions(plan):
    row, = plan.rows
    assert row.editable
    result = m.stage(plan,{row:"Schematic"})
    assert result["P.kicad_pcb"]==PCB.replace(b"1k",b"2k")
    result = m.stage(plan,{row:"PCB"})
    assert result["P.kicad_sch"]==SCH.replace(b'"2k"))\r\n',b'"1k"))\r\n')
    assert m.r.capture(plan.pcb)==plan.source


@pytest.mark.parametrize("old,new",[(b"/abc",b"/def"),(b"lib:R",b"lib:T")])
def test_unlinked(old,new):
    rows = m.compare(tree(NET),tree(PCB.replace(old,new)),tree(SCH))[0]
    assert len(rows)==2 and not any(row.editable for row in rows)


def test_missing_pin_and_parts():
    rows = m.compare(tree(NET),tree(PCB.replace(b'"X"',b'"Y"')),tree(SCH))[0]
    assert rows[1]==m.Difference("R1","Pin net","X","Y","1")
    assert m.compare(tree(NET),[],tree(SCH))[0][0].board=="Missing"
    assert m.compare([],tree(PCB),tree(SCH))[0][0].schematic=="Missing"


def test_hierarchy():
    rows = m.compare(tree(NET),tree(PCB),tree(SCH.replace(b"(kicad_sch",b"(kicad_sch (sheet)")))[0]
    assert not rows[0].editable


def test_verification_and_copy(plan,tmp_path):
    choices = {plan.rows[0]:"Schematic"}
    with patch.object(m.r,"inspect",return_value=(plan.tree,[])):
        candidate,a,b = m.verify(plan,choices)
    path = m.publish(plan,choices,candidate,tmp_path)
    assert path!=plan.pcb and m.r.capture(path)==candidate
    assert m.r.capture(plan.pcb)==plan.source
    with pytest.raises(ValueError,match="Preview"):
        m.publish(plan,choices,plan.source,tmp_path)
    plan.pcb.write_bytes(b"external change")
    with pytest.raises(ValueError,match="changed"):
        m.publish(plan,choices,candidate,tmp_path)


def test_new_issues(plan):
    row = SimpleNamespace(source="DRC",severity="error",rule="x",sheet="",description="x",items=[])
    with patch.object(m.r,"inspect",side_effect=[(plan.tree,[]),(plan.tree,[row])]):
        with pytest.raises(ValueError,match="issue"):
            m.verify(plan,{plan.rows[0]:"Schematic"})


def test_no_selection(plan):
    with pytest.raises(ValueError):
        m.stage(plan,{})
    with pytest.raises(ValueError):
        m.stage(plan,{plan.rows[0]:"Ignore"})


def test_duplicate_property():
    with pytest.raises(ValueError,match="Ambiguous"):
        m.patch_values(PCB.replace(b'(path',b'(property "Value" "1k") (path'),"footprint",{"R1":("1k","2k")})

