from pydantic import BaseModel

from jarvis.contracts import Evidence, PlaceNote


class WorkerAnswer(BaseModel):
    """The JSON reply of a worker.

    `speech` is at most four spoken sentences of prose that name wiki pages in words and is
    spoken verbatim; a reply may hold its speech alone. `detail` is the full answer for the
    terminal, with paths and quotes.
    `sources` lists the wiki paths and URLs the worker read, and `confidence` runs from 0 to 1.
    `evidence` lists the quotes the answer rests on, each with its file, its line and the quoted
    text. `places` lists the folders and files the worker noted, each with a line on what it
    holds.
    """

    speech: str
    detail: str = ""
    sources: list[str] = []
    evidence: list[Evidence] = []
    places: list[PlaceNote] = []
    confidence: float | None = None
