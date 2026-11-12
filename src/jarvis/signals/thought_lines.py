from jarvis.contracts import SignalLine, Thought


def second_thought(thought: Thought) -> SignalLine:
    """Returns `thought` as a `[Second thought]` line: its text, then its grounds in brackets."""
    text = f"{thought.text.rstrip('.')} (from {thought.grounds})."
    return SignalLine(tag="SecondThought", label=None, text=text)


def background_thought(thoughts: list[Thought]) -> SignalLine:
    """Returns the texts of `thoughts`, oldest first, as one `[Background thought]` line."""
    text = " ".join(thought.text for thought in thoughts)
    return SignalLine(tag="BackgroundThought", label=None, text=text)
