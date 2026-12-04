"""Convenience entry: ``python -m arkbridge.mcp`` starts the MCP stdio server."""
from .mcp_server import serve

if __name__ == '__main__':
    serve()
