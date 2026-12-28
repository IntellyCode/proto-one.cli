"""Claude: the transcripts every client shares and the mind a scenario scripts."""

from tests.rig.steps import silent, write


async def _at_once():
    """Lets the query or the fork through."""


class FakeClaude:
    """Answers each query through the scenario's mind and keeps what happened.

    `mind(query)` returns the steps of a System 1 turn, `agent(query)` of an agent's turn and
    `passes(query)` of a one-shot session; each returns a list or a generator, which receives
    the text of each tool result.
    """

    def __init__(self):
        self.mind = lambda query: [silent()]
        self.agent = lambda query: [write("Done.")]
        self.passes = lambda query: [write("NOTHING NEW")]
        self.transcripts: dict[str, list[tuple]] = {}
        self.clients = []
        self.queries = []
        self.started: list[str] = []
        self.results: list[tuple] = []
        self.unreachable = False
        self.spent = False
        self.context_tokens: int | None = None
        self.disk = False
        self.before_query = _at_once
        self.before_fork = _at_once

    def answer(self, query):
        """The steps of the mind that `query`'s session belongs to."""
        match query.kind:
            case "system1":
                return self.mind(query)
            case "agent":
                return self.agent(query)
        return self.passes(query)

    def asked(self, holding: str = "") -> list:
        """The queries System 1 received whose context or prompt holds `holding`."""
        return [q for q in self.queries if q.kind == "system1" and holding in q.text]

    def session(self, kind: str):
        """The options of the latest client of `kind`."""
        return next(c.options for c in reversed(self.clients) if c.kind == kind)
