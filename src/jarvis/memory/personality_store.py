import json
import sqlite3
import time
from typing import Literal

from pydantic import BaseModel

from jarvis.contracts import (
    Appraisal,
    HumourAttempt,
    PersonalityVersion,
    Prediction,
    PredictionGrade,
    Trait,
    TraitRevision,
    TurnSignal,
)
from jarvis.memory.database import Database
from jarvis.memory.read_back import require, verify

JSON_COLUMNS: dict[str, frozenset[str]] = {
    "appraisals": frozenset({"concern_ids", "bearing", "signal_ids"}),
    "traits": frozenset({"scope_tags", "appraisal_ids", "counter_ids"}),
    "trait_revisions": frozenset({"appraisal_ids", "parent_ids"}),
    "personality_versions": frozenset({"rev_ids", "probe_scores"}),
}

KEYS: dict[str, tuple[str, ...]] = {
    "appraisals": ("appraisal_id",),
    "predictions": ("prediction_id",),
    "turn_signals": ("turn_id", "signal", "detector"),
    "traits": ("trait_id",),
    "trait_revisions": ("rev_id",),
    "personality_versions": ("version_id",),
}


class PersonalityStore:
    """The character layer's tables, one model per row and JSON columns as lists or dicts.

    The tables are `appraisals`, `predictions`, `turn_signals`, `humour_attempts`, `traits`,
    `trait_revisions` and `personality_versions`.
    """

    def __init__(self, database: Database) -> None:
        self._database = database

    async def append_appraisals(self, rows: list[Appraisal]) -> None:
        """Stores the appraisals `rows`.

        Raises:
            LostWriteError: A stored appraisal differs from its row on read-back.
        """
        await self._database.run(lambda connection: _insert(connection, "appraisals", rows))

    async def appraisals(self, since_ts: float) -> list[Appraisal]:
        """Returns the appraisals made at or after `since_ts`, oldest first."""
        return await self._select(Appraisal, "appraisals", "ts >= ? ORDER BY ts", (since_ts,))

    async def append_prediction(self, prediction: Prediction) -> None:
        """Stores `prediction`.

        Raises:
            LostWriteError: The stored prediction differs from `prediction` on read-back.
        """
        await self._database.run(
            lambda connection: _insert(connection, "predictions", [prediction])
        )

    async def grade_prediction(self, grade: PredictionGrade, quote_verified: bool) -> None:
        """Stores the outcome and evidence quote of `grade` on its prediction, graded now.

        Raises:
            ValueError: The prediction of `grade` is absent.
            LostWriteError: The graded prediction holds another grade on read-back.
        """
        row = {
            "prediction_id": grade.prediction_id,
            "outcome": grade.outcome,
            "evidence_quote": grade.evidence_quote,
            "graded_ts": time.time(),
            "quote_verified": quote_verified,
        }
        await self._database.run(lambda connection: _grade(connection, row))

    async def predictions(self, since_ts: float) -> list[Prediction]:
        """Returns the predictions made at or after `since_ts`, oldest first."""
        return await self._select(Prediction, "predictions", "ts >= ? ORDER BY ts", (since_ts,))

    async def append_signals(self, rows: list[TurnSignal]) -> None:
        """Stores the turn signals `rows`.

        Raises:
            LostWriteError: A stored signal differs from its row on read-back.
        """
        await self._database.run(lambda connection: _insert(connection, "turn_signals", rows))

    async def signals(self, turn_ids: list[str]) -> list[TurnSignal]:
        """Returns the signals of the turns with `turn_ids`, oldest first."""
        return await self._select(
            TurnSignal,
            "turn_signals",
            "turn_id IN (SELECT value FROM json_each(?)) ORDER BY ts",
            (json.dumps(turn_ids),),
        )

    async def label_attempts(
        self, turn_id: str, outcome: Literal["landed", "missed", "neutral"]
    ) -> None:
        """Sets the outcome of every humour attempt of the turn with `turn_id`.

        Raises:
            ValueError: The turn with `turn_id` holds no humour attempt.
            LostWriteError: A labelled attempt holds another outcome on read-back.
        """
        await self._database.run(lambda connection: _label(connection, turn_id, outcome))

    async def attempts(self, turn_ids: list[str]) -> list[HumourAttempt]:
        """Returns the humour attempts of the turns with `turn_ids`, oldest first."""
        return await self._select(
            HumourAttempt,
            "humour_attempts",
            "turn_id IN (SELECT value FROM json_each(?)) ORDER BY ts",
            (json.dumps(turn_ids),),
        )

    async def traits(self, stages: list[str]) -> list[Trait]:
        """Returns the traits in `stages`, oldest first."""
        return await self._select(
            Trait,
            "traits",
            "stage IN (SELECT value FROM json_each(?)) ORDER BY first_ts",
            (json.dumps(stages),),
        )

    async def upsert_traits(self, traits: list[Trait]) -> None:
        """Stores `traits`, replacing every field of each stored trait with the same `trait_id`.

        Raises:
            LostWriteError: A stored trait differs from its trait on read-back.
        """
        await self._database.run(lambda connection: _upsert_traits(connection, traits))

    async def apply_revisions(
        self, revisions: list[TraitRevision], version: PersonalityVersion
    ) -> None:
        """Stores `revisions`, each with its `before_hash`, and the version they belong to.

        Raises:
            LostWriteError: A stored revision or the stored version differs from its row on
                read-back.
        """

        def write(connection: sqlite3.Connection) -> None:
            _insert(connection, "trait_revisions", revisions)
            _insert(connection, "personality_versions", [version])

        await self._database.run(write)

    async def revisions(self, trait_id: str) -> list[TraitRevision]:
        """Returns the revisions of the trait with `trait_id`, oldest first."""
        return await self._select(
            TraitRevision, "trait_revisions", "trait_id = ? ORDER BY ts", (trait_id,)
        )

    async def versions(self, status: str | None = None) -> list[PersonalityVersion]:
        """Returns the personality versions, of `status` when set, oldest first."""
        return await self._select(
            PersonalityVersion,
            "personality_versions",
            "(:status IS NULL OR status = :status) ORDER BY ts",
            {"status": status},
        )

    async def set_version_status(
        self, version_id: str, status: str, probe_scores: dict | None
    ) -> None:
        """Sets the status of a version, and its probe scores when `probe_scores` is set.

        Raises:
            ValueError: The version with `version_id` is absent.
            LostWriteError: The version holds another status or other scores on read-back.
        """
        row = {"version_id": version_id, "status": status}
        if probe_scores is not None:
            row["probe_scores"] = json.dumps(probe_scores)
        await self._database.run(lambda connection: _set_status(connection, row))

    async def _select[M: BaseModel](
        self, model: type[M], table: str, where: str, parameters: tuple | dict
    ) -> list[M]:
        rows = await self._database.run(
            lambda connection: connection.execute(
                f"SELECT * FROM {table} WHERE {where}", parameters
            ).fetchall()
        )
        return [_model(model, table, row) for row in rows]


def _model[M: BaseModel](model: type[M], table: str, row: sqlite3.Row) -> M:
    columns = JSON_COLUMNS.get(table, frozenset())
    return model.model_validate(
        {
            key: json.loads(row[key]) if key in columns and row[key] is not None else row[key]
            for key in row.keys()
        }
    )


def _values(table: str, row: BaseModel) -> dict:
    columns = JSON_COLUMNS.get(table, frozenset())
    return {
        key: json.dumps(value) if key in columns and value is not None else value
        for key, value in row.model_dump().items()
    }


def _insert(connection: sqlite3.Connection, table: str, rows: list[BaseModel]) -> None:
    values = [_values(table, row) for row in rows]
    if values:
        columns = list(values[0])
        connection.executemany(
            f"INSERT INTO {table} ({', '.join(columns)}) "
            f"VALUES ({', '.join(':' + column for column in columns)})",
            values,
        )
    verify(connection, table, KEYS[table], values)


def _upsert_traits(connection: sqlite3.Connection, traits: list[Trait]) -> None:
    values = [_values("traits", trait) for trait in traits]
    if values:
        columns = list(values[0])
        updates = ", ".join(f"{column} = excluded.{column}" for column in columns)
        connection.executemany(
            f"INSERT INTO traits ({', '.join(columns)}) "
            f"VALUES ({', '.join(':' + column for column in columns)}) "
            f"ON CONFLICT (trait_id) DO UPDATE SET {updates}",
            values,
        )
    verify(connection, "traits", KEYS["traits"], values)


def _grade(connection: sqlite3.Connection, row: dict) -> None:
    require(connection, "predictions", "prediction_id", [row["prediction_id"]])
    connection.execute(
        "UPDATE predictions SET outcome = :outcome, evidence_quote = :evidence_quote, "
        "graded_ts = :graded_ts, quote_verified = :quote_verified "
        "WHERE prediction_id = :prediction_id",
        row,
    )
    verify(connection, "predictions", KEYS["predictions"], [row])


def _label(connection: sqlite3.Connection, turn_id: str, outcome: str) -> None:
    attempts = require(connection, "humour_attempts", "turn_id", [turn_id])
    connection.execute(
        "UPDATE humour_attempts SET outcome = ? WHERE turn_id = ?", (outcome, turn_id)
    )
    verify(
        connection,
        "humour_attempts",
        ("turn_id", "type"),
        [{"turn_id": turn_id, "type": row["type"], "outcome": outcome} for row in attempts],
    )


def _set_status(connection: sqlite3.Connection, row: dict) -> None:
    require(connection, "personality_versions", "version_id", [row["version_id"]])
    connection.execute(
        "UPDATE personality_versions SET status = :status, "
        "probe_scores = COALESCE(:probe_scores, probe_scores) WHERE version_id = :version_id",
        {"probe_scores": None, **row},
    )
    verify(connection, "personality_versions", KEYS["personality_versions"], [row])
