import time

from jarvis.contracts import ProposalResolved
from jarvis.memory.database import Database
from jarvis.memory.proposal_store import ProposalStore
from tests.contracts.samples import SPEECH_PROPOSAL


def proposal(proposal_id: str, source_ref: str, created_ts: float):
    return SPEECH_PROPOSAL.model_copy(
        update={"proposal_id": proposal_id, "source_ref": source_ref, "created_ts": created_ts}
    )


async def test_resolve_updates_outcome_and_delivered_refs(database: Database):
    store = ProposalStore(database)
    start = time.time()
    await store.record(proposal("Q-1", "K-1", 1.0), "deferred")
    await store.record(proposal("Q-2", "K-2", 2.0), "accepted")
    await store.resolve(ProposalResolved(ts=start + 1.0, proposal_id="Q-2", source_ref="K-2",
                                         outcome="delivered"))
    assert await store.delivered_refs(start) == {"K-2"}
    assert await store.delivered_refs(start + 2.0) == set()

