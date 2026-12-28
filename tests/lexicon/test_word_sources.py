import json
from pathlib import Path

import pytest

from jarvis.lexicon.phonetic_key import PhoneticKey
from jarvis.lexicon.word_sources import dictionary_keys, vocabulary_keys


@pytest.fixture(autouse=True)
def empty_caches():
    """Starts each test with both caches empty and leaves them empty."""
    dictionary_keys.cache_clear()
    vocabulary_keys.cache_clear()
    yield
    dictionary_keys.cache_clear()
    vocabulary_keys.cache_clear()


def test_vocabulary_keys_take_whole_word_pieces_of_two_letters_or_more(tmp_path: Path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"joint": {"vocabulary": ["▁the", "▁a", "ing", "▁knight"]}}))
    assert vocabulary_keys(path) == {
        PhoneticKey.spelling("the"),
        PhoneticKey.spelling("knight"),
    }


def test_a_missing_dictionary_gives_no_words(tmp_path: Path):
    assert dictionary_keys(tmp_path / "absent-words") == frozenset()


def test_a_missing_vocabulary_gives_no_words(tmp_path: Path):
    assert vocabulary_keys(tmp_path / "absent-config.json") == frozenset()
