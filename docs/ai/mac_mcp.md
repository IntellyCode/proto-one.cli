# mac_mcp: the Mac tools as a stdio MCP server

**Owns.** `MacMcpServer` and `MacMcpConfig`: the `mac` tools served over stdio for any MCP client
(`python -m jarvis.mac_mcp`, script `jarvis-mac-mcp`); send tools carry `destructiveHint` and the
`confirm` code of `SendApproval`. D-485.

**Tests.** `tests/mac_mcp/` (2 files).

**Serving.** `MacTools.tools()` in one `Toolset` without a time limit; its paths pass one `Access`
over the config's folders and deny list (D-580).
