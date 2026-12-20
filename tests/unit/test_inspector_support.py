"""Inspector settings and report tests without a wx application."""
import csv
import io
import json
from pathlib import Path
import sys
from types import ModuleType
from unittest.mock import patch
import pytest

pkg = ModuleType("support_test")
pkg.__path__ = [str(Path(__file__).resolve().parents[2]/"plugin")]
with patch.dict(sys.modules, {"support_test":pkg}):
    from support_test import inspector_support as s
    from support_test.inspection import Finding

PCB = Path("Board <demo>.kicad_pcb")
DONE = dict(ERC="Complete", DRC="Complete", Sync="Complete")
ROWS = [Finding("ERC","error","floating","=SUM(A1)",[dict(description="<script>alert(2)</script>",pos={"x":1,"y":2})]),
        Finding("Unrouted","warning","clearance","check Ω",sheet=" / ")]


def test_limits():
    prefs = s.normalize(dict(theme="Custom",auto_scan=1,welcome="False",format="PDF",token="secret"))
    assert prefs==s.DEFAULTS
    assert s.normalize([])==s.DEFAULTS


def test_persistence(tmp_path):
    path = tmp_path/"preferences"/"inspector.json"
    with patch.object(s,"settings_path",return_value=path):
        assert s.load_settings()==s.DEFAULTS
        new = dict(s.DEFAULTS,theme="High contrast",auto_scan=True,format="CSV",severity="Error")
        s.save_settings(dict(new,api_key="secret"))
        assert s.load_settings()==new
        assert "secret" not in path.read_text()
        path.write_bytes(b"{invalid")
        assert s.load_settings()==s.DEFAULTS


def test_report_escaping():
    html = s.render(PCB,DONE,ROWS,"HTML","today")
    assert "<script>" not in html and "&lt;script&gt;" in html
    assert "Board &lt;demo&gt;" in html and "1, 2 mm" in html
    assert "Complete coverage" in html and "2 findings" in html


@pytest.mark.parametrize("states",[{},{"ERC":"Cancelled"},dict(DONE,Sync="No matching schematic")])
def test_partial_reports(states):
    assert "Incomplete coverage" in s.render(PCB,states,[],"HTML","today")
    assert "Incomplete" in s.render(PCB,states,[],"CSV","today")
    assert json.loads(s.render(PCB,states,[],"JSON","today"))["coverage"]=="Incomplete"


def test_csv():
    content = s.render(PCB,DONE,ROWS,"CSV","today")
    rows = list(csv.reader(io.StringIO(content)))
    assert len(rows)==6
    assert rows[-2][8]=="'=SUM(A1)" and "1, 2 mm" in rows[-2][9]
    assert rows[-1][8]=="check Ω"
    for text in ("  =1","\t@SUM","+123","-1"):
        assert s.cell(text).startswith("'")


def test_json():
    data = json.loads(s.render(PCB,DONE,ROWS,"JSON","today"))
    assert data["scan_started"]=="today" and data["checks"]==DONE
    assert data["findings"][1]["source"]=="Unrouted"
    assert data["board"]==PCB.name


def test_invalid_format():
    with pytest.raises(ValueError):
        s.render(PCB,DONE,ROWS,"exe","today")


def test_failed_write_preserves_report(tmp_path):
    target = tmp_path/"existing.csv"
    target.write_bytes(b"previous")
    with patch.object(s.os,"replace",side_effect=OSError):
        with pytest.raises(OSError):
            s.write_file(target,"new")
    assert target.read_bytes()==b"previous"
    assert list(tmp_path.iterdir())==[target]

