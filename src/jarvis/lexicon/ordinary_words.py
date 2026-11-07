import json
from pathlib import Path

from jarvis.lexicon.phonetic_key import PhoneticKey

VOCABULARY = Path("parakeet-tdt-0.6b-v3") / "config.json"
DICTIONARY = Path("/usr/share/dict/words")
SUFFIXES = ("s", "es", "ed", "ing", "er", "ly")
DOUBLING = ("ed", "ing")


class OrdinaryWords:
    """The ordinary-word set: Parakeet's whole-word pieces and the system dictionary, any case.

    The whole-word pieces are the vocabulary entries that start with `▁` and hold at least two
    letters; the dictionary contributes its lower-case entries. Words compare by spelling key, so
    case plays no part. A word is ordinary when its spelling key is in the set, or is a set word
    with one of
    the regular suffixes -s, -es, -ed, -ing, -er and -ly, or a set word of three letters or more
    with its last letter doubled before -ed or -ing.
    """

    def __init__(self, models_dir: Path):
        vocabulary = json.loads((models_dir / VOCABULARY).read_text())["joint"]["vocabulary"]
        pieces = {PhoneticKey.spelling(piece) for piece in vocabulary if piece.startswith("▁")}
        lines = DICTIONARY.read_text().splitlines()
        self._words = {piece for piece in pieces if len(piece) >= 2} | {
            PhoneticKey.spelling(line) for line in lines if line[:1].islower()
        }

    def contains(self, word: str) -> bool:
        """Returns whether `word` is an ordinary word, compared by its spelling key."""
        key = PhoneticKey.spelling(word)
        if key in self._words:
            return True
        for suffix in SUFFIXES:
            if key.endswith(suffix) and key[: -len(suffix)] in self._words:
                return True
        for suffix in DOUBLING:
            stem = key[: -len(suffix)]
            if (
                key.endswith(suffix)
                and len(stem) >= 4
                and stem[-1] == stem[-2]
                and stem[:-1] in self._words
            ):
                return True
        return False
