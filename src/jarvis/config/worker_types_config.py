from pydantic import BaseModel, NonNegativeInt, PositiveFloat, PositiveInt


class WorkerTypesConfig(BaseModel):
    """The skill pass's evidence window, thresholds and guards, and System 1's menu length.

    The pass reads the tasks finished in the last `window_days` days, at most `max_tasks` of
    them, newest first. A new type rests on at least `min_tasks` open tasks started on at least
    `min_days` different days. One pass writes at most `max_new` new types and `max_revisions`
    revisions and escalates at most `max_escalations` items, and a skill text it writes holds
    at most `max_skill_chars` characters. `menu_max` is the number of types System 1's session
    prompt lists, and `budget_usd` caps the pass's session cost.
    """

    window_days: PositiveInt
    max_tasks: PositiveInt
    min_tasks: PositiveInt
    min_days: PositiveInt
    max_new: PositiveInt
    max_revisions: PositiveInt
    max_escalations: NonNegativeInt
    max_skill_chars: PositiveInt
    menu_max: PositiveInt
    budget_usd: PositiveFloat
