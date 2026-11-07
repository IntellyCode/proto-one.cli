from jarvis.contracts.events.human_state import HumanState
from jarvis.contracts.records.expression import Expression
from jarvis.vision.description_template import DescriptionTemplate

TS = 1_762_400_000.0
NEUTRAL = Expression(top_label="neutral", valence=0.05, arousal=0.3, conf=0.6)
NO_AFFECT = Expression(top_label=None, valence=None, arousal=None, conf=0.0)


def state(**fields) -> HumanState:
    base = dict(
        ts=TS,
        present=True,
        n_people=1,
        identity=None,
        identity_conf=0.0,
        attention="screen",
        head_yaw_deg=-4.0,
        head_pitch_deg=12.0,
        expression=NEUTRAL,
        activity="typing",
        activity_conf=0.8,
        description="",
        description_source="template",
        description_age_s=0.0,
    )
    return HumanState(**(base | fields))


def test_present_person():
    assert (
        DescriptionTemplate().render(state(), None)
        == "A person is typing at the desk, looking at the screen, neutral expression."
    )


def test_omits_unknown_attention_and_affect_and_counts_people():
    sentence = DescriptionTemplate().render(
        state(attention=None, expression=NO_AFFECT, activity="standing", n_people=2), None
    )
    assert sentence == "A person is standing. 2 people are in view."


def test_owner_identity_reads_as_the_owner():
    sentence = DescriptionTemplate().render(state(identity="owner", activity="reading"), None)
    assert sentence.startswith("The owner is reading, ")


def test_empty_room_with_and_without_departure_time():
    template = DescriptionTemplate()
    empty = state(present=False, n_people=0, attention=None, activity="absent")
    assert template.render(empty, None) == "Nobody is in view."
    assert template.render(empty, TS - 30) == "Nobody is in view; a person left under a minute ago."
    assert template.render(empty, TS - 65) == "Nobody is in view; a person left 1 minute ago."
    assert template.render(empty, TS - 250) == "Nobody is in view; a person left 4 minutes ago."
