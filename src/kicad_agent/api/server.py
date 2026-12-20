"""Loopback website and Streamable HTTP MCP. Run python src/kicad_agent/api/server.py."""
import os
import re
import sys
from pathlib import Path

from flask import Flask, abort, jsonify, request, send_from_directory
from starlette.middleware.wsgi import WSGIMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware
import uvicorn

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'src'))
from kicad_agent.api.engine import CircuitSynthesisEngine
from kicad_agent.mcp.web import make_mcp

SITE = ROOT / "website"
app = Flask(__name__, static_folder=None)
app.config["MAX_CONTENT_LENGTH"] = 16384
engine = CircuitSynthesisEngine()


@app.get("/")
def index():
    return send_from_directory(SITE, "index.html")


@app.get("/<name>")
def page_asset(name):
    if name not in ("clay.css", "clay.js"):
        abort(404)
    return send_from_directory(SITE, name)


@app.get("/assets/<name>")
def assets(name):
    return send_from_directory(SITE / "assets", name)


@app.get("/downloads/<name>")
def downloads(name):
    return send_from_directory(SITE / "downloads", name, as_attachment=True)


@app.get("/api/status")
def status():
    return jsonify(status="online", transport="streamable-http", desktop_access=False,
                   available_presets=["ne555", "opamp_filter", "ap2112k", "usbc_esd"])


@app.post("/api/synthesize")
def synthesize():
    data = request.get_json(silent=True)
    prompt = data.get("prompt") if isinstance(data, dict) else None
    if not isinstance(prompt, str) or not 1 <= len(prompt.strip()) <= 1200:
        return jsonify(error="Enter a circuit description of up to 1200 characters."), 400
    try:
        return jsonify(success=True, **engine.synthesize(prompt.strip()))
    except ValueError:
        return jsonify(error="Choose one of the four supported templates."), 422
    except Exception:
        app.logger.exception("Synthesis failed")
        return jsonify(error="Generation failed. Check the KiCad installation."), 500


@app.get("/api/download/<job_id>/<filename>")
def artifact(job_id, filename):
    if not re.fullmatch(r"job_[0-9]+_[0-9a-f]{32}", job_id):
        abort(404)
    if filename not in ("circuit.kicad_sch", "circuit.kicad_pcb"):
        abort(404)
    return send_from_directory(Path(engine.output_dir) / job_id, filename, as_attachment=True)


def create_app(port):
    mcp = make_mcp(engine, f"http://127.0.0.1:{port}")
    web = mcp.streamable_http_app()
    web.mount("/", WSGIMiddleware(app))
    return TrustedHostMiddleware(web, allowed_hosts=["localhost", "127.0.0.1"])


def run_server(port=None):
    port = int(port or os.environ.get("PORT", 8080))
    uvicorn.run(create_app(port), host="127.0.0.1", port=port, proxy_headers=False)


if __name__ == "__main__":
    run_server()

