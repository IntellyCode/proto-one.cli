import json

import pytest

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


@pytest.mark.parametrize("attrs", sample_attrs())
def test_stored_keeps_every_key_and_every_absence(attrs):
    stored = RuleAttrs.model_validate(attrs).stored()
    assert list(stored.items()) == list(attrs.items())
    assert json.dumps(stored) == json.dumps(attrs)


def test_an_unknown_key_survives():
    attrs = {"pinned": True, "stage": "candidate", "flagged": {"category": "x"}, "version": 3}
    stored = RuleAttrs.model_validate(attrs).stored()
    assert list(stored.items()) == list(attrs.items())


def test_fields_assigned_later_follow_the_given_keys_in_field_order():
    attrs = RuleAttrs.model_validate({"stage": "candidate", "source": "owner", "harmful": 2})
    attrs.harmful += 1
    attrs.helpful += 1
    attrs.version = 2
    assert list(attrs.stored().items()) == [
        ("stage", "candidate"),
        ("source", "owner"),
        ("harmful", 3),
        ("version", 2),
        ("helpful", 1),
    ]


def test_keyword_construction_keeps_the_keyword_order():
    attrs = RuleAttrs(version=2, worded_version=2, rule_reason="why", principle_id="M-1")
    assert list(attrs.stored()) == ["version", "worded_version", "rule_reason", "principle_id"]


def test_an_absent_key_reads_as_its_default():
    attrs = RuleAttrs.model_validate({"stage": "observation"})
    assert (attrs.about, attrs.times_violated, attrs.observation_ids) == (None, 0, None)
    assert attrs.stored() == {"stage": "observation"}


def test_about_and_scope_text():
    assert (RuleAttrs().about_text, RuleAttrs().scope_text) == ("content", "global")
    tagged = RuleAttrs(about="style", scope_tags=["voice", "text"])
    assert (tagged.about_text, tagged.scope_text) == ("style", "voice, text")


def test_of_reads_the_memory_attrs():
    memory = MEMORY.model_copy(update={"attrs": {"stage": "principle", "version": 4}})
    assert RuleAttrs.of(memory).version == 4
