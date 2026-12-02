"""The first real import has to survive a loose typing-extensions pin.

`from cellpy_mcp.errors import Refused` loads the MCP SDK. mcp 2.2's anyio
import needs `sentinel` from typing-extensions, and that name exists only in
4.16+. mcp's own floor (`>=4.13`) still allows 4.15, which raises
`ImportError` here. The bound in this package is what stops a resolver from
leaving 4.15 installed.
"""

from __future__ import annotations

from importlib.metadata import requires


def test_refused_imports():
    from cellpy_mcp.errors import Refused

    assert Refused.__name__ == "Refused"


def test_metadata_requires_typing_extensions_4_16():
    declared = requires("cellpy-mcp") or []
    assert any(
        requirement.split(";", 1)[0].strip() == "typing-extensions>=4.16"
        for requirement in declared
    )
