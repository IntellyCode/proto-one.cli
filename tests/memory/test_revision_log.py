from jarvis.memory.database import Database
from jarvis.memory.memory_repository import MemoryRepository
from jarvis.memory.revision_log import RevisionLog
from tests.contracts.samples import PRINCIPLE_REVISION
from tests.memory.samples import add


async def test_history_returns_revisions_in_version_order(
    database: Database, repository: MemoryRepository
):
    [principle_id] = await repository.apply([add("lesson", "Be brief.")], "lessons", "S-1")
    log = RevisionLog(database)
    second = PRINCIPLE_REVISION.model_copy(update={"principle_id": principle_id})
    first = second.model_copy(
        update={"rev_id": "R-0", "version": 1, "op": "create", "old_text": None, "new_attrs": None}
    )
    await log.append(second)
    await log.append(first)
    assert await log.history(principle_id) == [first, second]
