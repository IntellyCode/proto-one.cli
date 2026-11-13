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
        "kind": {
            "type": "string",
            "enum": ["answer", "research", "code", "write"],
            "description": (
                "answer for a question with one answer, research for an open inquiry, code for "
                "changing or running code, write for writing or editing documents."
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
                "The worker's model, chosen by the task's stakes and difficulty: haiku for fast "
                "execution with little reasoning, a fixed template or a short horizon; sonnet for "
                "ordinary work that needs some thought and the context, where a slower reply is "
                "fine; opus for deep reasoning and understanding, where a mistake is costly or "
                "hard to reverse. Leave it out for the default worker model."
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
    },
    "required": ["said", "question", "done_when", "kind", "effort"],
}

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
            "description": "The task's new model, chosen by its stakes and difficulty.",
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
