from jarvis.contracts import ConversationRecord
from jarvis.memory.conversation_store import ConversationStore
from jarvis.sleep.maintenance_jobs import Pending


class AppraisalQueue:
    """The conversations of this run that await the character appraisal.

    `watch` wraps the ingest and capture queries of the end tier and records every conversation
    they return. `pending` is the appraisal's query: the recorded conversations that neither
    `pending_ingest` nor `pending_capture` returns any more, oldest first, each returned once.
    """

    def __init__(self, conversations: ConversationStore) -> None:
        self._conversations = conversations
        self._waiting: dict[str, ConversationRecord] = {}

    def watch(self, pending: Pending) -> Pending:
        """Returns `pending` recording each conversation it returns."""

        async def recorded() -> list[ConversationRecord]:
            records = await pending()
            self._waiting.update({record.conversation_id: record for record in records})
            return records

        return recorded

    async def pending(self) -> list[ConversationRecord]:
        """Returns the recorded conversations whose ingest and capture both finished."""
        conversations = self._conversations
        busy = {
            record.conversation_id
            for record in [
                *await conversations.pending_ingest(),
                *await conversations.pending_capture(),
            ]
        }
        due = [record for key, record in self._waiting.items() if key not in busy]
        for record in due:
            del self._waiting[record.conversation_id]
        return sorted(due, key=lambda record: record.started_ts)
