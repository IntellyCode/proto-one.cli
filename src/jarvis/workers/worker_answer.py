from pydantic import BaseModel


class WorkerAnswer(BaseModel):
    """The JSON reply of a worker.

    `speech` is at most four spoken sentences of prose that name wiki pages in words and is
    spoken verbatim. `detail` is the full answer for the terminal, with paths and quotes.
    `sources` lists the wiki paths and URLs the worker read, and `confidence` runs from 0 to 1.
    """

    speech: str
    detail: str
    sources: list[str]
    confidence: float
