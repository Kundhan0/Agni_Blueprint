"""Entrypoint for `python -m src.mcp_server`."""

from src.mcp_server.server import run_stdio_server

if __name__ == "__main__":
    run_stdio_server()
