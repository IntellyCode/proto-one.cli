from pydantic import BaseModel

from jarvis.contracts import AppraisalDraft


class AppraisalBatch(BaseModel):
    """The reply of the appraise pass for one conversation.

    `appraisals` holds the appraisals Claude writes; `plays_along` holds the turn ids of the
    humour attempts the owner played along with.
    """

    appraisals: list[AppraisalDraft]
    plays_along: list[str] = []
