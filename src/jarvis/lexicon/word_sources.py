"""The spelling keys of the system dictionary and the Parakeet vocabulary, read once per process."""

import json
from functools import cache
from pathlib import Path

from loguru import logger

from jarvis.lexicon.phonetic_key import PhoneticKey

DICTIONARY = Path("/usr/share/dict/words")


@cache
def dictionary_keys(path: Path = DICTIONARY) -> frozenset[str]:
    """Returns the spelling keys of the lower-case entries of the dictionary at `path`.

    The file is read once per process; a missing file gives no keys and one INFO line.
    """
    if not path.is_file():
        logger.info("No dictionary at {}; ordinary words come from Parakeet alone", path)
        return frozenset()
    lines = path.read_text().splitlines()
    return frozenset(PhoneticKey.spelling(line) for line in lines if line[:1].islower())


@cache
def vocabulary_keys(path: Path) -> frozenset[str]:
    """Returns the spelling keys of the whole-word pieces with two letters or more.

    `path` is the Parakeet vocabulary file; it is read once per process. A missing file gives no
    keys and one INFO line.
    """
    if not path.is_file():
        logger.info(
            "No Parakeet vocabulary at {}; ordinary words come from the dictionary alone", path
        )
        return frozenset()
    vocabulary = json.loads(path.read_text())["joint"]["vocabulary"]
    keys = (PhoneticKey.spelling(piece) for piece in vocabulary if piece.startswith("▁"))
    return frozenset(key for key in keys if len(key) >= 2)
