"""A tiny connected app for the tests, run as a real separate process."""

import sys

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

app = MCPServer("notes")
notes = ["Buy milk"]


@app.tool(annotations=ToolAnnotations(read_only_hint=True))
def find_notes(word: str) -> str:
    """Search the notes."""
    return "\n".join(n for n in notes if word.lower() in n.lower()) or "none"


@app.tool()
def add_note(text: str, tags: list[str] | None = None) -> str:
    """Add a note."""
    notes.append(text)
    return f"Added {text} {tags or ''}"


@app.tool(annotations=ToolAnnotations(read_only_hint=True))
def crash() -> str:
    """Stop the server."""
    import os

    os._exit(1)


if __name__ == "__main__":
    app.run(sys.argv[1] if len(sys.argv) > 1 else "stdio")
