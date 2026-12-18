# contracts: shared data and interfaces

**Owns.** Records (`TurnRecord`, `ExchangeSummary`, ...), events (one per file, deriving from
`Event` with `ts` and `lossy`), ports (`typing.Protocol`, one per file), literals (`Role`,
`Effort`). Data crossing a package boundary is a pydantic model here.

**Tests.** `tests/contracts/` (5 files; `samples.py`).
