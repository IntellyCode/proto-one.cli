import pytest

from jarvis.personality.scope_tagger import ScopeTagger
from jarvis.personality.time_sense import TimeSense
from tests.personality.samples import NOW


@pytest.fixture
def tagger(time_sense: TimeSense) -> ScopeTagger:
    return ScopeTagger(time_sense)


@pytest.mark.parametrize(
    ("text", "task"),
    [
        ("Can you summarise the Ellsberg page for me?", "wiki_summary"),
        ("What does the wiki say the country risk premium is?", "wiki_fact"),
        ("How many urns were in the experiment?", "wiki_fact"),
        ("Do you think ambiguity aversion explains it?", "opinion"),
        ("Let's plan tomorrow morning.", "planning"),
        ("Explain that again, slowly.", "chat"),
        ("How are you this evening?", "chat"),
    ],
)
def test_tags_carry_channel_task_type_and_band(tagger: ScopeTagger, text, task):
    assert tagger.tags(text, "voice", NOW) == ["voice", task, "evening"]


def test_text_channel_passes_through(tagger: ScopeTagger):
    assert tagger.tags("hello", "text", NOW)[0] == "text"
