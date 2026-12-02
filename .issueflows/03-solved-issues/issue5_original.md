# Issue #5: mcp 2.2 needs typing-extensions>=4.16; undeclared pin breaks import

Source: https://github.com/cellpy/cellpy-mcp/issues/5

## Original issue text

`cellpy-mcp` 0.2.0 declares `mcp>=2.0` and does not pin `typing-extensions`.
Resolving installs mcp 2.2.0, whose anyio import needs `sentinel` from
typing-extensions 4.16+. mcp's own floor (`>=4.13`) still allows 4.15, and
`from cellpy_mcp.errors import Refused` then raises `ImportError`.

Spec: add `typing-extensions>=4.16` to `[project.dependencies]`, and a
one-line import smoke test.
