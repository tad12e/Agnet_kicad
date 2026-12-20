"""Configuration storage for KiCad AI Agent plugin."""

import json
import os
from typing import Any, Dict


def get_config_dir() -> str:
    base = os.environ.get("APPDATA") or os.path.expanduser("~")
    cfg_dir = os.path.join(base, "kicad_ai_agent")
    os.makedirs(cfg_dir, exist_ok=True)
    return cfg_dir


def get_config_file() -> str:
    return os.path.join(get_config_dir(), "config.json")


# Transient overrides are available to this KiCad process only.
_SESSION = {}
_KEYS = ("gemini_api_key","anthropic_api_key","openai_api_key")


def load_config() -> Dict[str, Any]:
    prefs = {"provider":"gemini","model":"gemini-2.5-flash"}
    try:
        with open(get_config_file(), encoding="utf8") as stream:
            data = json.load(stream)
        if isinstance(data,dict):
            for k in prefs:
                if isinstance(data.get(k),str):
                    prefs[k] = data[k]
    except (OSError,ValueError):
        pass
    return dict(prefs, **_SESSION)


def save_config(cfg: Dict[str, Any]) -> None:
    from pathlib import Path
    from .inspector_support import write_file
    prefs = {k:cfg[k] for k in ("provider","model") if isinstance(cfg.get(k),str)}
    write_file(Path(get_config_file()),json.dumps(prefs,indent=2))
    _SESSION.clear()
    _SESSION.update({k:cfg[k] for k in _KEYS if cfg.get(k)})
