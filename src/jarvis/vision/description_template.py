from jarvis.contracts.events.human_state import HumanState

SUBJECTS = {"owner": "The owner", "unknown": "Someone unknown", None: "A person"}
ACTIVITIES = {
    "absent": "in view",
    "sitting": "sitting at the desk",
    "typing": "typing at the desk",
    "reading": "reading",
    "on_phone": "on the phone",
    "leaning_back": "leaning back",
    "gesturing": "gesturing",
    "walking_away": "walking away",
    "standing": "standing",
}
ATTENTION = {
    "agent": "looking at the computer",
    "screen": "looking at the screen",
    "away": "looking away",
}
AGO = {0: "under a minute ago", 1: "1 minute ago"}
EXPRESSIONS = {
    "anger": "angry",
    "contempt": "contemptuous",
    "disgust": "disgusted",
    "fear": "fearful",
    "happiness": "happy",
    "neutral": "neutral",
    "sadness": "sad",
    "surprise": "surprised",
}


class DescriptionTemplate:
    """Composes the one-sentence description of a human state from its structured fields.

    A present person reads as "A person is typing at the desk, looking at the screen, neutral
    expression.", with a second sentence when more than one person is in view. An empty room
    reads as "Nobody is in view; the person left 4 minutes ago."
    """

    def render(self, state: HumanState, absent_since_ts: float | None) -> str:
        """Returns the description of `state`.

        Args:
            state: The human state to describe; its own description is ignored.
            absent_since_ts: When the person was last seen, for an empty room.
        """
        subject = SUBJECTS[state.identity]
        if not state.present:
            if absent_since_ts is None:
                return "Nobody is in view."
            minutes = int((state.ts - absent_since_ts) // 60)
            ago = AGO.get(minutes, f"{minutes} minutes ago")
            return f"Nobody is in view; {subject.lower()} left {ago}."
        parts = [f"{subject} is {ACTIVITIES[state.activity]}"]
        if state.attention is not None:
            parts.append(ATTENTION[state.attention])
        if state.expression.conf > 0 and state.expression.top_label is not None:
            parts.append(f"{EXPRESSIONS[state.expression.top_label]} expression")
        sentence = ", ".join(parts) + "."
        if state.n_people > 1:
            sentence += f" {state.n_people} people are in view."
        return sentence
