"""Offline checks for the Inspector's advisory panel."""
import json
from pathlib import Path
from types import ModuleType
import sys
from unittest.mock import patch

import pytest
import kicad_agent

pkg = ModuleType("review_test")
pkg.__path__ = [str(Path(__file__).resolve().parents[2]/"plugin")]
engine = ModuleType("review_test.kicad_agent")
engine.__path__ = list(kicad_agent.__path__)
with patch.dict(sys.modules, {"review_test":pkg,"review_test.kicad_agent":engine}):
    from review_test import design_review as review


def circuit(extra=""):
    tree = review.parse_sexp(f"""(export
      (components (comp (ref U1) (value MCU)))
      (nets
        (net (name /SDA) (node (ref U1)(pin 3)(pinfunction SDA)) (node (ref R1)(pin 1)))
        (net (name +3V3) (node (ref U1)(pin 2)(pinfunction VDD)(pintype power_in))
           (node (ref C1)(pin 1)) {extra})
        (net (name GND) (node (ref U1)(pin 1)(pinfunction GND)(pintype power_in)))
        (net (name OUT) (node (ref U2)(pin 1)(pintype output))(node (ref U3)(pin 1)(pintype output)))
      ))""")
    board = review.parse_sexp('(kicad_pcb (footprint X (property Reference U1) (pad 2 smd (net +3V3)) (pad 3 smd (net +3V3))))')
    return review.Review(tree,board)


def test_topology_and_evidence():
    r = circuit()
    assert r.local_count==4
    assert "Split connection" in r.topics[0].title
    assert "U1.3" in r.topics[0].detail
    assert any("Multiple drivers" in t.title for t in r.topics)
    sda = next(t for t in r.topics if "pull-up" in t.title)
    assert "MCU" in r.evidence(sda) and "U2.1" not in r.evidence(sda)


def test_pullup_and_supply_conflict():
    r = circuit("(node (ref R1)(pin 2)) (node (ref U5)(pin 1)(pinfunction GND)(pintype power_in))")
    assert not any("pull-up" in t.title for t in r.topics)
    assert any("Supply and return" in t.title for t in r.topics)


def test_bypass_detected():
    tree = review.parse_sexp("""(export (nets
      (net (name VDD) (node (ref U1)(pin 1)(pintype power_in)) (node (ref C1)(pin 1)))
      (net (name GND) (node (ref C1)(pin 2)))))""")
    assert review.Review(tree,[]).local_count==0


@pytest.mark.parametrize("provider,body",[
    ("OpenAI",{"output":[{"content":[{"type":"output_text","text":"ok"}]}]}),
    ("Anthropic",{"content":[{"type":"text","text":"ok"}]}),
    ("Gemini",{"candidates":[{"content":{"parts":[{"text":"ok"}]}}]})])
def test_request(provider,body):
    with patch.object(review.http.client,"HTTPSConnection") as conn:
        client = conn.return_value
        response = client.getresponse.return_value
        response.status = 200
        response.read.return_value = json.dumps(body).encode()
        assert review.ask(provider,"example","private-key","why","R1.1")=="ok"
        method,path,data,headers = client.request.call_args.args
        assert method=="POST" and "private-key" not in path and b"private-key" not in data
        assert b"R1.1" in data and b"tools" not in data
        client.close.assert_called_once()


def test_reject_key_injection():
    with patch.object(review.http.client,"HTTPSConnection") as conn:
        with pytest.raises(ValueError):
            review.ask("OpenAI","test","secret\nX: value","question","evidence")
        conn.assert_not_called()


def test_provider_error_hides_response():
    with patch.object(review.http.client,"HTTPSConnection") as conn:
        response = conn.return_value.getresponse.return_value
        response.status = 401
        with pytest.raises(ValueError,match="401"):
            review.ask("Gemini","test","secret","question","evidence")
        response.read.assert_not_called()


def test_pullups_to_different_rails():
    tree = review.parse_sexp("""(export (nets
      (net (name /I2C_SCL) (node (ref R1)(pin 1)) (node (ref R2)(pin 1)))
      (net (name +3V3) (node (ref R1)(pin 2)))
      (net (name +5V) (node (ref R2)(pin 2)))))""")
    review_result = review.Review(tree,[])
    assert review_result.local_count==1
    assert "Multiple pull-up rails" in review_result.topics[0].title
    assert "R2 to +5V" in review_result.topics[0].detail
