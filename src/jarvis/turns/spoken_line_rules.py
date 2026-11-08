"""Rules shared by the validators for lines Jarvis speaks."""

import re

WORD = re.compile(r"[a-z]+(?:['-][a-z]+)*")
CONCLUSIONS = (
    "the answer is",
    "the answer's",
    "answer is yes",
    "answer is no",
    "turns out",
    "so it's",
    "so it is",
    "which means",
    "therefore",
    "equals",
    "is exactly",
    "definitely",
    "clearly",
    "comes to",
    "comes out",
    "lands near",
)
RECEIPTS = frozenset({"hm", "hmm", "mm", "well", "right", "okay", "ok", "so", "oh", "ah", "and"})
HEDGED_VERDICTS = frozenset(
    {"mostly", "partly", "largely", "probably", "mainly", "usually", "definitely", "absolutely",
     "exactly", "actually", "certainly", "surely", "true", "false", "correct", "because"}
)
NUMBERS = frozenset(
    {"zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten",
     "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen",
     "nineteen", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety",
     "hundred", "hundreds", "thousand", "thousands", "million", "millions", "billion",
     "billions", "trillion", "dozen", "dozens", "half", "halves", "twice", "thrice"}
)
THIRD_PERSON = frozenset({"he", "him", "his", "himself", "she", "her", "hers", "herself"})
PROCESS = re.compile(
    r"\b(?:a|one)\s+(?:\w+\s+)?moment\b|\bthis one\b|\bpinning\b|\bdeserves?\b"
    r"|\blet me (?:think|take|consider|weigh)\b|\btak(?:e|ing) (?:a|my|some)\b"
    r"|\b(?:i'm|i am) (?:thinking|weighing|considering)\b|\bmy thinking\b"
    r"|\b(?:working|thinking|figuring|sorting) (?:through|on|out|about)\b"
    r"|\bstill (?:working|thinking|going)\b|\bthe details\b|\bprocess(?:ing)?\b",
    re.IGNORECASE,
)


def opens_with_verdict(words: list[str]) -> bool:
    """Returns whether `words`, past their receipt particles, open with a hedged verdict."""
    content = [word for word in words if word not in RECEIPTS]
    return bool(content) and content[0] in HEDGED_VERDICTS


def words(text: str) -> list[str]:
    """Returns the words of `text`, lowercased, with an apostrophe or hyphen kept inside a word."""
    return WORD.findall(text.strip().replace("’", "'").lower())


PATTERN = re.compile(
    r"\b(sleep agent|consolidator|worker|memory store|database|responder|context block"
    r"|jarvis-context|will come to you|reach(?:es)? you by itself|will be delivered)\b"
    r"|\bK-[0-9A-Z]{10,}\b",
    re.IGNORECASE,
)


class SelfReferenceCheck:
    """Finds the words of a reply that name Jarvis's internals or hand its work off.

    It matches component names, task ids and passive phrasings of research coming back by
    itself.
    """

    def matches(self, text: str) -> list[str]:
        """Returns every match of `PATTERN` in `text`, in text order."""
        return [match.group(0) for match in PATTERN.finditer(text)]
