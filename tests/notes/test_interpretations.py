import datetime
import os

import pytest

from jarvis.notes import Notes
from jarvis.notes.interpretations import Interpretations

MOMENT = datetime.datetime(2026, 12, 29, 22, 15, 0)


class Clock:
    """A local clock the test sets; `Interpretations` calls it for every write."""

    def __init__(self, moment: datetime.datetime):
        self.moment = moment

    def __call__(self) -> datetime.datetime:
        """Returns the moment the test has set."""
        return self.moment


@pytest.fixture
def clock() -> Clock:
    return Clock(MOMENT)


@pytest.fixture
def interpretations(tmp_path, clock) -> Interpretations:
    return Interpretations(tmp_path / "interpretations", clock)


def _save(
    interpretations: Interpretations, name: str, text: str = "The first paragraph.\n", waits=True
):
    return interpretations.draft(name).save(
        "Why the lamp flickers", "The lamp is on a loose wire.", waits, text
    )


def test_a_save_writes_the_interpretation_into_open_or_ready_by_the_wait_flag(interpretations):
    assert "lamp-flicker" in _save(interpretations, "lamp-flicker", waits=True)
    assert "desk-noise" in _save(interpretations, "desk-noise", waits=False)
    assert interpretations.find("lamp-flicker").folder == "open"
    assert interpretations.find("desk-noise").folder == "ready"


def test_a_saved_file_holds_the_title_the_time_the_summary_and_the_text(interpretations):
    _save(interpretations, "lamp-flicker")
    text = interpretations.find("lamp-flicker").text
    assert "Why the lamp flickers" in text
    assert "Written 2026-12-29 22:15" in text
    assert "The lamp is on a loose wire." in text
    assert "The first paragraph." in text
    assert text.index("## Summary") < text.index("The lamp is on a loose wire.")
    assert text.index("The lamp is on a loose wire.") < text.index("The first paragraph.")


def _versions(interpretations: Interpretations, name: str) -> dict[str, bytes]:
    folder = interpretations.root / "versions" / name
    return {path.name: path.read_bytes() for path in folder.glob("*.md")}


def test_an_interpretation_is_kept_as_it_stood_when_a_new_one_replaces_it_also_twice_in_one_second(
    interpretations,
):
    for text in ("First.", "Second.", "Third."):
        interpretations.draft("lamp-flicker").save("Title", "Summary.", True, text)

    versions = _versions(interpretations, "lamp-flicker")
    assert sorted(versions) == ["2026-12-29-221500-2.md", "2026-12-29-221500.md"]
    assert b"First." in versions["2026-12-29-221500.md"]
    assert b"Second." in versions["2026-12-29-221500-2.md"]


def test_a_draft_keeps_no_copy_of_its_own_text_and_one_of_what_he_wrote_in_between(interpretations):
    draft = interpretations.draft("lamp-flicker")
    draft.save("Title", "Summary.", True, "The lamp is dim.")
    draft.edit("dim", "flickering")
    assert _versions(interpretations, "lamp-flicker") == {}

    path = interpretations.find("lamp-flicker").path
    path.write_text(path.read_text() + "I changed the bulb.\n")
    draft.save("Title", "Summary.", True, "The lamp is new.")

    [kept] = _versions(interpretations, "lamp-flicker").values()
    assert b"I changed the bulb." in kept


def test_an_edit_before_any_save_is_refused_and_nothing_is_written(interpretations):
    with pytest.raises(ValueError):
        interpretations.draft("lamp-flicker").edit("paragraph", "passage")
    assert not interpretations.root.exists()


def test_an_edit_changes_the_interpretation(interpretations):
    draft = interpretations.draft("lamp-flicker")
    draft.save("Title", "Summary.", True, "The lamp is dim.")
    draft.edit("dim", "flickering")
    assert "The lamp is flickering." in interpretations.find("lamp-flicker").text


def test_an_edit_matching_no_text_or_several_places_is_refused_and_changes_nothing(interpretations):
    draft = interpretations.draft("lamp-flicker")
    draft.save("Title", "Summary.", True, "The bulb, the bulb.")
    before = interpretations.find("lamp-flicker").text
    with pytest.raises(ValueError):
        draft.edit("socket", "plug")
    with pytest.raises(ValueError, match=r"\b2\b"):
        draft.edit("bulb", "lamp")
    assert interpretations.find("lamp-flicker").text == before


def test_the_written_time_is_read_from_its_line_whenever_the_file_was_touched(interpretations):
    _save(interpretations, "mail")
    path = interpretations.root / "open" / "mail.md"
    path.write_text(path.read_text(encoding="utf-8") + "Added by hand.\n", encoding="utf-8")
    os.utime(path, (0, 0))

    assert interpretations.find("mail").written == MOMENT


@pytest.mark.parametrize("line", ["", "Written 2026-13-45 99:99\n"])
def test_an_interpretation_without_a_readable_written_line_takes_the_time_of_its_file(
    interpretations, line
):
    _write(interpretations, "open", "mail", f"Title\n{line}")
    os.utime(interpretations.root / "open" / "mail.md", (0, 0))

    assert interpretations.find("mail").written == datetime.datetime.fromtimestamp(0)


def test_close_keeps_the_file_with_its_date_and_reason_and_a_save_opens_it_again(
    interpretations, clock
):
    _save(interpretations, "lamp-flicker")
    clock.moment = datetime.datetime(2026, 12, 30, 9, 0)
    interpretations.close("lamp-flicker", "  The owner fixed the wire.  ")
    closed = interpretations.find("lamp-flicker")
    assert closed.folder == "closed"
    assert "2026-12-30" in closed.closing_line
    assert "The owner fixed the wire." in closed.closing_line
    with pytest.raises(ValueError):
        interpretations.close("lamp-flicker", "again")
    assert interpretations.find("lamp-flicker").folder == "closed"
    _save(interpretations, "lamp-flicker", waits=False)
    assert interpretations.find("lamp-flicker").folder == "ready"
    assert not (interpretations.root / "closed" / "lamp-flicker.md").exists()


def test_the_index_names_title_summary_time_and_count_of_open_interpretations(interpretations):
    _save(interpretations, "lamp-flicker")
    index = interpretations.index()
    assert "Interpretations: 1" in index
    assert "lamp-flicker" in index
    assert "Why the lamp flickers" in index
    assert "The lamp is on a loose wire." in index
    assert "2026-12-29 22:15" in index


def test_the_index_lists_a_closed_interpretation_by_name_title_and_closing_reason(interpretations):
    _save(interpretations, "desk-noise", waits=False)
    interpretations.close("desk-noise", "Settled by the owner.")
    index = interpretations.index()
    assert "desk-noise" in index
    assert "Why the lamp flickers" in index
    assert "Settled by the owner." in index
    assert "Interpretations:" not in index


def test_an_interpretation_the_owner_wrote_without_a_summary_is_listed_by_its_title(
    interpretations,
):
    folder = interpretations.root / "open"
    folder.mkdir(parents=True)
    (folder / "lamp-flicker.md").write_text("Just a title I typed\n", encoding="utf-8")
    assert interpretations.find("lamp-flicker").title == "Just a title I typed"
    index = interpretations.index()
    assert "lamp-flicker" in index
    assert "Just a title I typed" in index
    assert "Interpretations: 1" in index


def test_an_invalid_name_is_refused_and_an_absent_interpretation_is_none(interpretations):
    with pytest.raises(ValueError):
        interpretations.draft("Lamp Flicker")
    assert interpretations.find("../lamp") is None
    assert interpretations.find("absent-interpretation") is None
    assert interpretations.index() == ""


def test_notes_exposes_the_interpretations_on_the_clock_it_was_given(tmp_path, clock):
    notes = Notes(tmp_path / "memory", tmp_path / "skills", 1000, now=clock)
    notes.interpretations.draft("lamp-flicker").save("Title", "Summary.", True, "Text.")
    assert notes.interpretations.find("lamp-flicker").written == MOMENT
    assert (tmp_path / "memory" / "interpretations" / "open" / "lamp-flicker.md").is_file()


def _write(interpretations: Interpretations, folder: str, name: str, text: str):
    """Writes a file of interpretation `name` as the owner's editor does."""
    path = interpretations.root / folder / f"{name}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _two_copies(interpretations: Interpretations) -> bytes:
    """Saves to `open/`, then writes an older copy with a line of the owner's back into `ready/`."""
    _save(interpretations, "mail", text="The thought.")
    os.utime(interpretations.root / "open" / "mail.md", (0, 0))
    _write(interpretations, "ready", "mail", "Your mail\n\nOnly people.\n")
    return (interpretations.root / "ready" / "mail.md").read_bytes()


def _every_file(interpretations: Interpretations) -> str:
    return "".join(path.read_text(encoding="utf-8") for path in interpretations.root.rglob("*.md"))


def test_a_copy_written_back_is_listed_once_and_the_one_written_last_is_the_interpretation(
    interpretations,
):
    _two_copies(interpretations)

    assert interpretations.index().count("Your mail") == 1
    assert interpretations.find("mail").folder == "ready"
    assert "Only people." in interpretations.find("mail").text


@pytest.mark.parametrize("action", ["save", "close"])
def test_a_save_and_a_close_keep_every_copy_byte_for_byte_and_leave_one_file(
    interpretations, action
):
    written_back = _two_copies(interpretations)
    first = (interpretations.root / "open" / "mail.md").read_bytes()

    if action == "save":
        _save(interpretations, "mail", text="A new thought.")
    else:
        interpretations.close("mail", "Settled.")

    assert sorted(_versions(interpretations, "mail").values()) == sorted([first, written_back])
    assert len(list(interpretations.root.glob("[orc]*/mail.md"))) == 1


def test_a_copy_written_back_after_closing_leaves_the_interpretation_closed(interpretations):
    _save(interpretations, "mail")
    old = interpretations.find("mail").text
    interpretations.close("mail", "Settled.")
    _write(interpretations, "open", "mail", old + "Only people.\n")

    assert interpretations.find("mail").folder == "closed"
    assert "Interpretations:" not in interpretations.index()


def test_an_interpretation_closed_while_a_draft_is_open_stays_closed(interpretations):
    _save(interpretations, "mail")
    draft = interpretations.draft("mail")
    interpretations.close("mail", "Not wanted.")

    for _ in range(2):
        with pytest.raises(ValueError, match="Not wanted"):
            draft.save("Title", "Summary.", True, "A new text.")

    assert draft.closed_meanwhile
    assert interpretations.find("mail").folder == "closed"
    assert "A new text." not in _every_file(interpretations)


def test_an_interpretation_closed_after_a_save_takes_no_further_write_of_that_draft(
    interpretations,
):
    draft = interpretations.draft("mail")
    draft.save("Title", "Summary.", True, "The lamp is dim.")
    interpretations.close("mail", "Not wanted.")

    with pytest.raises(ValueError):
        draft.edit("dim", "dark")
    with pytest.raises(ValueError):
        draft.save("Title", "Summary.", True, "A new text.")
    assert interpretations.find("mail").folder == "closed"


def test_an_interpretation_in_another_encoding_is_read_and_its_bytes_are_kept(interpretations):
    _save(interpretations, "mail")
    path = interpretations.root / "open" / "mail.md"
    written = path.read_bytes() + "Caf\u00e9 only.\n".encode("latin-1")
    path.write_bytes(written)

    assert "mail" in interpretations.index()
    assert "only." in interpretations.find("mail").text
    _save(interpretations, "mail", text="A new text.")

    assert list(_versions(interpretations, "mail").values()) == [written]
