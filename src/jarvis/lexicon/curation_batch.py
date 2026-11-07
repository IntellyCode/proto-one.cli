from pydantic import BaseModel

from jarvis.lexicon.curation_decision import CurationDecision


class CurationBatch(BaseModel):
    """The reply of one curation query: one decision per judged span."""

    decisions: list[CurationDecision]
