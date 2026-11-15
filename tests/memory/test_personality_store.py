import pytest

from jarvis.memory.database import Database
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
