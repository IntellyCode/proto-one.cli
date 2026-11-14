from typing import Literal, Self

from pydantic import BaseModel, Field, model_validator

from jarvis.contracts import AppraisalDraft, GistDraft, PredictionGrade


class HeartbeatOutcome(BaseModel):
    """The reply to the page-read query of a wiki read tick.

    A read returns a `gist` and a `grade` of the tick's prediction with a quote from the page;
    both are None in the quiet outcome of the `QUIET` sentinel. `outcome` is `finding` only when
    the page holds one. `importance` runs from 0 to 10, and a finding that is `worth_saying`
    carries the `instruction` the responder phrases for the owner. `appraisal` is at most one
    appraisal of the read. `on_subject` is the reader's judgement of whether a steered read bore
    on the owner's interest, and None for an undirected read.
    """

    outcome: Literal["quiet", "finding"]
    summary: str
    question: str | None
    worth_saying: bool
    importance: int = Field(ge=0, le=10)
    instruction: str | None
    gist: GistDraft | None
    grade: PredictionGrade | None
    appraisal: AppraisalDraft | None
    on_subject: bool | None = None

    @model_validator(mode="after")
    def _instruction_when_worth_saying(self) -> Self:
        if self.worth_saying and self.instruction is None:
            raise ValueError("a finding worth saying carries an instruction")
        return self
