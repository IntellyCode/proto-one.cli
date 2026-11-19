START_TASK_SCHEMA = {
    "type": "object",
    "properties": {
        "said": {
            "type": "string",
            "description": (
                "The person's own words that asked for this, word for word as you heard them, "
                "across turns when the request took several."
            ),
        },
        "question": {
            "type": "string",
            "description": (
                "What the task is to do, phrased so it stands alone without the conversation."
            ),
        },
        "done_when": {
            "type": "string",
            "description": (
                "What the result must show for the task to be done, for example 'the three "
                "figures with the page each comes from' or 'the tests pass'."
            ),
        },
        "effort": {
            "type": "string",
            "enum": ["low", "medium", "high"],
            "description": (
                "low for a single lookup, medium for a synthesis, high for hard research or a "
                "change across several files."
            ),
        },
        "model": {
            "type": "string",
            "enum": ["haiku", "sonnet", "opus"],
            "description": (
                "The model this work runs on: haiku for quick and simple work and for actions "
                "in the owner's apps, sonnet for moderate work, opus for hard work where speed "
                "matters less."
            ),
        },
        "cwd": {
            "type": "string",
            "description": (
                "The absolute folder to work in. Leave it out to work in your whole folder."
            ),
        },
        "writes": {
            "type": "array",
            "items": {"type": "string"},
            "description": (
                "The absolute folders the task may change files in. Leave it out for a task that "
                "only reads. A writing task needs the owner's own request."
            ),
        },
        "deliver": {
            "type": "string",
            "enum": ["now", "on_ask"],
            "description": (
                "now to bring the result back as soon as it is done; on_ask when the person says "
                "to tell them only when they ask, or to keep the result until they ask for it."
            ),
        },
        "screen": {
            "type": "boolean",
            "description": (
                "true for a task that works at the owner's screen: it looks at his front window, "
                "types into the field he is in and fills his clipboard. Leave it out for every "
                "other task."
            ),
        },
        "persistent": {
            "type": "boolean",
            "description": (
                "true for work that stays with the owner while he works on it, such as his "
                "screen, a design session or a long collaboration: it keeps its session and "
                "waits for his next words after each answer, until you end it with cancel_task "
                "or it rests quiet for a while. A screen task is always persistent."
            ),
        },
    },
    "required": ["said", "question", "done_when", "effort", "model"],
}

WORKER_TYPE_PROPERTY = {
    "type": "string",
    "description": (
        "The slug of the worker type from '## My worker types' whose kind of work this task "
        "is. Leave it out when none fits."
    ),
}

SKILLS_PROPERTY = {
    "type": "array",
    "items": {"type": "string"},
    "description": (
        "The names from '## My skills' whose text goes into the worker's instructions from the "
        "start. Name only skills whose work the task needs."
    ),
}


def start_task_schema(typed: bool, skilled: bool) -> dict:
    """Returns the `start_task` schema.

    The base properties gain `worker_type` when `typed` and `skills` when `skilled`.
    """
    properties = dict(START_TASK_SCHEMA["properties"])
    if typed:
        properties["worker_type"] = WORKER_TYPE_PROPERTY
    if skilled:
        properties["skills"] = SKILLS_PROPERTY
    return {**START_TASK_SCHEMA, "properties": properties}

MESSAGE_TASK_SCHEMA = {
    "type": "object",
    "properties": {
        "task_id": {"type": "string", "description": "The id of the task, K-..."},
        "text": {
            "type": "string",
            "description": (
                "The message: a correction, a new detail or a follow-up request, written so the "
                "task can act on it."
            ),
        },
    },
    "required": ["task_id", "text"],
}

TASK_ID_SCHEMA = {
    "type": "object",
    "properties": {"task_id": {"type": "string", "description": "The id of the task, K-..."}},
    "required": ["task_id"],
}

RELAUNCH_TASK_SCHEMA = {
    "type": "object",
    "properties": {
        "task_id": {"type": "string", "description": "The id of the task, K-..."},
        "effort": {
            "type": "string",
            "enum": ["low", "medium", "high"],
            "description": (
                "The task's new effort: low for a single lookup, medium for a synthesis, high for "
                "hard research or a change across several files."
            ),
        },
        "model": {
            "type": "string",
            "enum": ["haiku", "sonnet", "opus"],
            "description": (
                "The task's new model: haiku for quick and simple work, sonnet for moderate "
                "work, opus for hard work where speed matters less."
            ),
        },
        "note": {"type": "string", "description": "What changed, for the task to read."},
        "writes": {
            "type": "array",
            "items": {"type": "string"},
            "description": (
                "The absolute folders the task may change files in from now on, for a task the "
                "owner started whose own words for it meant changing files there."
            ),
        },
    },
    "required": ["task_id"],
}

ANSWER_TASK_SCHEMA = {
    "type": "object",
    "properties": {
        "task_id": {"type": "string", "description": "The id of the task, K-..."},
        "answer": {
            "type": "string",
            "description": "The answer the task asked for, phrased so it can act on it.",
        },
    },
    "required": ["task_id", "answer"],
}
