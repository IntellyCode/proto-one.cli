from pydantic import Field

from jarvis.notes.thread_folder import SLUG
from jarvis.tools import Args

NAME_CHARS = 80
"""The longest name of a subject, which names its interpretation file."""


class Subject(Args):
    """One subject the finder hands on; the arguments of `interpret_subject`."""

    name: str = Field(
        pattern=SLUG.pattern,
        max_length=NAME_CHARS,
        description=(
            "A short kebab-case name, for example 'mail-while-busy'. A subject that has an "
            "interpretation is handed on under that interpretation's name, exactly as the index of "
            "interpretations writes it, so that the new interpretation takes the old one's place. "
            "A new name means a new interpretation."
        ),
    )
    subject: str = Field(
        min_length=1, description="Which subject it is, in a sentence or two, in plain words."
    )
    where_to_look: str = Field(
        min_length=1,
        description="The days and moments, the threads and the earlier interpretation to start "
        "from.",
    )
