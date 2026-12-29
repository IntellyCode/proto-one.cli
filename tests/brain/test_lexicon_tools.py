from jarvis.brain.lexicon_tools import LexiconTools
from tests.fakes.served import served


class FakeLexicon:
    """Lexicon that records the corrections it takes."""

    def __init__(self):
        self.corrections: list[tuple[str, str]] = []

    async def correct_now(self, heard: str, meant: str) -> str:
        """Records the correction and returns its line."""
        self.corrections.append((heard, meant))
        return f"Saved: {heard} now reads as {meant}."


async def test_lexicon_correct_records_the_correction_and_returns_the_line():
    lexicon = FakeLexicon()
    [definition] = served(LexiconTools(lexicon).tools)
    result = await definition.handler({"heard": "nation", "meant": "Knightian"})
    assert definition.name == "lexicon_correct"
    assert result["content"][0]["text"] == "Saved: nation now reads as Knightian."
    assert lexicon.corrections == [("nation", "Knightian")]
