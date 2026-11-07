from collections.abc import Awaitable, Callable

import pytest

from jarvis.memory.database import Database
from jarvis.memory.lost_write_error import LostWriteError
from jarvis.memory.personality_store import PersonalityStore
from jarvis.memory.turn_log import TurnLog
from tests.contracts.samples import (
    APPRAISAL,
    HUMOUR_ATTEMPT,
    PERSONALITY_VERSION,
    PREDICTION,
    PREDICTION_GRADE,
    TRAIT,
    TRAIT_REVISION,
    TURN_RECORD_V2,
    TURN_SIGNAL,
)
from tests.fakes.fake_embedder import FakeEmbedder
from tests.memory.samples import corrupt, count


@pytest.fixture
async def store(database: Database, conversations) -> PersonalityStore:
    turn = TURN_RECORD_V2.model_copy(update={"corrections": []})
    await TurnLog(database, FakeEmbedder()).append(turn)
    return PersonalityStore(database)


async def test_appraisals_round_trip(store: PersonalityStore):
    later = APPRAISAL.model_copy(update={"appraisal_id": "A-2", "ts": APPRAISAL.ts + 10.0})
    await store.append_appraisals([APPRAISAL, later])
    assert await store.appraisals(APPRAISAL.ts) == [APPRAISAL, later]
    assert await store.appraisals(APPRAISAL.ts + 1.0) == [later]


async def test_predictions_round_trip_and_grade(store: PersonalityStore):
    open_prediction = PREDICTION.model_copy(
        update={"outcome": None, "evidence_quote": None, "graded_ts": None, "quote_verified": None}
    )
    await store.append_prediction(open_prediction)
    assert await store.predictions(PREDICTION.ts) == [open_prediction]
    await store.grade_prediction(PREDICTION_GRADE, quote_verified=True)
    [graded] = await store.predictions(PREDICTION.ts)
    assert graded.model_dump(exclude={"graded_ts"}) == PREDICTION.model_dump(exclude={"graded_ts"})
    assert graded.graded_ts is not None


async def test_signals_round_trip(store: PersonalityStore):
    await store.append_signals([TURN_SIGNAL])
    assert await store.signals([TURN_SIGNAL.turn_id]) == [TURN_SIGNAL]
    assert await store.signals(["T-404"]) == []


async def test_humour_attempts_round_trip_and_label(store: PersonalityStore):
    [attempt] = await store.attempts([HUMOUR_ATTEMPT.turn_id])
    assert attempt.outcome is None
    await store.label_attempts(HUMOUR_ATTEMPT.turn_id, "landed")
    assert await store.attempts([HUMOUR_ATTEMPT.turn_id]) == [
        HUMOUR_ATTEMPT.model_copy(update={"ts": TURN_RECORD_V2.created_ts})
    ]


async def test_traits_round_trip_upsert_and_filter_by_stage(store: PersonalityStore):
    await store.upsert_traits([TRAIT])
    assert await store.traits(["seed"]) == [TRAIT]
    stronger = TRAIT.model_copy(update={"strength": 0.9, "version": 2, "scope_tags": []})
    await store.upsert_traits([stronger])
    assert await store.traits(["seed", "active"]) == [stronger]
    assert await store.traits(["retired"]) == []


async def test_apply_revisions_appends_revisions_with_before_hash_and_version(
    store: PersonalityStore,
):
    await store.upsert_traits([TRAIT])
    shadow = PERSONALITY_VERSION.model_copy(
        update={"version_id": "PV-2", "status": "shadow", "parent_version": "PV-1"}
    )
    await store.apply_revisions([TRAIT_REVISION], PERSONALITY_VERSION)
    await store.apply_revisions([], shadow)
    [revision] = await store.revisions(TRAIT.trait_id)
    assert revision == TRAIT_REVISION
    assert revision.before_hash == "cd" * 32
    assert await store.versions() == [PERSONALITY_VERSION, shadow]
    assert await store.versions("shadow") == [shadow]


async def test_set_version_status_keeps_scores_when_none(store: PersonalityStore):
    await store.apply_revisions([], PERSONALITY_VERSION)
    await store.set_version_status("PV-1", "held", None)
    [held] = await store.versions("held")
    assert held.probe_scores == PERSONALITY_VERSION.probe_scores
    await store.set_version_status("PV-1", "active", {"paraphrase_agreement": 0.95})
    [active] = await store.versions("active")
    assert active.probe_scores == {"paraphrase_agreement": 0.95}


@pytest.mark.parametrize(
    ("table", "assignment", "write"),
    [
        ("appraisals", "episode = 'other'", lambda store: store.append_appraisals([APPRAISAL])),
        ("predictions", "text = 'other'", lambda store: store.append_prediction(PREDICTION)),
        ("turn_signals", "confidence = -1", lambda store: store.append_signals([TURN_SIGNAL])),
        ("traits", "text = 'other'", lambda store: store.upsert_traits([TRAIT])),
        (
            "personality_versions",
            "block_text = 'other'",
            lambda store: store.apply_revisions([], PERSONALITY_VERSION),
        ),
    ],
)
async def test_inserts_roll_back_a_row_changed_on_write(
    store: PersonalityStore,
    database: Database,
    table: str,
    assignment: str,
    write: Callable[[PersonalityStore], Awaitable[None]],
):
    await corrupt(database, table, "INSERT", assignment)
    with pytest.raises(LostWriteError) as error:
        await write(store)
    assert error.value.table == table
    assert await count(database, table) == 0


async def test_apply_revisions_rolls_back_a_revision_changed_on_write(
    store: PersonalityStore, database: Database
):
    await store.upsert_traits([TRAIT])
    await corrupt(database, "trait_revisions", "INSERT", "reason = 'other'")
    with pytest.raises(LostWriteError) as error:
        await store.apply_revisions([TRAIT_REVISION], PERSONALITY_VERSION)
    assert (error.value.table, error.value.ids) == ("trait_revisions", [TRAIT_REVISION.rev_id])
    assert await count(database, "trait_revisions") == 0
    assert await count(database, "personality_versions") == 0


@pytest.mark.parametrize(
    ("write", "absent"),
    [
        (lambda store: store.grade_prediction(PREDICTION_GRADE, True), "PR-1"),
        (lambda store: store.label_attempts("T-404", "landed"), "T-404"),
        (lambda store: store.set_version_status("PV-404", "held", None), "PV-404"),
    ],
)
async def test_updates_reject_an_absent_row(
    store: PersonalityStore, write: Callable[[PersonalityStore], Awaitable[None]], absent: str
):
    with pytest.raises(ValueError, match=absent):
        await write(store)


async def test_grade_prediction_rolls_back_a_grade_changed_on_write(
    store: PersonalityStore, database: Database
):
    open_prediction = PREDICTION.model_copy(
        update={"outcome": None, "evidence_quote": None, "graded_ts": None, "quote_verified": None}
    )
    await store.append_prediction(open_prediction)
    await corrupt(database, "predictions", "UPDATE", "evidence_quote = 'other'")
    with pytest.raises(LostWriteError) as error:
        await store.grade_prediction(PREDICTION_GRADE, True)
    assert (error.value.table, error.value.ids) == ("predictions", [PREDICTION.prediction_id])
    assert await store.predictions(PREDICTION.ts) == [open_prediction]


async def test_label_attempts_rolls_back_an_outcome_changed_on_write(
    store: PersonalityStore, database: Database
):
    await corrupt(database, "humour_attempts", "UPDATE", "outcome = 'missed'")
    with pytest.raises(LostWriteError) as error:
        await store.label_attempts(HUMOUR_ATTEMPT.turn_id, "landed")
    assert (error.value.table, error.value.ids) == ("humour_attempts", ["T-1/understatement"])
    [attempt] = await store.attempts([HUMOUR_ATTEMPT.turn_id])
    assert attempt.outcome is None


async def test_set_version_status_rolls_back_a_status_changed_on_write(
    store: PersonalityStore, database: Database
):
    await store.apply_revisions([], PERSONALITY_VERSION)
    await corrupt(database, "personality_versions", "UPDATE", "status = 'reverted'")
    with pytest.raises(LostWriteError) as error:
        await store.set_version_status("PV-1", "held", None)
    assert (error.value.table, error.value.ids) == ("personality_versions", ["PV-1"])
    assert await store.versions() == [PERSONALITY_VERSION]
