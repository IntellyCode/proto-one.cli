import datetime

from jarvis.contracts import ExchangeSummary, TurnRecord
from jarvis.personality.owner_name import OwnerName
from jarvis.turns.turn_recorder import CUT_MARK

PARTS = {"system1": "reply", "interjection": "interjection", "agent_report": "agent report"}


class TranscriptLines:
    """Renders the turns of a conversation and its exchange summaries as the lines a pass reads.

    An owner turn reads `<owner>: <text>`. An assistant turn reads `<name> [<part>]: <text>`, with
    the part named by its source: `reply` for System 1, `interjection` or `agent report`. A turn
    with a reflex opener reads two rows: `<name> [reflex]: <opener text>`, then `<name> [reply]:`
    with the words after the opener, omitted when no words follow. When playback cut inside the
    opener or after it, the reflex row ends in the cut mark and no reply row follows. The bridge
    text leads the reply row.
    """

    def __init__(self, owner: OwnerName, name: str):
        self._owner = owner
        self._name = name

    def line(self, turn: TurnRecord) -> str:
        """Returns the rows of `turn` joined by line breaks, without time stamps."""
        return "\n".join(self._rows(turn))

    def lines(self, turns: list[TurnRecord], exchanges: list[ExchangeSummary]) -> list[str]:
        """Returns each turn's rows led by its time, each followed by the summaries before the next.

        The line of a turn carries the date when the day changes from the turn before it. A
        summary stamped before the first turn leads the lines, and one stamped after the last
        turn follows them.
        """
        pending = sorted(exchanges, key=lambda exchange: exchange.ts)
        lines = []
        day = None
        for turn in turns:
            while pending and pending[0].ts < turn.t_start:
                lines.append(self._tools_line(pending.pop(0)))
            moment = datetime.datetime.fromtimestamp(turn.t_start)
            stamp = moment.strftime("%H:%M" if moment.date() == day else "%Y-%m-%d %H:%M")
            day = moment.date()
            lines += [f"[{stamp}] {row}" for row in self._rows(turn)]
        lines += [self._tools_line(exchange) for exchange in pending]
        return lines

    def _rows(self, turn: TurnRecord) -> list[str]:
        if turn.speaker == "user":
            return [f"{self._owner.label}: {turn.text}"]
        if not turn.opener_text:
            words = " ".join(part for part in (turn.bridge_text, turn.text) if part)
            return [f"{self._name} [{PARTS[turn.source]}]: {words}"]
        opener = turn.opener_text
        rest = turn.text.removeprefix(opener).strip()
        if rest == CUT_MARK:
            opener, rest = opener + CUT_MARK, ""
        words = " ".join(part for part in (turn.bridge_text, rest) if part)
        rows = [f"{self._name} [reflex]: {opener}"]
        if words:
            rows.append(f"{self._name} [reply]: {words}")
        return rows

    def _tools_line(self, exchange: ExchangeSummary) -> str:
        return f"({self._name}'s tools: {exchange.summary})"
