from jarvis.contracts import ExchangeSummary, TurnRecord
from jarvis.personality.owner_name import OwnerName
from jarvis.personality.time_sense import TimeSense
from jarvis.turns.turn_recorder import CUT_MARK

PARTS = {"system1": "reply", "interjection": "interjection", "agent_report": "agent report"}


class TranscriptLines:
    """Renders turns and their exchange summaries as the dated lines that memory readers read.

    Every line starts with its local date and time, `[YYYY-MM-DD HH:MM]`. An owner turn reads
    `<owner>: <text>`. An assistant turn reads `<name> [<part>]: <text>`, with the part named by
    its source: `reply` for System 1, `interjection` or `agent report`. A turn with a reflex opener
    reads two rows: `<name> [reflex]: <opener text>`, then `<name> [reply]:` with the words after
    the opener, omitted when no words follow. The bridge text leads the reply row. An interrupted
    reply ends in the cut mark `…`; a cut inside or after the opener ends the reflex row in it.
    An exchange summary reads `(<name>'s tools: <summary>)`, led by the time of its exchange.
    """

    def __init__(self, owner: OwnerName, name: str, time: TimeSense):
        self._owner = owner
        self._name = name
        self._time = time

    def owner_size(self, turns: int, chars: int) -> int:
        """Returns the characters the rows of `turns` owner turns take, each with its line break.

        `chars` is the sum of the lengths of their texts.
        """
        return chars + turns * (len(f"[{self._stamp(0.0)}] {self._owner_row('')}") + 1)

    def lines(self, turns: list[TurnRecord], exchanges: list[ExchangeSummary]) -> list[str]:
        """Returns the rows of each turn, each turn led by the summaries stamped before it.

        A summary stamped before the first turn leads the lines, and one stamped after the last
        turn follows them.
        """
        pending = sorted(exchanges, key=lambda exchange: exchange.ts)
        lines = []
        for turn in turns:
            while pending and pending[0].ts < turn.t_start:
                lines.append(self._tools_line(pending.pop(0)))
            stamp = self._stamp(turn.t_start)
            lines += [f"[{stamp}] {row}" for row in self._rows(turn)]
        lines += [self._tools_line(exchange) for exchange in pending]
        return lines

    def _stamp(self, ts: float) -> str:
        return f"{self._time.local(ts):%Y-%m-%d %H:%M}"

    def _rows(self, turn: TurnRecord) -> list[str]:
        if turn.speaker == "user":
            return [self._owner_row(turn.text)]
        rows = self._reply_rows(turn)
        if turn.was_interrupted and not rows[-1].endswith(CUT_MARK):
            rows[-1] += CUT_MARK
        return rows

    def _owner_row(self, text: str) -> str:
        return f"{self._owner.label}: {text}"

    def _reply_rows(self, turn: TurnRecord) -> list[str]:
        if not turn.opener_text:
            return [f"{self._name} [{PARTS[turn.source]}]: {turn.text}"]
        opener = turn.opener_text
        rest = turn.text.removeprefix(opener).strip()
        if rest == CUT_MARK:
            opener, rest = opener + CUT_MARK, ""
        rows = [f"{self._name} [reflex]: {opener}"]
        if rest:
            rows.append(f"{self._name} [reply]: {rest}")
        return rows

    def _tools_line(self, exchange: ExchangeSummary) -> str:
        return f"[{self._stamp(exchange.ts)}] ({self._name}'s tools: {exchange.summary})"
