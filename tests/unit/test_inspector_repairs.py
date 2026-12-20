"""Exercise repair guards without a running KiCad instance."""
import sys
from pathlib import Path
from types import ModuleType
from unittest.mock import patch

import pytest
import kicad_agent

pkg = ModuleType("repair_test")
pkg.__path__ = [str(Path(__file__).resolve().parents[2]/"plugin")]
engine = ModuleType("repair_test.kicad_agent")
engine.__path__ = list(kicad_agent.__path__)
with patch.dict(sys.modules, {"repair_test":pkg,"repair_test.kicad_agent":engine}):
    from repair_test import repair as r


@pytest.fixture
def project(tmp_path):
    pcb = tmp_path/"Test.kicad_pcb"
    pcb.write_bytes(b"board")
    pcb.with_suffix(".kicad_sch").write_bytes(b"original")
    pcb.with_suffix(".kicad_pro").write_bytes(b"settings")
    return pcb


def change(pcb, root, verify=lambda *_:None):
    source = r.capture(pcb)
    target = dict(source, **{"Test.kicad_sch":b"new"})
    with patch.object(r,"inspect",return_value=([],[])):
        return r.commit(pcb,source,target,["change"],verify,root)


def test_snapshot_roundtrip(project,tmp_path):
    before = r.capture(project)
    folder = change(project,tmp_path)
    assert r.capture(folder/project.name)==before
    with patch.object(r,"inspect",return_value=([],[])):
        backup = r.undo(project,tmp_path)
    assert (backup/"Test.kicad_sch").read_bytes()==b"new"
    assert r.capture(project)==before
    with pytest.raises(ValueError):
        r.undo(project,tmp_path)


@pytest.mark.parametrize("file",["board","backup","settings"])
def test_undo_conflict(project,tmp_path,file):
    folder = change(project,tmp_path)
    path = {"board":project,"backup":folder/"Test.kicad_sch","settings":project.with_suffix(".kicad_pro")}[file]
    path.write_bytes(b"intervening")
    with pytest.raises(ValueError):
        r.undo(project,tmp_path)
    assert project.with_suffix(".kicad_sch").read_bytes()==b"new"


def test_lock_and_stale(project,tmp_path):
    source = r.capture(project)
    (tmp_path/"~Test.kicad_sch.lck").touch()
    with pytest.raises(ValueError,match="close"):
        change(project,tmp_path)
    project.write_bytes(b"modified")
    with pytest.raises(ValueError,match="changed"):
        r.commit(project,source,source,[],None,tmp_path)


@pytest.mark.parametrize("intervening",[False,True])
def test_failed_verification(project,tmp_path,intervening):
    sch = project.with_suffix(".kicad_sch")
    def fail(*args):
        if intervening:
            sch.write_bytes(b"other editor")
        raise ValueError("new violation")
    with pytest.raises(RuntimeError,match="blocked" if intervening else "restored"):
        change(project,tmp_path,fail)
    assert sch.read_bytes()==(b"other editor" if intervening else b"original")


def test_duplicate_preserves_unrelated_bytes():
    wire = '(wire (pts (xy 1 2) (xy 3 2)) (uuid "aaaa"))'
    base = '(kicad_sch (text "literal (wire )") '+wire
    text = base+wire.replace("aaaa","bbbb")+")"
    edits = r.discover(text,"",[],[])
    assert len(edits)==1
    assert r.modified(text.encode(),edits)==(base+")").encode()
    assert not r.discover(text.replace("bbbb","aaaa"),"",[],[])


def test_unapproved_net_rename(project):
    def tree(name):
        return r.parse_sexp(f'(export (nets (net (name "{name}") (node (ref R1) (pin 1)))))')
    plan = r.Plan(project,{},[],[],tree("signal"))
    with pytest.raises(ValueError,match="net name"):
        r.validate(plan,[],tree("other"),[])

