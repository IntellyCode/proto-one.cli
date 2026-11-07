from pydantic import BaseModel


class SentenceVerdict(BaseModel):
    """The judgement of sentence `index` against the evidence.

    `evidence` quotes at most 20 words of the evidence that decide the verdict.
    """

    index: int
    supported: bool
    evidence: str
