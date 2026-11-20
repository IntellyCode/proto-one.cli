from collections.abc import Callable

from jarvis.config.skills_config import SkillsConfig
from jarvis.skills.new_type import NewType
from jarvis.skills.task_case import TaskCase
from jarvis.skills.type_revision import TypeRevision
from jarvis.skills.worker_type import SLUG, WorkerType

NAME_CHARS = 40
DRAFT_WHEN_CHARS = 160


class DraftCheck:
    """The evidence and size rules a draft of the skill pass meets before it is written.

    A new type needs a name that is a free slug of up to 40 characters, a `when` line of one
    line and 1 to 160 characters, a non-empty skill text, and at
    least `min_tasks` cited tasks of type none that sit outside every type's `tasks` list, started
    on at least `min_days` different days.
    A revision needs an active type, the same line and text sizes, and one cited task that ran
    under the type after its latest revision. The line rule applies to a `when` that differs from
    the type's own. A slug equal to the name of one of the owner's skills is taken.
    """

    def __init__(self, config: SkillsConfig, owner_names: Callable[[], set[str]]):
        self._config = config
        self._owner_names = owner_names

    def new(
        self,
        draft: NewType,
        cases: list[TaskCase],
        kinds: list[WorkerType],
        taken: Callable[[str], bool],
    ) -> tuple[str | None, list[str]]:
        """Returns the first rule `draft` breaks with an empty list, or None and its valid task ids.

        The valid ids keep the draft's order with duplicates collapsed, and name each task whose
        ran under no kind's slug and whose id sits outside every kind's `tasks`.

        Args:
            draft: The new type to check.
            cases: The tasks the pass read.
            kinds: The types on disk.
            taken: Whether a type folder holds the slug.

        Returns:
            The reason the draft is dropped and an empty list, or None and the valid ids.
        """
        slug = draft.name.strip()
        if len(slug) > NAME_CHARS or not SLUG.fullmatch(slug):
            return (
                f"its name is a slug of lower-case letters, digits and hyphens up to "
                f"{NAME_CHARS} characters",
                [],
            )
        if taken(slug) or slug in self._owner_names():
            return f"the slug {slug} is taken", []
        reason = self._when_reason(draft.when.strip())
        if reason is not None:
            return reason, []
        reason = self._skill_reason(draft.skill.strip())
        if reason is not None:
            return reason, []
        by_id = {case.record.task_id: case for case in cases}
        listed = {task for kind in kinds for task in kind.tasks}
        valid = [
            task
            for task in dict.fromkeys(draft.tasks)
            if task in by_id
            and not by_id[task].runs_under_any([kind.slug for kind in kinds])
            and task not in listed
        ]
        if len(valid) < self._config.min_tasks:
            return f"it rests on {len(valid)} open tasks, below {self._config.min_tasks}", []
        days = {by_id[task].day for task in valid}
        if len(days) < self._config.min_days:
            return f"its tasks span {len(days)} days, below {self._config.min_days}", []
        return None, valid

    def revision(
        self, draft: TypeRevision, cases: list[TaskCase], kinds: list[WorkerType]
    ) -> str | None:
        """Returns the first rule `draft` breaks, or None when it passes.

        A `when` line equal to the type's own passes the line rule.

        Args:
            draft: The revision to check.
            cases: The tasks the pass read.
            kinds: The types on disk.

        Returns:
            The reason the draft is dropped, or None when it passes.
        """
        kind = next((kind for kind in kinds if kind.slug == draft.type), None)
        if kind is None:
            return f"no type is called {draft.type}"
        if kind.retired:
            return f"{draft.type} is retired"
        if draft.when is not None and draft.when.strip() != kind.when.strip():
            reason = self._when_reason(draft.when.strip())
            if reason is not None:
                return reason
        reason = self._skill_reason(draft.skill.strip())
        if reason is not None:
            return reason
        by_id = {case.record.task_id: case for case in cases}
        if not any(
            task in by_id
            and by_id[task].runs_under(kind.slug)
            and (by_id[task].record.finished_ts or 0.0) > kind.updated_ts
            for task in draft.tasks
        ):
            return "none of its tasks ran under the type since its last revision"
        return None

    def _when_reason(self, when: str) -> str | None:
        """Returns the reason a `when` line falls outside its shape, or None."""
        if "\n" not in when and 1 <= len(when) <= DRAFT_WHEN_CHARS:
            return None
        return f"its when line is one line of 1 to {DRAFT_WHEN_CHARS} characters"

    def _skill_reason(self, skill: str) -> str | None:
        """Returns the reason a skill text is empty, or None."""
        if skill:
            return None
        return "its skill text is empty"
