import math

from jarvis.contracts import (
    AgentChanged,
    ConversationStarted,
    Event,
    ListeningChanged,
    MindActivity,
    NoticeTold,
    PlaybackChanged,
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
)
from jarvis.ui.brain_state import NOTE_LIMIT, BrainState
from jarvis.ui.status_line import PENDING

DB_FLOOR = -60.0


class BrainReducer:
    """Applies bus events to a `BrainState`.

    A microphone level enters the wave on a dBFS scale from `DB_FLOOR` (0) to full scale (1).
    A `ListeningChanged` sets the microphone mute and its reason, and `TranscriptionChanged` sets
    `transcribing`. An event that enters a function stamps its pulse: a user turn the responder,
    a tool call the hands and a told notice the voice. A `MindActivity` sets `generating` and
    `tool_running`, a `PlaybackChanged` sets `playing` and `typing`, an `AgentChanged` sets
    `agents` and keeps `running_agents`, `SpeechStarted` and `SpeechStopped` set `speech_active`
    and a `SystemStatusChanged` replaces the system's status. A `TurnProvisional` adds the
    utterance to `provisional`, and a `TurnWithdrawn` or a voice user `TurnRecorded` removes it.
    A `QueueNoted` appends to `notes`, which keeps the last `NOTE_LIMIT`.
    """

    def apply(self, state: BrainState, event: Event, now: float) -> None:
        """Updates `state` with `event`, which arrived at `now`."""
        match event:
            case VadFrame():
                state.wave.pop(0)
                state.wave.append(_level(event.rms))
                state.heard = True
                state.muted = event.muted
            case TurnProvisional(utterance_id=utterance_id):
                state.provisional.add(utterance_id)
            case TurnWithdrawn(utterance_id=utterance_id):
                state.provisional.discard(utterance_id)
            case TranscriptionChanged(on=on):
                state.transcribing = on
                state.provisional.clear()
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
            case TurnStateChanged(new=new):
                state.turn_state = new
            case TurnRecorded(record=record):
                _turn(state, record, now)
            case SdkRunRecorded(record=record):
                state.runs.append(record)
            case NoticeTold():
                state.pulses["voice"] = now
            case ConversationStarted():
                state.turns = 0


def _turn(state: BrainState, record: TurnRecord, now: float) -> None:
    if record.speaker == "user":
        state.turns += 1
        state.user_ts = record.t_end
        state.pulses["responder"] = now
        if record.channel == "voice":
            state.provisional.clear()
    else:
        state.spoke_ts = record.t_end
    if record.latency_to_first_audio_ms is not None:
        state.latency_ms = record.latency_to_first_audio_ms
    if record.end_of_turn_mode is not None:
        state.end_mode = record.end_of_turn_mode


def _level(rms: float) -> float:
    if rms <= 0.0:
        return 0.0
    return min(1.0, max(0.0, 1.0 - 20.0 * math.log10(rms) / DB_FLOOR))
