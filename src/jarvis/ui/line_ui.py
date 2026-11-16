import asyncio
import sys
import time
from collections.abc import Callable

from prompt_toolkit import PromptSession, print_formatted_text
from prompt_toolkit.application import get_app
from prompt_toolkit.formatted_text import FormattedText
from prompt_toolkit.patch_stdout import patch_stdout
from prompt_toolkit.styles import Style

from jarvis.bus import EventBus
from jarvis.bus.subscription import Subscription
from jarvis.config.ui_config import UiConfig
from jarvis.contracts import (
    HeartbeatTicked,
    MaintenanceFinished,
    PartialTranscript,
    SpeakerCorrected,
    StopRequested,
    TurnRecord,
    TurnRecorded,
    TurnView,
    UserTextSubmitted,
    WorkerEvent,
)
from jarvis.ui.status_line import HOLDING_STATES
from jarvis.ui.transcript_printer import TranscriptPrinter

PROMPT = "> "
REFRESH_S = 0.5
HOLDING_CUE = " …holding"
STYLE = Style.from_dict(
    {
        "partial": "ansibrightblack italic",
        "listening": "ansibrightblack",
        "corrected": "ansigreen bold",
    }
)


class LineUI:
    """The line terminal: a prompt line, the transcript above it and the status line below.

    A non-empty line publishes `UserTextSubmitted`; an empty line publishes
    `StopRequested(source="key")`; Ctrl-D or Ctrl-C ends the run. Every event the transcript
    printer formats prints above the prompt. With `show_partials` set, the partial transcript of
    the open utterances is one dim line directly above the prompt, redrawn on each
    `PartialTranscript` and cut to the terminal width; each corrected span carries the
    `corrected` class, and the line ends in `…holding` while `turn()`
    is paused or thinking. A voice user `TurnRecorded` closes those utterances and clears the
    line, and the final prints above the prompt with its corrected spans styled. With
    `status_line` set, `status()` renders as the bottom toolbar every 0.5 s.
    """

    def __init__(
        self,
        bus: EventBus,
        config: UiConfig,
        status: Callable[[], str],
        turn: Callable[[], TurnView],
    ) -> None:
        self._bus = bus
        self._config = config
        self._status = status
        self._turn = turn
        self._printer = TranscriptPrinter()
        self._partials: dict[str, PartialTranscript] = {}
        self._closed: set[str] = set()

    def write(self, text: str) -> None:
        """Prints one clause of Jarvis's speech."""
        print(self._printer.spoken(text))

    def show_history(self, records: list[TurnRecord]) -> None:
        """Prints the earlier turns of the conversation, oldest first."""
        for record in records:
            print(f"{self._printer.speaker(record)}: {record.text}")

    async def run(self) -> None:
        """Reads lines until Ctrl-D or Ctrl-C, printing the transcript meanwhile."""
        session: PromptSession[str] = PromptSession(
            bottom_toolbar=self._status if self._config.status_line else None,
            refresh_interval=REFRESH_S,
            style=STYLE,
        )
        subscription = self._bus.subscribe(
            TurnRecorded,
            PartialTranscript,
            WorkerEvent,
            HeartbeatTicked,
            MaintenanceFinished,
            SpeakerCorrected,
        )
        with patch_stdout():
            printer = asyncio.create_task(self._print(subscription, session))
            try:
                while True:
                    try:
                        line = await session.prompt_async(self._message)
                    except (EOFError, KeyboardInterrupt):
                        return
                    text = line.strip()
                    if text:
                        self._bus.publish(UserTextSubmitted(ts=time.time(), text=text))
                    else:
                        self._bus.publish(StopRequested(ts=time.time(), source="key"))
            finally:
                printer.cancel()
                subscription.close()

    def _message(self) -> FormattedText:
        if not self._partials:
            return FormattedText([("", PROMPT)])
        cue = HOLDING_CUE if self._turn().state in HOLDING_STATES else ""
        width = get_app().output.get_size().columns - len(cue)
        segments: list[tuple[str, str]] = []
        for partial in self._partials.values():
            if segments:
                segments.append(("", " "))
            segments.extend(self._printer.segments(partial.text, partial.corrections))
        line = self._printer.partial_segments(segments, width)
        fragments = [(style or "class:partial", text) for style, text in line]
        return FormattedText([*fragments, ("class:listening", cue), ("", "\n" + PROMPT)])

    def _print_final(self, record: TurnRecord) -> None:
        fragments: list[tuple[str, str]] = [
            ("", "You: "),
            *self._printer.segments(record.text, record.corrections),
        ]
        if sys.stdout.isatty():
            print_formatted_text(FormattedText(fragments), style=STYLE)
        else:
            print("".join(text for _, text in fragments))

    async def _print(self, subscription: Subscription, session: PromptSession[str]) -> None:
        async for event in subscription:
            match event:
                case PartialTranscript(utterance_id=utterance_id) if (
                    self._config.show_partials and utterance_id not in self._closed
                ):
                    self._partials[utterance_id] = event
                    session.app.invalidate()
                case TurnRecorded(record=record) if (
                    record.speaker == "user" and record.channel == "voice"
                ):
                    self._closed.update(self._partials)
                    self._partials.clear()
                    session.app.invalidate()
                    self._print_final(record)
                    continue
            line = self._printer.format(event)
            if line is not None:
                print(line)
