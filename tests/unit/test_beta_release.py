"""Release regressions. Use an isolated profile and dummy secrets only."""
import json
from pathlib import Path
import sys
from types import ModuleType
from unittest.mock import patch

from kicad_agent.mcp.session import MCPSession


def test_plugin_persists_preferences_only(tmp_path,monkeypatch):
    monkeypatch.setenv("APPDATA",str(tmp_path))
    package = ModuleType("beta_plugin")
    package.__path__ = [str(Path(__file__).resolve().parents[2]/"plugin")]
    with patch.dict(sys.modules,{"beta_plugin":package}):
        from beta_plugin import config
        path = Path(config.get_config_file())
        path.write_text('{"anthropic_api_key":"old-example"}',encoding="utf8")
        assert "anthropic_api_key" not in config.load_config()
        config.save_config(dict(provider="gemini", model="sample", gemini_api_key="dummy",
                                anthropic_api_key="dummy",openai_api_key="dummy"))
        assert json.loads(path.read_text())==dict(provider="gemini",model="sample")
        assert config.load_config()["gemini_api_key"]=="dummy"
        config.save_config(dict(provider="gemini",model="sample"))
        assert "gemini_api_key" not in config.load_config()


def test_save_request_is_single_use(sample_sch_file):
    session = MCPSession()
    session.open_schematic(str(sample_sch_file))
    result = session.dispatch("save_schematic",{})
    rid = result["approval_request"]["request_id"]
    args = dict(request_id=rid,decision="deny")
    assert session.dispatch("approve_action",args)["code"]=="PERMISSION_DENIED"
    args["decision"]="allow"
    assert session.dispatch("approve_action",args)["code"]=="UNKNOWN_APPROVAL"
    assert session.dispatch("resolve_llm_approval",dict(approved="false"))["code"]=="INVALID_APPROVAL"


def test_snapshot_does_not_overwrite_json(tmp_path):
    p = tmp_path/"existing.json"
    p.write_bytes(b"existing")
    result = MCPSession().dispatch("save_session",{"path":str(p)})
    assert result["code"]=="FILE_EXISTS"
    assert p.read_bytes()==b"existing"

