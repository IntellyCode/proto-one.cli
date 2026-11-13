RECALL_DEEP_DESCRIPTION = (
    "Searches every saved memory, archived ones included, and the turns of all past "
    "conversations, optionally within a time range."
)

RECALL_DEEP_SCHEMA = {
    "type": "object",
    "properties": {
        "query": {"type": "string", "description": "What to search the saved memories for."},
        "since": {
            "type": "string",
            "description": "Earliest creation time, ISO 8601 local, for example 2026-11-04T00:00.",
        },
        "until": {
            "type": "string",
            "description": "Latest creation time, ISO 8601 local, for example 2026-11-05T23:59.",
        },
    },
    "required": ["query"],
}
