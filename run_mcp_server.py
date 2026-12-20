import sys
import os

# Ensure unbuffered stdio for fast, reliable MCP JSON-RPC communication
sys.stdout.reconfigure(line_buffering=True)
sys.stdin.reconfigure(line_buffering=True)

src_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "src")
if src_dir not in sys.path:
    sys.path.insert(0, src_dir)

from kicad_agent.mcp.server import main

if __name__ == "__main__":
    main()

