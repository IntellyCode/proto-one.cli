# tools: what a tool is, how it is served, which paths it touches

**Owns.** A leaf package (it imports the SDK and contracts, nothing else of Jarvis): `Act`,
`Args`, `Tool`, `Toolset`, `Access`, `SendApproval`, `reply.text`.

**Contract.** `Tool(name, description, schema, act, run, agents=False, reads=False)` states what a
tool does, beside its definition. `Toolset(tools, timeout_s)` wraps each once: time limit, error
sentence with `is_error`, one `Tool returned:` log line; `server(name, *acts)`, `names(*acts)`,
`for_agents()`. `Access(read, write, closed, data_dir, open_folder, cwd)` answers
`read_reason(path)` and `write_reason(path)` (None = open), `glob_reason` and `cli_rules()`.

**The act** (D-580) decides what a session holds, in `ClaudeGateway` alone:

| act | does | `safe` | `auto` |
|---|---|---|---|
| `LOOK` | reads, moves a view, keeps Jarvis's own memory, intentions, agents | served | approved |
| `CHANGE` | changes something of his he can change back | absent | approved |
| `JUDGED` | deletes, runs code, calls | absent | classifier |
| `SEND` | leaves in his name: preview and code, then the send | absent | classifier |

`agents=True` puts a `LOOK` or `CHANGE` tool in the agents' hands. `reads=True` marks a `LOOK`
tool whose calls may run side by side (the CLI reads `readOnlyHint` as concurrency-safe, so a tool
that moves a view or writes memory leaves it unset). A tool above `CHANGE` with `agents=True`, and
a `SEND` tool whose schema lacks `confirm`, refuse to build, and so does a `Toolset` with two tools
of one name.

**Arguments.** `schema` is an `Args` subclass or a JSON schema dict. An `Args` class states each
field once (description, default, limits); the model reads `served_schema()`, `run` receives the
instance, a wrong field answers one sentence naming it, and `model_fields_set` names the fields the
call gave. A dict schema hands `run` the call's dictionary. `run` returns a string or an MCP
result.

**Adding a tool.** Write the `Args` class, one method and one entry in the set's `tools()`
([mac](mac.md)):

```python
Tool("reminder_flag", "Flags a reminder.", Flag, Act.CHANGE, self._flag, agents=True)
```

Raise `ValueError` for a refusal; ask `readable`/`writable` for every path argument. A `SEND` tool
passes its preview, its send and every argument that shapes it (`args.model_dump()`) to
`SendApproval.send`, which binds the code to them all, and gets a row in `SENDS`
(`tests/mac/test_mac_tools.py`). Give every served tool a row in
`tests/scenarios/test_permissions.py`.

**Paths.** A path is open inside a read (write) folder, outside every closed pattern, and outside
the data folder except its one open folder (`data/workspace` in the run's rules); that last rule is judged at each call. The folder-policy
hook, the Mac tools, `jarvis.mac_mcp` and the settings file ask one `Access`. The settings file is
written from `cli_rules()` at every session open. A `Grep` or `Glob` over a parent of a closed path
passes the hook, and the CLI turns its `Read` deny rules into ripgrep exclusion globs for that walk
(bundled CLI 2.1.319, read from the binary; patterns holding `[` get no exclusion).

**Tests.** `tests/tools/test_access.py`, `test_toolset.py`, `test_send_approval.py`;
`tests/scenarios/test_permissions.py`, `test_paths.py`, `test_tools.py`.
