"""No network calls or live KiCad files are required."""
import json
from pathlib import Path
import sys
from types import ModuleType
from unittest.mock import patch
import pytest
import kicad_agent

pkg = ModuleType("advisor_test")
pkg.__path__ = [str(Path(__file__).resolve().parents[2]/"plugin")]
engine = ModuleType("advisor_test.kicad_agent")
engine.__path__ = list(kicad_agent.__path__)
with patch.dict(sys.modules, {"advisor_test":pkg,"advisor_test.kicad_agent":engine}):
    from advisor_test import repair_advisor as a, design_review

r = a.repair


@pytest.fixture
def plan(tmp_path):
    pcb = tmp_path/"Private.kicad_pcb"
    pcb.write_bytes(b"private board bytes")
    pcb.with_suffix(".kicad_sch").write_bytes(b"private schematic bytes")
    return r.Plan(pcb,r.capture(pcb),[r.Change("duplicate",((x,2),(x,3)),remove=(1,2))
                                      for x in range(3)],[],[])


def example(req):
    return dict(request=req.token,decisions=[
        dict(id="C3",decision="hold",reason="Check manually."),
        dict(id="C1",decision="recommend",reason="Matching endpoints.") ])


def test_scoped_selection(plan):
    req = a.prepare(plan,[0,2])
    assert "Private" not in req.prompt() and "private" not in req.evidence
    assert "C2" not in req.evidence
    rows = a.parse(req,json.dumps(example(req)))
    assert [(d.index,d.recommend) for d in rows]==[(0,True),(2,False)]
    assert r.capture(plan.pcb)==plan.source


@pytest.mark.parametrize("field,value",[("id","C2"),("id","C3"),("id",[]),("decision","apply"),
                                        ("command","write"),("reason",""),("reason","\nabc"),
                                        ("reason","x"*401),("reason",1)])
def test_reject_unknown_and_malformed(plan,field,value):
    req = a.prepare(plan,[0,2])
    answer = example(req)
    answer["decisions"][1][field] = value
    with pytest.raises(ValueError):
        a.parse(req,json.dumps(answer))


def test_reject_missing_and_duplicate_keys(plan):
    req = a.prepare(plan,[0,2])
    answer = example(req)
    answer["decisions"].pop()
    with pytest.raises(ValueError):
        a.parse(req,json.dumps(answer))
    with pytest.raises(ValueError):
        a.parse(req,'{"request":"a","request":"b"}')


def test_stale(plan):
    req = a.prepare(plan,[0,2])
    answer = json.dumps(example(req))
    plan.pcb.write_bytes(b"unrelated changes")
    with pytest.raises(ValueError):
        a.fresh(plan)
    plan.source = r.capture(plan.pcb)
    with pytest.raises(ValueError):
        a.parse(a.prepare(plan,[0,2]),answer)


def test_limits(plan):
    for selection in ([],[-1],[0,0],[5],range(13)):
        with pytest.raises(ValueError):
            a.prepare(plan,selection)


def test_fenced_answer(plan):
    req = a.prepare(plan,[0,2])
    result = a.parse(req,"~~~json\n"+json.dumps(example(req))+"\n~~~")
    assert result[0].recommend


def test_direct_provider_payload(plan):
    req = a.prepare(plan,[0,2])
    with patch.object(design_review.http.client,"HTTPSConnection") as conn:
        response = conn.return_value.getresponse.return_value
        response.status = 200
        response.read.return_value = json.dumps({"output":[{"content":[
            dict(type="output_text",text=json.dumps(example(req)))]}]}).encode()
        answer = design_review.ask("OpenAI","example","key",req.instructions,req.evidence,
                                   system=design_review.PLAN_SYSTEM)
        assert a.parse(req,answer)[0].recommend
        body = json.loads(conn.return_value.request.call_args.args[2])
        assert body["instructions"]==design_review.PLAN_SYSTEM
        assert "tools" not in body and "private board bytes" not in body["input"]

