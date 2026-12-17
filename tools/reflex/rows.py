"""Rows of the v3 schema and the fill of `{A}` and `{U}` before rendering."""

import json
import random
import re
from pathlib import Path

from pydantic import BaseModel, ConfigDict

ASSISTANT_NAMES = [
    "Jarvis", "Friday", "Nova", "Max", "Ada", "Echo", "Iris", "Atlas", "Juno", "Felix", "Sage",
    "Orion",
]  # fmt: skip
FIRST_NAMES = [
    "Alex", "Sam", "Maya", "Tom", "Lena", "Ben", "Nora", "Leo", "Priya", "Jonas", "Elena", "Omar",
    "Hannah", "Marco", "Ines", "Kai",
]  # fmt: skip
JARVIS_SHARE = 0.25
LIVE_ASSISTANT = "Jarvis"
LIVE_ADDRESS = "sir"


class Row(BaseModel):
    """One row of a v3 dataset; fields beyond these are ignored."""

    model_config = ConfigDict(extra="ignore")

    id: str
    source: str
    group: str
    prev: str | None = None
    user: str
    label: str
    assistant_style: str | None = None


class Filled(BaseModel):
    """A row's previous line and utterance with `{A}` and `{U}` filled."""

    prev: str | None
    user: str


def read_rows(path: Path) -> list[Row]:
    """Returns the rows of a JSON-lines file."""
    return [Row(**json.loads(line)) for line in path.read_text().splitlines() if line.strip()]


def delete_slot(text: str) -> str:
    """Removes `{U}` with its comma and spaces, leaving clean text."""
    starts = text.startswith("{U}")
    text = re.sub(r"\s*,\s*\{U\}", "", text)
    text = re.sub(r"\{U\}\s*,\s*", "", text)
    text = re.sub(r"\s*\{U\}", "", text)
    text = re.sub(r"\s{2,}", " ", text).strip()
    return text[:1].upper() + text[1:] if starts else text


def fill_text(text: str | None, assistant: str, address: str) -> str | None:
    """Fills `{A}` with the assistant's name and `{U}` with the address ("" deletes the slot)."""
    if text is None:
        return None
    text = text.replace("{A}", assistant)
    if address == "":
        return delete_slot(text)
    starts = text.startswith("{U}")
    text = text.replace("{U}", address)
    return text[:1].upper() + text[1:] if starts else text


def live_fill(row: Row) -> Filled:
    """Fills a row as live inference does: the assistant is Jarvis, the owner is addressed as sir."""
    return Filled(
        prev=fill_text(row.prev, LIVE_ASSISTANT, LIVE_ADDRESS),
        user=fill_text(row.user, LIVE_ASSISTANT, LIVE_ADDRESS),
    )


def group_names(groups: list[str], seed: int) -> dict[str, str]:
    """Draws the assistant's name per group: Jarvis in a quarter of them, the others uniformly."""
    ordered = sorted(set(groups))
    random.Random(f"{seed}|names").shuffle(ordered)
    jarvis = round(len(ordered) * JARVIS_SHARE)
    rng = random.Random(f"{seed}|other-names")
    return {
        group: ASSISTANT_NAMES[0] if position < jarvis else rng.choice(ASSISTANT_NAMES[1:])
        for position, group in enumerate(ordered)
    }


def group_address(group: str, style: str | None, seed: int) -> str:
    """Draws a group's form of address by the assistant's style ("" for none)."""
    rng = random.Random(f"{seed}|address|{group}")
    formal = rng.choice(["sir", "ma'am"])
    first = rng.choice(FIRST_NAMES)
    kind = (style or "").split(":")[0].strip().lower()
    if kind == "butler":
        return formal
    if kind in ("casual friend", "casual", "chatty"):
        return rng.choice([first, ""])
    if kind == "terse":
        return ""
    return rng.choice(["sir", "ma'am", first, ""])


def fill_rows(rows: list[Row], seed: int = 0) -> list[Filled]:
    """Fills every row: synthetic rows by group and style, other rows as live inference does."""
    names = group_names([row.group for row in rows if row.source == "synth"], seed)
    filled = []
    for row in rows:
        if row.source != "synth":
            filled.append(live_fill(row))
            continue
        address = group_address(row.group, row.assistant_style, seed)
        filled.append(
            Filled(
                prev=fill_text(row.prev, names[row.group], address),
                user=fill_text(row.user, names[row.group], address),
            )
        )
    return filled
