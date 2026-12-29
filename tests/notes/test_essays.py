import datetime
import os

import pytest

from jarvis.notes import Notes
from jarvis.notes.essays import Essays

MOMENT = datetime.datetime(2026, 12, 29, 22, 15, 0)


class Clock:
    """A local clock the test sets; `Essays` calls it for every write."""

    def __init__(self, moment: datetime.datetime):
        self.moment = moment

    def __call__(self) -> datetime.datetime:
        """Returns the moment the test has set."""
        return self.moment


@pytest.fixture
def clock() -> Clock:
    return Clock(MOMENT)


@pytest.fixture
def essays(tmp_path, clock) -> Essays:
    return Essays(tmp_path / "interpretations", clock)


def _save(essays: Essays, name: str, essay: str = "The first paragraph.\n", waits=True):
    return essays.draft(name).save(
        "Why the lamp flickers", "The lamp is on a loose wire.", waits, essay
    )


def test_a_save_writes_the_essay_into_open_or_ready_by_the_wait_flag(essays):
    assert _save(essays, "lamp-flicker", waits=True) == "Saved the essay lamp-flicker in open."
    assert _save(essays, "desk-noise", waits=False).endswith("in ready.")
    assert essays.find("lamp-flicker").folder == "open"
    assert essays.find("desk-noise").folder == "ready"
    text = essays.find("lamp-flicker").text
    assert text == (
        "Why the lamp flickers\nWritten 2026-12-29 22:15\n\n"
        "## Summary\nThe lamp is on a loose wire.\n\n"
        "## Essay\nThe first paragraph.\n"
    )


def _versions(essays: Essays, name: str) -> dict[str, bytes]:
    folder = essays.root / "versions" / name
    return {path.name: path.read_bytes() for path in folder.glob("*.md")}


def test_an_essay_is_kept_as_it_stood_when_a_new_one_replaces_it_also_twice_in_one_second(essays):
    for text in ("First.", "Second.", "Third."):
        essays.draft("lamp-flicker").save("Title", "Summary.", True, text)

    versions = _versions(essays, "lamp-flicker")
    assert sorted(versions) == ["2026-12-29-221500-2.md", "2026-12-29-221500.md"]
    assert b"First." in versions["2026-12-29-221500.md"]
    assert b"Second." in versions["2026-12-29-221500-2.md"]


def test_a_draft_keeps_no_copy_of_its_own_text_and_one_of_what_he_wrote_in_between(essays):
    draft = essays.draft("lamp-flicker")
    draft.save("Title", "Summary.", True, "The lamp is dim.")
    draft.edit("dim", "flickering")
    assert _versions(essays, "lamp-flicker") == {}

    path = essays.find("lamp-flicker").path
    path.write_text(path.read_text() + "I changed the bulb.\n")
    draft.save("Title", "Summary.", True, "The lamp is new.")

    [kept] = _versions(essays, "lamp-flicker").values()
    assert b"I changed the bulb." in kept


def test_an_edit_before_any_save_is_refused_with_a_sentence_and_changes_nothing(essays):
    with pytest.raises(ValueError, match="save it before you edit it"):
        essays.draft("lamp-flicker").edit("paragraph", "passage")
    assert not essays.root.exists()


def test_an_edit_changes_the_essay(essays):
    draft = essays.draft("lamp-flicker")
    draft.save("Title", "Summary.", True, "The lamp is dim.")
    draft.edit("dim", "flickering")
    assert "The lamp is flickering." in essays.find("lamp-flicker").text


def test_an_edit_matching_no_text_or_several_places_is_refused_and_changes_nothing(essays):
    draft = essays.draft("lamp-flicker")
    draft.save("Title", "Summary.", True, "The bulb, the bulb.")
    before = essays.find("lamp-flicker").text
    with pytest.raises(ValueError, match="does not occur"):
        draft.edit("socket", "plug")
    with pytest.raises(ValueError, match="occurs 2 times"):
        draft.edit("bulb", "lamp")
    assert essays.find("lamp-flicker").text == before


def test_the_written_time_is_read_from_its_line_whenever_the_file_was_touched(essays):
    _save(essays, "mail")
    path = essays.root / "open" / "mail.md"
    path.write_text(path.read_text(encoding="utf-8") + "Added by hand.\n", encoding="utf-8")
    os.utime(path, (0, 0))

    assert essays.find("mail").written == MOMENT


@pytest.mark.parametrize("line", ["", "Written 2026-13-45 99:99\n"])
def test_an_essay_without_a_readable_written_line_takes_the_time_of_its_file(essays, line):
    _write(essays, "open", "mail", f"Title\n{line}")
    os.utime(essays.root / "open" / "mail.md", (0, 0))

    assert essays.find("mail").written == datetime.datetime.fromtimestamp(0)


def test_close_keeps_the_file_with_its_date_and_reason_and_a_save_opens_it_again(essays, clock):
    _save(essays, "lamp-flicker")
    clock.moment = datetime.datetime(2026, 12, 30, 9, 0)
    essays.close("lamp-flicker", "  The owner fixed the wire.  ")
    closed = essays.find("lamp-flicker")
    assert closed.folder == "closed"
    assert closed.text.rstrip().endswith("Closed 2026-12-30: The owner fixed the wire.")
    with pytest.raises(ValueError, match="already closed"):
        essays.close("lamp-flicker", "again")
    _save(essays, "lamp-flicker", waits=False)
    reopened = essays.find("lamp-flicker")
    assert reopened.folder == "ready"
    assert not (essays.root / "closed" / "lamp-flicker.md").exists()


def test_the_index_lists_open_essays_with_title_summary_and_time_and_closed_ones_in_one_line(
    essays,
):
    _save(essays, "lamp-flicker")
    _save(essays, "desk-noise", waits=False)
    essays.close("desk-noise", "Settled by the owner.")
    index = essays.index()
    assert index == (
        "## Essays: 1\n### lamp-flicker (written 2026-12-29 22:15)\n"
        "Why the lamp flickers\n\nThe lamp is on a loose wire.\n\n"
        "## Closed essays\n- desk-noise: Why the lamp flickers "
        "(Closed 2026-12-29: Settled by the owner.)"
    )


def test_an_essay_the_owner_wrote_without_a_summary_is_listed_by_its_title(essays):
    folder = essays.root / "open"
    folder.mkdir(parents=True)
    (folder / "lamp-flicker.md").write_text("Just a title I typed\n", encoding="utf-8")
    assert essays.find("lamp-flicker").title == "Just a title I typed"
    assert essays.index().startswith("## Essays: 1\n### lamp-flicker (written ")
    assert essays.index().endswith("\nJust a title I typed")


def test_an_invalid_name_is_refused_and_an_absent_essay_is_none(essays):
    with pytest.raises(ValueError):
        essays.draft("Lamp Flicker")
    assert essays.find("../lamp") is None
    assert essays.find("absent-essay") is None
    assert essays.index() == ""


def test_notes_exposes_the_essays_on_the_clock_it_was_given(tmp_path, clock):
    notes = Notes(tmp_path / "memory", tmp_path / "skills", 1000, now=clock)
    notes.essays.draft("lamp-flicker").save("Title", "Summary.", True, "Text.")
    assert notes.essays.find("lamp-flicker").written == MOMENT
    assert (tmp_path / "memory" / "interpretations" / "open" / "lamp-flicker.md").is_file()


def _write(essays: Essays, folder: str, name: str, text: str):
    """Writes a file of essay `name` as the owner's editor does."""
    path = essays.root / folder / f"{name}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _two_copies(essays: Essays) -> bytes:
    """Saves to `open/`, then writes an older copy with a line of the owner's back into `ready/`."""
    _save(essays, "mail", essay="The thought.")
    os.utime(essays.root / "open" / "mail.md", (0, 0))
    _write(essays, "ready", "mail", "Your mail\n\nOnly people.\n")
    return (essays.root / "ready" / "mail.md").read_bytes()


def _every_file(essays: Essays) -> str:
    return "".join(path.read_text(encoding="utf-8") for path in essays.root.rglob("*.md"))


def test_a_copy_written_back_is_listed_once_and_the_one_written_last_is_the_essay(essays):
    _two_copies(essays)

    assert essays.index().count("### mail (") == 1
    assert essays.find("mail").folder == "ready"
    assert "Only people." in essays.find("mail").text


@pytest.mark.parametrize("action", ["save", "close"])
def test_a_save_and_a_close_keep_every_copy_byte_for_byte_and_leave_one_file(essays, action):
    written_back = _two_copies(essays)
    first = (essays.root / "open" / "mail.md").read_bytes()

    if action == "save":
        _save(essays, "mail", essay="A new thought.")
    else:
        essays.close("mail", "Settled.")

    assert sorted(_versions(essays, "mail").values()) == sorted([first, written_back])
    assert len(list(essays.root.glob("[orc]*/mail.md"))) == 1


def test_a_copy_written_back_after_closing_leaves_the_essay_closed(essays):
    _save(essays, "mail")
    old = essays.find("mail").text
    essays.close("mail", "Settled.")
    _write(essays, "open", "mail", old + "Only people.\n")

    assert essays.find("mail").folder == "closed"
    assert "## Essays" not in essays.index()


def test_an_essay_closed_while_a_draft_is_open_stays_closed(essays):
    _save(essays, "mail")
    draft = essays.draft("mail")
    essays.close("mail", "Not wanted.")

    for _ in range(2):
        with pytest.raises(ValueError, match="Not wanted.*End here"):
            draft.save("Title", "Summary.", True, "A new text.")

    assert draft.closed_meanwhile
    assert essays.find("mail").folder == "closed"
    assert "A new text." not in _every_file(essays)


def test_an_essay_closed_after_a_save_takes_no_further_write_of_that_draft(essays):
    draft = essays.draft("mail")
    draft.save("Title", "Summary.", True, "The lamp is dim.")
    essays.close("mail", "Not wanted.")

    with pytest.raises(ValueError):
        draft.edit("dim", "dark")
    with pytest.raises(ValueError):
        draft.save("Title", "Summary.", True, "A new text.")
    assert essays.find("mail").folder == "closed"


def test_an_essay_in_another_encoding_is_read_and_its_bytes_are_kept(essays):
    _save(essays, "mail")
    path = essays.root / "open" / "mail.md"
    written = path.read_bytes() + "Caf\u00e9 only.\n".encode("latin-1")
    path.write_bytes(written)

    assert "### mail (written" in essays.index()
    assert "only." in essays.find("mail").text
    _save(essays, "mail", essay="A new text.")

    assert list(_versions(essays, "mail").values()) == [written]
