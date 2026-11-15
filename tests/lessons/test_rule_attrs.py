import json

from jarvis.lessons.rule_attrs import RuleAttrs
from tests.contracts.samples import MEMORY
from tests.lessons.test_capture_pass import rule_op
from tests.lessons.test_nightly_pass import NIGHTLY_ROWS
from tests.lessons.test_nightly_pass import observation as nightly_observation
from tests.lessons.test_weekly_pass import WEEKLY_ROWS, principle
from tests.lessons.test_weekly_pass import observation as weekly_observation
from tests.personality.samples import rule


def sample_attrs() -> list[dict]:
    rows = [NIGHTLY_ROWS, *WEEKLY_ROWS.values()]
    stored = [memory["attrs"] for rows_of in rows for memory in rows_of["memories"]]
    revised = [
        attrs
        for rows_of in rows
        for revision in rows_of["revisions"]
        for attrs in (revision["old_attrs"], revision["new_attrs"])
        if attrs is not None
    ]
    written = [
        op.attrs
        for op in (
            rule("Keep answers short."),
            principle("Keep answers short.", worded_version=1, principle_id="M-1"),
            nightly_observation("Lead with the figure."),
            weekly_observation("Lead with the figure.", relation="violates", explicit=True),
            rule_op("End the answer when its content is done."),
        )
    ]
    return [*stored, *revised, *written]


def test_stored_keeps_every_key_and_every_absence():
    for attrs in sample_attrs():
        stored = RuleAttrs.model_validate(attrs).stored()
        assert list(stored.items()) == list(attrs.items()), attrs
        assert json.dumps(stored) == json.dumps(attrs), attrs


def test_an_unknown_key_survives():
    attrs = {"pinned": True, "stage": "candidate", "flagged": {"category": "x"}, "version": 3}
    stored = RuleAttrs.model_validate(attrs).stored()
    assert list(stored.items()) == list(attrs.items())


def test_about_and_scope_text():
    assert (RuleAttrs().about_text, RuleAttrs().scope_text) == ("content", "global")
    tagged = RuleAttrs(about="style", scope_tags=["voice", "text"])
    assert (tagged.about_text, tagged.scope_text) == ("style", "voice, text")


def test_of_reads_the_memory_attrs():
    memory = MEMORY.model_copy(update={"attrs": {"stage": "principle", "version": 4}})
    assert RuleAttrs.of(memory).version == 4
