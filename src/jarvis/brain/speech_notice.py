from html import escape

from jarvis.brain.speech_line import SpeechLine
from jarvis.personality.owner_name import OwnerName

HELD_WORDS = 8


class SpeechNotice:
    """The words System 1 reads about its `speak` calls.

    `result()` is the handler's answer to a call: `queued as S3`, or `held as S4` with the reason
    System 1 chose to hear the owner out first. `render()` returns one `<task-notification>`
    block per cut or held line, in the shape the CLI uses for a finished task: its `task-id` is
    the speech id, its `tool-use-id` the id of the `speak` call, its `status` `stopped`, and its
    `summary` says where the line stopped, or that it was held, its first `HELD_WORDS` words and
    that it can be repeated. A line cut
    while its call was still being written never reached the session; its block carries the
    status and a summary naming the spoken words. The owner is named by `owner.label` at the
    time of use.
    """

    def __init__(self, owner: OwnerName) -> None:
        self._owner = owner

    def result(self, line: SpeechLine) -> str:
        """Returns the answer to the call that opened `line`."""
        if line.status == "held":
            name = self._owner.label
            return f"held as {line.id}: {name} is speaking, so you chose to hear {name} out first"
        return f"queued as {line.id}"

    def unknown(self, repeat_of: str | None) -> str:
        """Returns the error for a call that repeats no known line or carries no text."""
        if repeat_of is None:
            return "speak takes a text or the id of a line to repeat"
        return f"No line {repeat_of}"

    def render(self, lines: list[SpeechLine]) -> str:
        """Returns the notification blocks of `lines`, one per line, joined by newlines."""
        return "\n".join(self._block(line) for line in lines)

    def _block(self, line: SpeechLine) -> str:
        name = self._owner.label
        if line.text is None:
            heard = escape(line.spoken, quote=False)
            where = f'stopped after "{heard}"' if heard else "stopped before a word of it played"
            return (
                "<task-notification>\n"
                "<status>stopped</status>\n"
                f"<summary>You began a line and {where} to hear {name} out</summary>\n"
                "</task-notification>"
            )
        if line.status == "cut":
            heard = escape(line.spoken, quote=False)
            where = f'stopped after "{heard}"' if heard else "stopped before a word of it played"
            summary = f"Speech {line.id} {where}: you paused to hear {name} out"
        else:
            start = escape(" ".join(line.text.split()[:HELD_WORDS]), quote=False)
            summary = (
                f'Speech {line.id} held, it began "{start}": you chose to hear {name} out first; '
                f"repeat {line.id} when it still fits"
            )
        return (
            "<task-notification>\n"
            f"<task-id>{line.id}</task-id>\n"
            f"<tool-use-id>{line.tool_use_id}</tool-use-id>\n"
            "<status>stopped</status>\n"
            f"<summary>{summary}</summary>\n"
            "</task-notification>"
        )
