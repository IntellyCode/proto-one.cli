import glob
import importlib
import re
from pathlib import Path

import pytest

from jarvis.mac.mail_tools import mail_search

MODULES = sorted(
    f"jarvis.mac.{Path(path).stem}"
    for path in glob.glob(str(Path(__file__).parents[2] / "src" / "jarvis" / "mac" / "*_tools.py"))
    if Path(path).stem != "mac_tools"
)


def definitions() -> list[tuple]:
    found = [mail_search(7)]
    for name in MODULES:
        for value in vars(importlib.import_module(name)).values():
            if (
                isinstance(value, tuple)
                and len(value) >= 3
                and isinstance(value[0], str)
                and isinstance(value[1], str)
                and isinstance(value[2], dict)
            ):
                found.append(value)
    return found


DEFINITIONS = definitions()


def test_the_modules_hold_every_definition():
    assert len(DEFINITIONS) >= 90


@pytest.mark.parametrize("definition", DEFINITIONS, ids=[d[0] for d in DEFINITIONS])
def test_a_description_is_one_sentence_then_bullets(definition):
    first, *rest = definition[1].split("\n")
    assert first.endswith(".")
    assert not re.search(r"\.\s", first)
    if rest:
        assert rest[0] == ""
    assert all(line.startswith("- ") for line in rest[1:] if line)
