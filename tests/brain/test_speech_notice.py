import re

from jarvis.brain.speech_line import SpeechLine
from jarvis.brain.speech_notice import SpeechNotice
from tests.fakes.owner import owner

CLI_NOTICE = """<task-notification>
<task-id>b7lqg7gvk</task-id>
<tool-use-id>toolu_01SVHtBqDxLRrioEjGgyQ2De</tool-use-id>
<output-file>/private/tmp/session/tasks/b7lqg7gvk.output</output-file>
<status>completed</status>
<summary>Background command "Link models" completed (exit code 0)</summary>
</task-notification>"""
FIELD = re.compile(r"<([a-z-]+)>(.*?)</\1>", re.DOTALL)


def parse(block: str) -> list[tuple[str, str]]:
    """Returns the fields of one task notification as (tag, text) pairs, in order."""
    inner = re.fullmatch(r"<task-notification>\n(.*)\n</task-notification>", block, re.DOTALL)
    assert inner is not None
    return FIELD.findall(inner.group(1))


def line(status: str, spoken: str = "") -> SpeechLine:
    return SpeechLine(
        id="S3", tool_use_id="toolu_01ABC", text="A line.", status=status, spoken=spoken
    )


def test_a_cut_line_renders_in_the_shape_of_the_cli_notice():
    block = SpeechNotice(owner()).render([line("cut", "Two urns")])
    fields = parse(block)
    assert [tag for tag, _ in fields] == ["task-id", "tool-use-id", "status", "summary"]
    assert [tag for tag, _ in parse(CLI_NOTICE)] == [
        "task-id",
        "tool-use-id",
        "output-file",
        "status",
        "summary",
    ]
    assert dict(fields) == {
        "task-id": "S3",
        "tool-use-id": "toolu_01ABC",
        "status": "stopped",
        "summary": 'Speech S3 stopped after "Two urns": you paused to hear Alex out',
    }


def test_a_held_line_renders_its_first_words_and_its_repeat_hint():
    fields = dict(parse(SpeechNotice(owner()).render([line("held")])))
    assert fields["status"] == "stopped"
    assert fields["summary"] == (
        'Speech S3 held, it began "A line.": you chose to hear Alex out first; '
        "repeat S3 when it still fits"
    )


def test_a_long_held_line_names_its_first_eight_words_only():
    text = "The old lighthouse is tall in winter and it is painted at harbour fairs."
    held = SpeechLine(id="S4", tool_use_id="toolu_01ABC", text=text, status="held")
    summary = dict(parse(SpeechNotice(owner()).render([held])))["summary"]
    assert summary.startswith(
        'Speech S4 held, it began "The old lighthouse is tall in winter and it":'
    )
    assert "university" not in summary


def test_a_cut_before_a_word_played_says_so():
    fields = dict(parse(SpeechNotice(owner()).render([line("cut")])))
    assert fields["summary"] == (
        "Speech S3 stopped before a word of it played: you paused to hear Alex out"
    )


def test_each_line_gets_one_block():
    notice = SpeechNotice(owner())
    blocks = notice.render([line("cut", "A"), line("held")]).split("\n</task-notification>\n")
    assert len(blocks) == 2
    assert notice.render([]) == ""


def test_the_owner_is_named_by_the_label_at_the_time_of_use():
    unnamed = SpeechNotice(owner(None))
    assert "hear the owner out first" in unnamed.render([line("held")])


def test_the_immediate_results_name_the_line_and_the_decision():
    notice = SpeechNotice(owner())
    assert notice.result(line("queued")) == "queued as S3"
    assert notice.result(line("held")) == (
        "held as S3: Alex is speaking, so you chose to hear Alex out first"
    )


def test_a_call_that_names_no_known_line_reads_as_an_error_text():
    notice = SpeechNotice(owner())
    assert notice.unknown("S9") == "No line S9"
    assert "text or the id" in notice.unknown(None)
