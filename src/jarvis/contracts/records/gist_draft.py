from typing import Literal

from pydantic import BaseModel


class GistDraft(BaseModel):
    """A gist written by Claude: two paragraphs of 60 to 170 words with 3 to 8 recall cues.

    `relation` states how the page relates to the concepts named in `concept_slugs`.
    """

    text: str
    cues: list[str]
    relation: Literal["defines", "extends", "applies", "challenges"] | None
    concept_slugs: list[str]
