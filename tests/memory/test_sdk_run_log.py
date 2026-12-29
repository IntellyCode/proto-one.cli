from jarvis.memory.database import Database
from jarvis.memory.sdk_run_log import SdkRunLog
from tests.contracts.samples import SDK_RUN_RECORD


async def test_a_recorded_run_is_stored_with_its_cost(database: Database):
    await SdkRunLog(database).record(SDK_RUN_RECORD)
    row = await database.run(
        lambda connection: connection.execute("SELECT run_id, cost_usd FROM sdk_runs").fetchone()
    )
    assert tuple(row) == (SDK_RUN_RECORD.run_id, SDK_RUN_RECORD.cost_usd)
