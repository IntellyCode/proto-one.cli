import math
import re

from jarvis.contracts import (
    AgentChanged,
    ClauseStarted,
    ConversationStarted,
    Correction,
    Event,
    ListeningChanged,
    MindActivity,
    PartialTranscript,
    PlaybackChanged,
    ProposalResolved,
    QueueNoted,
    SdkRunRecorded,
    SpeechStarted,
    SpeechStopped,
    SystemStatusChanged,
    TranscriptionChanged,
    TurnProvisional,
    TurnRecord,
    TurnRecorded,
    TurnStateChanged,
    TurnWithdrawn,
    VadFrame,
    Word,
)
from jarvis.contracts.literals import SPEAKING_STATES as SPEAKING
from jarvis.ui.brain_state import NOTE_LIMIT, BrainState
from jarvis.ui.status_line import PENDING

DB_FLOOR = -60.0
WORD = re.compile(r"\s*\S+")


class BrainReducer:
    """Applies bus events to a `BrainState`.

    A microphone level enters the wave on a dBFS scale from `DB_FLOOR` (0) to full scale (1).
    Partials are kept with `show_partials` set; a voice user `TurnRecorded` closes the open
    utterances, so a late partial of a closed utterance stays hidden. Leaving the speaking states
    clears the written clause. A `ListeningChanged` sets the microphone mute and its reason. A
    `TranscriptionChanged` sets `transcribing` and clears every partial and provisional row; the
    utterances heard while it holds join `dictated`, and their partials and provisional turns stay
    off the screen, those that arrive after it ends included. An event that enters a function stamps
    its pulse: a user turn the responder, a tool call the hands and a delivered proposal the voice.
    A `ClauseStarted` appends the clause to `reply`, giving each earlier clause of unknown seconds
    the seconds it has played, and an idle `PlaybackChanged` empties it. A
    `MindActivity` sets `generating` and `tool_running`, a `PlaybackChanged` sets `playing`,
    an `AgentChanged` sets `agents` and keeps `running_agents`, `SpeechStarted` and `SpeechStopped`
    set `speech_active` and a
    `SystemStatusChanged` replaces the system's status. A `TurnProvisional` stores the utterance in
    `provisional` and hides its partials, a `TurnWithdrawn` moves the end time of its last word to
    `shown_until` and its
    partials show the words that start at or after that time, the next `TurnProvisional` of the
    utterance clears the time, and a voice user `TurnRecorded` removes every provisional utterance
    and shown time with the partials it closes. A voice user
    `TurnRecorded` with `utterance_open` keeps the utterance open and moves its shown time to the
    end of the turn, so the live partial shows the words after the turn. A `QueueNoted` appends to
    `notes`, which keeps the last `NOTE_LIMIT`.
    """

    def __init__(self, show_partials: bool) -> None:
        self._show_partials = show_partials

    def apply(self, state: BrainState, event: Event, now: float) -> None:
        """Updates `state` with `event`, which arrived at `now`."""
        match event:
            case VadFrame():
                state.wave.pop(0)
                state.wave.append(_level(event.rms))
                state.heard = True
                state.muted = event.muted
            case (
                PartialTranscript(utterance_id=utterance_id)
                | TurnProvisional(utterance_id=utterance_id)
            ) if state.transcribing or utterance_id in state.dictated:
                state.dictated.add(utterance_id)
            case PartialTranscript(utterance_id=utterance_id) if (
                self._show_partials
                and utterance_id not in state.closed
                and utterance_id not in state.provisional
            ):
                _live(state, utterance_id, event.text, event.words, event.corrections)
            case TurnProvisional(utterance_id=utterance_id):
                state.provisional[utterance_id] = event.text
                state.provisional_end[utterance_id] = event.end_ts
                state.shown_until.pop(utterance_id, None)
                state.partials.pop(utterance_id, None)
                state.partial_corrections.pop(utterance_id, None)
            case TurnWithdrawn(utterance_id=utterance_id):
                state.provisional.pop(utterance_id, None)
                end_ts = state.provisional_end.pop(utterance_id, None)
                if end_ts is not None:
                    state.shown_until[utterance_id] = end_ts
            case TranscriptionChanged(on=on):
                state.transcribing = on
                state.partials.clear()
                state.partial_corrections.clear()
                state.provisional.clear()
                state.provisional_end.clear()
                state.shown_until.clear()
            case MindActivity():
                state.generating = event.generating
                state.tool_running = event.tool
                if event.tool:
                    state.pulses["hands"] = now
            case AgentChanged():
                state.agents = event.running_count
                if event.core is None:
                    state.cores.pop(event.agent_id, None)
                else:
                    state.cores[event.agent_id] = event.core
                running = event.status in ("starting", "running")
                if running and event.agent_id not in state.running_agents:
                    state.running_agents.append(event.agent_id)
                elif not running and event.agent_id in state.running_agents:
                    state.running_agents.remove(event.agent_id)
            case QueueNoted():
                state.notes.append((now, event.kind, event.text))
                del state.notes[:-NOTE_LIMIT]
            case PlaybackChanged():
                state.playing = event.playing
                state.typing = event.typed
                if not event.playing:
                    state.reply = []
            case ClauseStarted(utterance_id=utterance_id):
                if utterance_id != state.reply_utterance:
                    state.reply = []
                    state.reply_utterance = utterance_id
                state.reply = [
                    (text, started, now - started if seconds is None else seconds)
                    for text, started, seconds in state.reply
                ]
                state.reply.append((event.text, now, event.seconds))
            case SpeechStarted():
                state.speech_active = True
            case SpeechStopped():
                state.speech_active = False
            case SystemStatusChanged(status=status):
                state.systems[status.system] = status
                if status.status not in PENDING:
                    state.reported_at[status.system] = now
            case ListeningChanged():
                state.user_muted = event.muted
                state.listen_reason = event.reason
                if event.muted:
                    state.partials.clear()
                    state.partial_corrections.clear()
            case TurnStateChanged(new=new):
                state.turn_state = new
                if new not in SPEAKING:
                    state.clause = None
            case TurnRecorded(record=record):
                _turn(state, record, now, event.utterance_open)
            case SdkRunRecorded(record=record):
                state.runs.append(record)
            case ProposalResolved(outcome="delivered"):
                state.pulses["voice"] = now
            case ConversationStarted():
                state.turns = 0


def _turn(state: BrainState, record: TurnRecord, now: float, utterance_open: bool) -> None:
    if record.speaker == "user":
        state.turns += 1
        state.user_ts = record.t_end
        state.pulses["responder"] = now
        if record.channel == "voice" and utterance_open:
            utterance_id = record.utterance_id
            state.provisional.pop(utterance_id, None)
            state.provisional_end.pop(utterance_id, None)
            state.shown_until[utterance_id] = record.t_end
            state.partials.pop(utterance_id, None)
            state.partial_corrections.pop(utterance_id, None)
        elif record.channel == "voice":
            state.closed.update(state.partials)
            state.closed.update(state.provisional)
            state.provisional.clear()
            state.shown_until.clear()
            state.provisional_end.clear()
            state.partials.clear()
            state.partial_corrections.clear()
    else:
        state.spoke_ts = record.t_end
    if record.latency_to_first_audio_ms is not None:
        state.latency_ms = record.latency_to_first_audio_ms
    if record.end_of_turn_mode is not None:
        state.end_mode = record.end_of_turn_mode


def _live(
    state: BrainState,
    utterance_id: str,
    text: str,
    words: list[Word],
    corrections: list[Correction],
) -> None:
    until = state.shown_until.get(utterance_id)
    cut = 0
    index = 0
    while until is not None and index < len(words) and words[index].start_ts < until:
        correction = next((c for c in corrections if c.start_ts == words[index].start_ts), None)
        if correction is None:
            match = WORD.match(text, cut)
            cut = len(text) if match is None else match.end()
            index += 1
            continue
        stop = text.find(" ", correction.end)
        cut = len(text) if stop < 0 else stop
        before = index
        while index < len(words) and words[index].end_ts <= correction.end_ts:
            index += 1
        index = max(index, before + 1)
    rest = text[cut:].lstrip()
    offset = len(text) - len(rest)
    if not rest:
        state.partials.pop(utterance_id, None)
        state.partial_corrections.pop(utterance_id, None)
        return
    state.partials[utterance_id] = rest
    state.partial_corrections[utterance_id] = [
        item.model_copy(update={"start": max(item.start - offset, 0), "end": item.end - offset})
        for item in corrections
        if item.end > offset
    ]


def _level(rms: float) -> float:
    if rms <= 0.0:
        return 0.0
    return min(1.0, max(0.0, 1.0 - 20.0 * math.log10(rms) / DB_FLOOR))
