from typing import Any


def observation(quote: str, turn_id: str, **fields: Any) -> dict[str, Any]:
    return {
        "kind": "preference",
        "quote": quote,
        "turn_id": turn_id,
        "scope_tags": ["voice"],
        "polarity": "dislike",
        "explicit": True,
        "about": "style",
        **fields,
    }


def capture(
    observations: list[dict] | None = None,
    labels: list[dict] | None = None,
    retractions: list[dict] | None = None,
) -> dict[str, Any]:
    return {
        "observations": observations or [],
        "labels": labels or [],
        "retractions": retractions or [],
    }
