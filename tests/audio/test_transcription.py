import asyncio

import pytest

from jarvis.audio.transcription import REFUSAL, Transcription
from jarvis.bus import EventBus
from jarvis.contracts import (
    FinalTranscript,
    ListeningChanged,
    NameHit,
    Token,
    TranscriptionChanged,
    TranscriptionToggleRequested,
    Word,
)
from tests.turns.fakes import settle


class FakeListening:
    """The listening gate's transcription side: records how the gate closes and opens."""

    def __init__(self):
        self.calls: list[str] = []
        self.muted = False

    def mute_for_transcription(self):
        """Records a close at once."""
        self.calls.append("close now")

    def request_mute(self, reason: str):
        """Records a close at the end of the reply."""
        self.calls.append(f"close after reply ({reason})")

    def name_heard(self):
        """Records an opening by the name."""
        self.calls.append("open by name")


class FakeSpeechInput:
    """Records the transcribing switch and the abandons, and admits names as configured."""

    def __init__(self):
        self.transcribing: list[bool] = []
        self.abandoned = 0
        self.admits = True

    def set_transcribing(self, on: bool):
        """Records the switch."""
        self.transcribing.append(on)

    def abandon(self):
        """Counts the abandon."""
        self.abandoned += 1

    def name_admitted(self, hit: NameHit) -> bool:
        """Returns the configured verdict."""
        return self.admits


class FakeGate:
    """`NameGate` that hits on a token reading ` Jarvis,`."""

    def match(self, tokens: list[Token], source: str = "streaming") -> NameHit | None:
        """Returns a hit when the name with its comma is among the tokens."""
        for token in tokens:
            if token.text == " Jarvis,":
                return NameHit(
                    token="Jarvis",
                    start_ts=token.start_ts,
                    end_ts=token.end_ts,
                    sentence_start_ts=token.start_ts,
                    keep_start_ts=token.start_ts,
                    confidence=1.0,
                )
        return None


def piece(*words: str, at: float = 0.0) -> FinalTranscript:
    tokens = [
        Token(text=f" {word}", start_ts=at + index, end_ts=at + index + 0.5, confidence=1.0)
        for index, word in enumerate(words)
    ]
    return FinalTranscript(
        ts=0.0,
        utterance_id="U-1",
        text=" ".join(words),
        raw_text=" ".join(words),
        words=[
            Word(text=word, start_ts=at + index, end_ts=at + index + 0.5, confidence=1.0)
            for index, word in enumerate(words)
        ],
        tokens=tokens,
        corrections=[],
        t_start=at,
        t_end=at + len(words),
        mean_confidence=1.0,
    )


class Setup:
    """A `Transcription` over fakes, with the pastes and the published changes it makes."""

    def __init__(self, bus: EventBus):
        self.bus = bus
        self.listening = FakeListening()
        self.speech_in = FakeSpeechInput()
        self.pasted: list[str] = []
        self.copied: list[str] = []
        self.accept = True
        self.flushed = 0
        self.changes = bus.subscribe(TranscriptionChanged)
        self.mode = Transcription(
            bus,
            lambda: self.listening,
            lambda: self.speech_in,
            self.paste,
            self.copy,
            self.flush,
            FakeGate(),
            30.0,
            "Denis",
        )

    async def paste(self, words: str) -> bool:
        """Records the pasted words and answers whether they went in."""
        await asyncio.sleep(0)
        self.pasted.append(words)
        return self.accept

    async def copy(self, text: str):
        """Records the clipboard's collection."""
        self.copied.append(text)

    async def flush(self):
        """Counts the flush of the open utterance."""
        self.flushed += 1

    async def changed(self) -> list[tuple[bool, str]]:
        """Returns the changes published since the previous call."""
        await settle()
        subscription, self.changes = self.changes, self.bus.subscribe(TranscriptionChanged)
        subscription.close()
        return [(event.on, event.source) async for event in subscription]


@pytest.fixture
async def setup():
    bus = EventBus(asyncio.get_running_loop())
    setup = Setup(bus)
    task = asyncio.create_task(setup.mode.run())
    await settle()
    yield setup
    task.cancel()


async def test_the_key_starts_the_mode_on_the_ordinary_path_and_closes_the_gate(setup):
    setup.bus.publish(TranscriptionToggleRequested(ts=0.0))
    assert await setup.changed() == [(True, "key")]
    assert setup.mode.on
    assert setup.listening.calls == ["close now"]
    assert setup.speech_in.transcribing == [True]


async def test_the_key_again_returns_to_the_muted_path_with_the_gate_closed(setup):
    setup.bus.publish(TranscriptionToggleRequested(ts=0.0))
    setup.bus.publish(TranscriptionToggleRequested(ts=1.0))
    assert await setup.changed() == [(True, "key"), (False, "key")]
    assert setup.speech_in.transcribing == [True, False]
    assert setup.flushed == 1
    assert setup.listening.calls == ["close now"]


async def test_each_piece_pastes_in_order_with_one_trailing_space(setup):
    setup.mode.enable("key")
    assert setup.mode.take(piece("First", "sentence.")) is None
    assert setup.mode.take(piece("Second", "one,", "uh")) is None
    await settle()
    assert setup.pasted == ["First sentence. ", "Second one, uh "]


async def test_an_editable_field_gets_the_paste(setup):
    setup.mode.enable("key")
    setup.mode.take(piece("In", "the", "field."))
    await settle()
    assert setup.pasted == ["In the field. "]
    assert setup.copied == []


async def test_pieces_with_no_editable_field_append_to_the_collection(setup):
    setup.mode.enable("key")
    setup.accept = False
    setup.mode.take(piece("First", "thought.", at=0.0))
    setup.mode.take(piece("Second", "one.", at=10.0))
    await settle()
    assert setup.copied == ["First thought. ", "First thought. Second one. "]


async def test_speech_after_the_quiet_period_starts_a_fresh_collection(setup):
    setup.mode.enable("key")
    setup.accept = False
    setup.mode.take(piece("Old", "note.", at=0.0))
    setup.mode.take(piece("New", "note.", at=40.0))
    await settle()
    assert setup.copied == ["Old note. ", "New note. "]


async def test_the_name_ends_the_mode_and_its_piece_goes_to_jarvis(setup):
    setup.mode.enable("key")
    assert setup.mode.take(piece("Jarvis,", "fix", "that.")) == 0
    await settle()
    assert setup.pasted == []
    assert not setup.mode.on
    assert setup.listening.calls == ["close now", "open by name"]
    assert await setup.changed() == [(True, "key"), (False, "unmute")]


async def test_a_name_the_foreground_gate_refuses_is_pasted(setup):
    setup.mode.enable("key")
    setup.speech_in.admits = False
    assert setup.mode.take(piece("Jarvis,", "the", "film.")) is None
    await settle()
    assert setup.pasted == ["Jarvis, the film. "]
    assert setup.mode.on


async def test_an_opening_of_the_gate_ends_the_mode_as_an_unmute(setup):
    setup.mode.enable("key")
    setup.bus.publish(ListeningChanged(ts=0.0, muted=False, reason="owner"))
    assert await setup.changed() == [(True, "key"), (False, "unmute")]
    assert not setup.mode.on


async def test_the_tool_starts_the_mode_as_the_gate_closes(setup):
    async def owner() -> bool:
        return True

    (tool,) = setup.mode.tools(owner)
    answer = await tool.handler({})
    assert tool.name == "transcribe"
    assert answer["content"][0]["text"].startswith("Transcription starts")
    assert setup.listening.calls == ["close after reply (transcribe)"]
    assert await setup.changed() == []
    setup.bus.publish(ListeningChanged(ts=0.0, muted=True, reason="transcribe"))
    assert await setup.changed() == [(True, "tool")]
    assert setup.speech_in.transcribing == [True]


async def test_another_voice_gets_the_refusal(setup):
    async def guest() -> bool:
        return False

    (tool,) = setup.mode.tools(guest)
    answer = await tool.handler({})
    assert answer["content"][0]["text"] == REFUSAL.format(owner="Denis")
    assert not setup.mode.on
    assert await setup.changed() == []


async def test_noise_with_no_words_leaves_the_collection_and_its_timer(setup):
    setup.mode.enable("key")
    setup.accept = False
    setup.mode.take(piece("Kept", "note.", at=0.0))
    assert setup.mode.take(piece(at=20.0)) is None
    setup.mode.take(piece("Still", "kept.", at=29.0))
    assert setup.mode.take(piece(at=60.0)) is None
    setup.mode.take(piece("Fresh", "start.", at=65.0))
    await settle()
    assert setup.copied == ["Kept note. ", "Kept note. Still kept. ", "Fresh start. "]


async def test_the_words_before_the_name_paste_and_his_turn_starts_at_it(setup):
    setup.mode.enable("key")
    assert setup.mode.take(piece("Best", "regards.", "Jarvis,", "send", "it.")) == 2
    await settle()
    assert setup.pasted == ["Best regards. "]
    assert not setup.mode.on


async def test_the_tool_starts_at_once_when_jarvis_is_muted_already(setup):
    async def owner() -> bool:
        return True

    setup.listening.muted = True
    (tool,) = setup.mode.tools(owner)
    await tool.handler({})
    assert setup.mode.on
    assert setup.listening.calls == ["close now"]
    assert await setup.changed() == [(True, "tool")]


async def test_the_key_puts_the_collection_in_once_where_a_field_takes_it(setup):
    setup.mode.enable("key")
    setup.accept = False
    setup.mode.take(piece("Kept", "for", "later.", at=0.0))
    await settle()
    setup.accept = True
    setup.mode.disable("key")
    await settle()
    assert setup.pasted[-1] == "Kept for later. "
    assert setup.pasted.count("Kept for later. ") == 2
    setup.mode.enable("key")
    setup.mode.disable("key")
    await settle()
    assert setup.pasted.count("Kept for later. ") == 2


async def test_the_key_leaves_the_collection_on_the_clipboard_where_no_field_takes_it(setup):
    setup.mode.enable("key")
    setup.accept = False
    setup.mode.take(piece("Kept", "for", "later.", at=0.0))
    await settle()
    setup.mode.disable("key")
    await settle()
    assert setup.copied == ["Kept for later. "]
    assert setup.pasted == ["Kept for later. ", "Kept for later. "]
