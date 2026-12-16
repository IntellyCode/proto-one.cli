"""The personas, topics, length mixes and prompt of the synthetic utterances."""

from tools.reflex.common import DEFINITIONS

PERSONAS = {
 "fast_american": "a fast-talking American, clipped, slangy, runs words together, says 'like', 'gonna', 'gotta', 'yeah', 'dude'",
 "formal_british": "a formal British speaker: polite, measured, 'would you be so kind', 'rather', 'quite', 'I say'",
 "casual": "a very casual speaker: relaxed, loose grammar, 'yeah so', 'kinda', 'basically', 'anyway', 'okay cool'",
 "non_native": "a non-native English speaker (Central European): slightly unusual word order, missing articles, occasional wrong preposition, 'please' often, 'how to say', 'is it possible that'",
 "rambler": "a rambler who thinks aloud: long sentences, self-corrections, tangents, 'so what I was thinking is', 'and then', 'you know what I mean'",
 "terse_engineer": "a terse engineer: shortest possible commands and technical jargon, no pleasantries, 'run tests', 'push it', 'what's the p95'",
 "busy_planner": "a busy planner who runs a small workshop and talks to the assistant through the day: direct, thoughtful, mixes tasks (email, calendar, research agents, files) with questions about how the assistant works, gives standing preferences and corrections, sometimes dictates long thoughts; fluent English with a light accent",
}  # fmt: skip
TOPICS = [
    "email and calendar", "debugging a Python program", "studying physics or maths", "planning the week",
    "cooking and home", "writing and editing a document", "research and reading papers", "music and media",
    "building hardware or a robot", "chatting about life and ideas", "files and folders on the Mac",
    "the assistant itself",
]  # fmt: skip
LEN_LONG = {
    "deep_question", "opinion_request", "statement", "pushback", "clarify", "task_delegate",
    "silence_not_for_me", "silence_unfinished", "quick_question", "correction", "understood",
    "task_action", "task_lookup", "status_question",
}  # fmt: skip
EXTRA = {
 "silence_unfinished": "Each utterance is cut off before the thought is complete: it ends in the persona's own filler or trailing word (uh, um, so, and, but, I mean, like, because, the, to, ...) or stops mid-sentence, with no final full stop. Speech-to-text drafts of such a pause usually end without sentence punctuation.",
 "silence_not_for_me": "Mix: talk to another person in the room (a roommate, partner, colleague, on a phone call), text dictated for someone else ('Dear Anna, thanks for ...'), muttering to himself, a half-heard fragment, a remark about the room, 'that's not for you', and the bare command 'mute' or 'Jarvis, mute' in several wordings. None addresses the assistant to get something done except the mute command.",
 "vocative": "Only the assistant's name with a trailing mark: 'Jarvis.', 'Jarvis?', 'Hey Jarvis.', 'Jarvis!' and persona variants.",
 "task_delegate": "Hands a long job to an agent or starts a research round.",
}  # fmt: skip
SYSTEM = """You write realistic speech-to-text transcripts of a person talking to Jarvis, a voice assistant on a Mac, for training a classifier. Write what a speech recogniser prints: natural spoken wording, sentence punctuation, no stage directions, no quotes around items. Each item is one complete utterance by the person to the assistant (or, for the silence classes, as described). Vary vocabulary, subject and sentence shape; never repeat an utterance; do not number them. Reply with a JSON list of strings only."""


def prompt(persona: str, cls: str, n: int, topics: list[str]) -> str:
    """Returns the query for `n` utterances of class `cls` in the voice of `persona`."""
    short = round(n * 0.35)
    mid = round(n * 0.35)
    long1 = round(n * 0.15)
    long2 = n - short - mid - long1
    lens = (
        f"Length mix over the {n}: {short} of 1 to 6 words, {mid} of 7 to 25 words, {long1} of 26 to "
        f"40 words, {long2} of 45 to 140 words (a long monologue that still ends in the class's speech act)."
    )
    if cls not in LEN_LONG:
        lens = f"Length mix over the {n}: about {n * 2 // 3} of 1 to 6 words and {n - n * 2 // 3} of 7 to 30 words."
    meaning = [line for line in DEFINITIONS.splitlines() if line.startswith(cls + ":")][0]
    return (
        f"Persona: {PERSONAS[persona]}.\nClass: {cls}\nMeaning: {meaning}\n"
        f"{EXTRA.get(cls, '')}\nSubjects to draw from: {', '.join(topics)}.\n{lens}\n"
        f"Write {n} different utterances of this class in this persona's voice. JSON list of {n} strings."
    )
