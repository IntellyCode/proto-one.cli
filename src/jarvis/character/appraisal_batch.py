from pydantic import BaseModel

from jarvis.contracts import AppraisalDraft


class AppraisalBatch(BaseModel):
    """The reply of the appraise pass: the appraisals Claude writes for one conversation."""

    appraisals: list[AppraisalDraft]
