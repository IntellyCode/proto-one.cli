import sqlite3
import time

from jarvis.contracts import Person
from jarvis.memory.database import Database
from jarvis.memory.lost_write_error import LostWriteError
from jarvis.memory.read_back import require, verify

OWNER = "owner"
PERSON_COLUMNS = ("person_id", "name", "guest_number", "created_ts", "last_spoken_ts")


class PersonStore:
    """The `persons` and `person_names` tables: the people Jarvis knows and their names.

    The owner is person `owner`, its name empty until learned. A permanent guest carries its
    `guest_number`, unique among the stored guests, and keeps it once its name is learned.
    `person_names` holds a person's aliases and the names learned for them. Every write reads back
    its rows before the commit.
    """

    def __init__(self, database: Database) -> None:
        self._database = database

    async def seed_owner(self) -> None:
        """Stores the owner as person `owner` without a name when the owner is absent.

        Raises:
            ValueError: The owner row is absent on read-back.
        """

        def write(connection: sqlite3.Connection) -> None:
            connection.execute(
                "INSERT OR IGNORE INTO persons (person_id, created_ts) VALUES (?, ?)",
                (OWNER, time.time()),
            )
            require(connection, "persons", "person_id", [OWNER])

        await self._database.run(write)

    async def add(self, person: Person) -> None:
        """Stores `person`.

        Raises:
            sqlite3.IntegrityError: The person id or the guest number is already stored.
            LostWriteError: The stored row differs from `person` on read-back.
        """
        row = person.model_dump()

        def write(connection: sqlite3.Connection) -> None:
            connection.execute(
                f"INSERT INTO persons ({', '.join(PERSON_COLUMNS)}) "
                f"VALUES ({', '.join(':' + column for column in PERSON_COLUMNS)})",
                row,
            )
            verify(connection, "persons", ("person_id",), [row])

        await self._database.run(write)

    async def get(self, person_id: str) -> Person | None:
        """Returns the person with `person_id`, or None when it is absent."""
        row = await self._database.run(
            lambda connection: connection.execute(
                "SELECT * FROM persons WHERE person_id = ?", (person_id,)
            ).fetchone()
        )
        return None if row is None else Person.model_validate(dict(row))

    async def persons(self) -> list[Person]:
        """Returns every stored person, oldest first."""
        rows = await self._database.run(
            lambda connection: connection.execute(
                "SELECT * FROM persons ORDER BY created_ts, person_id"
            ).fetchall()
        )
        return [Person.model_validate(dict(row)) for row in rows]

    async def next_guest_number(self) -> int:
        """Returns one more than the largest stored guest number, or 1 without a stored guest."""
        return await self._database.run(
            lambda connection: connection.execute(
                "SELECT COALESCE(MAX(guest_number), 0) + 1 FROM persons"
            ).fetchone()[0]
        )

    async def rename(self, person_id: str, name: str) -> None:
        """Records `name` as the name of `person_id`; a guest keeps its guest number.

        Raises:
            ValueError: `person_id` names no stored person.
            LostWriteError: The row holds another name on read-back.
        """
        await self._update(person_id, {"name": name})

    async def spoke(self, person_id: str, ts: float) -> None:
        """Records `ts` as the time of the latest speech of `person_id`.

        Raises:
            ValueError: `person_id` names no stored person.
            LostWriteError: The row holds another time on read-back.
        """
        await self._update(person_id, {"last_spoken_ts": ts})

    async def add_name(self, person_id: str, name: str) -> None:
        """Adds `name` to the aliases and learned names of `person_id`; a stored name stays.

        Raises:
            ValueError: `person_id` names no stored person.
            LostWriteError: The name is absent on read-back.
        """
        row = {"person_id": person_id, "name": name}

        def write(connection: sqlite3.Connection) -> None:
            require(connection, "persons", "person_id", [person_id])
            connection.execute(
                "INSERT OR IGNORE INTO person_names (person_id, name, created_ts) "
                "VALUES (:person_id, :name, :created_ts)",
                {**row, "created_ts": time.time()},
            )
            verify(connection, "person_names", ("person_id", "name"), [row])

        await self._database.run(write)

    async def names(self, person_id: str) -> list[str]:
        """Returns the names of `person_id`, or no name for an absent person.

        The names are its recorded name, its guest label `Guest N` while it holds a guest number,
        then its aliases and learned names, oldest first.
        """

        def read(connection: sqlite3.Connection) -> list[str]:
            person = connection.execute(
                "SELECT name, guest_number FROM persons WHERE person_id = ?", (person_id,)
            ).fetchone()
            if person is None:
                return []
            names = [] if person["name"] is None else [person["name"]]
            if person["guest_number"] is not None:
                names.append(f"Guest {person['guest_number']}")
            names += [
                row["name"]
                for row in connection.execute(
                    "SELECT name FROM person_names WHERE person_id = ? ORDER BY created_ts, rowid",
                    (person_id,),
                )
            ]
            return names

        return await self._database.run(read)

    async def delete(self, person_id: str) -> None:
        """Deletes `person_id` with its names and its voice profile.

        Raises:
            LostWriteError: A row of the person remains on read-back.
        """

        def write(connection: sqlite3.Connection) -> None:
            connection.execute("DELETE FROM persons WHERE person_id = ?", (person_id,))
            remaining = connection.execute(
                "SELECT (SELECT COUNT(*) FROM persons WHERE person_id = :id) "
                "+ (SELECT COUNT(*) FROM person_names WHERE person_id = :id) "
                "+ (SELECT COUNT(*) FROM voice_profiles WHERE person_id = :id)",
                {"id": person_id},
            ).fetchone()[0]
            if remaining:
                raise LostWriteError("persons", [person_id])

        await self._database.run(write)

    async def _update(self, person_id: str, fields: dict) -> None:
        row = {"person_id": person_id, **fields}
        assignments = ", ".join(f"{column} = :{column}" for column in fields)

        def write(connection: sqlite3.Connection) -> None:
            require(connection, "persons", "person_id", [person_id])
            connection.execute(
                f"UPDATE persons SET {assignments} WHERE person_id = :person_id", row
            )
            verify(connection, "persons", ("person_id",), [row])

        await self._database.run(write)
