from dataclasses import dataclass


@dataclass(frozen=True)
class WikiFacts:
    """A wiki page's front matter, title, tags and body."""

    front: dict
    title: str
    tags: list[str]
    body: str
