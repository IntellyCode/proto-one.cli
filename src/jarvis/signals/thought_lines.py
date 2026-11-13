from jarvis.contracts import SignalLine, Thought


def second_thought(thought: Thought) -> SignalLine:
    """Returns `thought` as a `[Second thought]` line: its text, then its grounds in brackets."""
    text = f"{thought.text.rstrip('.')} (from {thought.grounds})."
    return SignalLine(tag="SecondThought", label=None, text=text)


def background_thought(thoughts: list[Thought]) -> SignalLine:
    """Returns the texts of `thoughts`, oldest first, as one `[Background thought]` line."""
    text = " ".join(thought.text for thought in thoughts)
    return SignalLine(tag="BackgroundThought", label=None, text=text)


def owner_words(label: str, text: str) -> SignalLine:
    """Returns `text` said by the owner, labelled `label`, as the owner's `[Person]` line."""
    return SignalLine(tag="Person", label=label, text=text)


def speech_cut(clause_text: str | None, heard_words: str) -> SignalLine:
    """The line that tells System 1 where its speech stopped at a second thought.

    Names the sentence `clause_text` after `heard_words`, or the end of a sentence when
    `clause_text` is None.
    """
    if clause_text is None:
        text = (
            "Your speech stopped at this thought, at the end of a sentence; the rest "
            "of that answer went unheard."
        )
    elif heard_words:
        text = (
            f'Your speech stopped at this thought, in the sentence "{clause_text}", after '
            f'the words "{heard_words}"; the rest of that answer went unheard.'
        )
    else:
        text = (
            f'Your speech stopped at this thought, just before the sentence '
            f'"{clause_text}"; that sentence and the rest of that answer went unheard.'
        )
    return SignalLine(tag="Context", label=None, text=text)
