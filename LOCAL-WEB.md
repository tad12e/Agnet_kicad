# KiCad Agent local preview

Run these commands from the repository root in PowerShell with Python 3.13 and KiCad 10 installed.

```powershell
python -m pip install -e ".[web]"
python -B src/kicad_agent/api/server.py
```

Open [the website](http://127.0.0.1:8080/). The Streamable HTTP URL for an HTTP-capable client on this computer is `http://127.0.0.1:8080/mcp`. Set the PORT environment variable before starting to use another port. Run the following check in a second terminal, replacing 8080 if needed.

```powershell
python -B scripts/check_web_mcp.py 8080
```

The smoke test lists the three demo tools, fetches an example, generates an NE555 draft and downloads the schematic and board. The service binds to loopback only. It has no authentication and is intended for a trusted local machine. Keep it off public networks. Remote ChatGPT and Claude connections require a separate deployment or supported private tunnel.

The HTTP demo never connects to the desktop IPC session. Generated files are in the server account's temporary directory under kicad-agent-jobs and persist until cleaned up. Anyone with the download URL and local access can read that draft. Use the separate stdio server in the README for local project editing.

## Design limits

The four templates are experiments. The NE555 draft has known KiCad findings. Op-amp, LDO and USB-C outputs include incomplete schematic symbols and routing. Treat them as previews. An unavailable check means no usable report was returned. DRC totals include unconnected items and schematic parity differences. See examples/orbit64 and examples/regulators for reviewed examples.

## KiCad plugin

Run `python -B scripts/build_pcm.py` to refresh the ZIP in website/downloads. In KiCad 10, choose Plugin and Content Manager → Install from File. Select kicad-agent.zip and restart KiCad. In PCB Editor, open a board and run KiCad AI Copilot under External Plugins. Inspect board offline works without a key. Testing Orbit64 should return 149 footprints, 420 pads and six layers.

The optional AI chat uses a provider SDK in KiCad's Python environment. Gemini needs openai and Anthropic needs anthropic. Keys entered in Copilot settings stay in the current KiCad process. The Inspector's AI Review uses HTTPS directly. See [Inspector setup](INSPECTOR.md).
