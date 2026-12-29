"""The reply and parameter schemas the Mac tool sets share.

`N` and `LIMIT` are the count parameters of their listing tools.
"""

ALREADY = "You already said so; the reply ends here unless more was asked."
N = {
    "type": "integer",
    "minimum": 1,
    "maximum": 200,
    "default": 20,
    "description": "How many to list, at most 200; 20 by default.",
}
LIMIT = {
    "type": "integer",
    "minimum": 1,
    "maximum": 200,
    "default": 50,
    "description": "How many to list, at most 200; 50 by default.",
}
