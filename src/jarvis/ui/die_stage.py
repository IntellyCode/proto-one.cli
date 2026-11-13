from collections.abc import Iterable

from jarvis.contracts import SystemStatus
from jarvis.ui.brain_state import BrainState
from jarvis.ui.status_line import ENDING, PENDING, loading

LABEL = 1
ENCLOSURE = 2
LIT = 3
STAGE_S = 0.3
DOWN = frozenset({"closed", "failed"})
BLOCK_SYSTEMS = {
    "database": "memory",
    "lexicon": "ear",
    "vad": "ear",
    "smart_turn": "ear",
    "parakeet": "ear",
    "microphone": "ear",
    "embedder": "ear",
    "pocket_tts": "voice",
    "qwen_tts": "voice",
    "mind": "responder",
    "reflection": "responder",
    "heartbeat": "pulse",
    "vision": "eye",
    "maintenance": "sleep",
    "workers": "hands",
}

type Stages = tuple[dict[str, int], frozenset[str]]


def stages(state: BrainState, functions: Iterable[str], now: float) -> Stages:
    """Returns the stage of every function's blocks and the functions that are dark.

    A function owns the systems that `BLOCK_SYSTEMS` maps to it. While the mind or
    the microphone loads, a function with no system that reported has stage 0, one with a system
    that reported has `LABEL`, and one whose systems all reported `STAGE_S` ago has `ENCLOSURE`;
    the ear stays at stage 0 until the microphone reports. Once the mind and the
    microphone report, every function is `LIT`. While Jarvis closes, every function is `LIT`
    and a function is dark when all of its systems are closed or failed; a function that owns no
    system goes dark when every registered system is down. Outside the closing phase a function
    is dark while a system it owns has failed.
    """
    owned: dict[str, list[SystemStatus]] = {function: [] for function in functions}
    for name, status in state.systems.items():
        function = BLOCK_SYSTEMS.get(name)
        if function in owned:
            owned[function].append(status)
    if state.closing or any(s.status in ENDING for s in state.systems.values()):
        gone = bool(state.systems) and all(s.status in DOWN for s in state.systems.values())
        dark = {
            function
            for function, owners in owned.items()
            if (all(s.status in DOWN for s in owners) if owners else gone)
        }
        return {function: LIT for function in owned}, frozenset(dark)
    if loading(state.systems):
        return {f: _stage(owners, state, now) for f, owners in owned.items()}, frozenset()
    dark = {f for f, owners in owned.items() if any(s.status == "failed" for s in owners)}
    return {function: LIT for function in owned}, frozenset(dark)


def staging(state: BrainState, now: float) -> bool:
    """Returns whether a block of the startup sequence is still between two stages."""
    last = max(state.reported_at.values(), default=0.0)
    return loading(state.systems) and now - last < STAGE_S * 1.5


def _stage(owners: list[SystemStatus], state: BrainState, now: float) -> int:
    if any(s.system == "microphone" and s.status in PENDING for s in owners):
        return 0
    reported = [s for s in owners if s.status not in PENDING]
    if not reported:
        return 0
    last = max(state.reported_at.get(s.system, 0.0) for s in reported)
    done = len(reported) == len(owners) and now - last >= STAGE_S
    return ENCLOSURE if done else LABEL
