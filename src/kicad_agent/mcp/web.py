"""Stateless Streamable HTTP demo. Desktop sessions stay in the stdio server."""
from typing import Literal

from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations
from pydantic import Field


def make_mcp(engine, base_url):
    server = FastMCP("KiCad Agent", stateless_http=True, json_response=True,
                     instructions="Template demos only. No access to an open desktop project.")
    read = ToolAnnotations(readOnlyHint=True, openWorldHint=False)

    @server.tool(annotations=read)
    def list_templates() -> dict:
        """List the four supported circuit templates and limits."""
        return {"templates": ["NE555 LED flasher", "op-amp filter", "3.3 V LDO", "USB-C ESD"],
                "limits": "Fixed draft templates. Values and connectivity need manual review."}

    @server.tool(annotations=read)
    def example_project(project: Literal["orbit64", "regulator"]) -> dict:
        """Return a downloadable KiCad 10 example and the corresponding review documents."""
        filename = "Orbit64.zip" if project == "orbit64" else "regulator.zip"
        example = "orbit64" if project == "orbit64" else "regulators/5V"
        return {"project": project, "zip": base_url + "/downloads/" + filename,
                "review": "https://github.com/tad12e/Agnet_kicad/tree/main/examples/" + example,
                "status": "Unbuilt review project"}

    @server.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False,
                                             openWorldHint=False, idempotentHint=False))
    def synthesize_circuit(prompt: str = Field(min_length=1, max_length=1200)) -> dict:
        """Generate new draft files from a supported template. No changes to existing projects."""
        result = engine.synthesize(prompt)
        return {"template": result["circuit_name"], "review": "Inspect in KiCad before use.",
                "downloads": {k: base_url + v for k, v in result["downloads"].items()},
                "drc": result["drc"], "erc": result["erc"]}

    return server

