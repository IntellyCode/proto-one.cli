from pydantic import BaseModel


class SkillEscalation(BaseModel):
    """One item the skill pass hands to Opus.

    `item` is a type's slug or `new`, `tasks` the tasks it rests on, `question` the question the
    stronger model answers and `reason` why the pass leaves it to that model.
    """

    item: str
    tasks: list[str] = []
    question: str
    reason: str = ""
