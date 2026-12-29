import datetime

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
    assert _save(essays, "lamp-flicker", waits=True).done
    assert _save(essays, "desk-noise", waits=False).done
    assert essays.find("lamp-flicker").folder == "open"
    assert essays.find("desk-noise").folder == "ready"
    text = essays.find("lamp-flicker").text
    assert text == (
        "Why the lamp flickers\n\n## Summary\nThe lamp is on a loose wire.\n\n"
        "## Essay\nThe first paragraph.\n"
    )


def test_two_saves_in_one_second_keep_two_versions(essays):
    draft = essays.draft("lamp-flicker")
    draft.save("Title", "Summary.", True, "First.")
    draft.save("Title", "Summary.", True, "Second.")
    folder = essays.root / "versions" / "lamp-flicker"
    texts = {path.name: path.read_text(encoding="utf-8") for path in folder.glob("*.md")}
    assert sorted(texts) == ["2026-12-29-221500-2.md", "2026-12-29-221500.md"]
    assert "First." in texts["2026-12-29-221500.md"]
    assert "Second." in texts["2026-12-29-221500-2.md"]


def test_an_edit_before_any_save_is_refused_with_a_sentence_and_changes_nothing(essays):
    outcome = essays.draft("lamp-flicker").edit("paragraph", "passage")
    assert outcome.done is False
    assert "save it before you edit it" in outcome.sentence
    assert not essays.root.exists()


def test_an_edit_changes_the_live_essay_and_the_run_version_together(essays):
    draft = essays.draft("lamp-flicker")
    draft.save("Title", "Summary.", True, "The lamp is dim.")
    assert draft.edit("dim", "flickering").done
    assert "The lamp is flickering." in essays.find("lamp-flicker").text
    version = next((essays.root / "versions" / "lamp-flicker").glob("*.md"))
    assert "The lamp is flickering." in version.read_text(encoding="utf-8")
    assert essays.find("lamp-flicker").his_changes == ""


def test_an_edit_matching_no_text_or_several_places_is_refused_and_changes_nothing(essays):
    draft = essays.draft("lamp-flicker")
    draft.save("Title", "Summary.", True, "The bulb, the bulb.")
    before = essays.find("lamp-flicker").text
    missing = draft.edit("socket", "plug")
    several = draft.edit("bulb", "lamp")
    assert missing.done is False and "does not occur" in missing.sentence
    assert several.done is False and "occurs 2 times" in several.sentence
    assert essays.find("lamp-flicker").text == before


def test_a_save_after_the_owner_changed_the_file_is_refused_once_and_names_his_changes(essays):
    draft = essays.draft("lamp-flicker")
    draft.save("Title", "Summary.", True, "The lamp is dim.")
    live = essays.root / "open" / "lamp-flicker.md"
    live.write_text(
        live.read_text(encoding="utf-8") + "I think it is the fuse.\n", encoding="utf-8"
    )
    refused = draft.save("Title", "Summary.", True, "A new text.")
    assert refused.done is False
    assert "[+ I think it is the fuse. +]" in refused.sentence
    assert "A new text." not in essays.find("lamp-flicker").text
    assert draft.save("Title", "Summary.", True, "A new text.").done
    assert "A new text." in essays.find("lamp-flicker").text


def test_find_reads_the_owners_added_line_as_a_difference_from_the_latest_version(essays):
    draft = essays.draft("lamp-flicker")
    draft.save("Title", "Summary.", True, "First line.\nSecond line.")
    live = essays.root / "open" / "lamp-flicker.md"
    live.write_text(
        live.read_text(encoding="utf-8").replace("Second", "Owner's second") + "Added by him.\n",
        encoding="utf-8",
    )
    essay = essays.find("lamp-flicker")
    assert essay.written == MOMENT
    assert "[- Second -] [+ Owner's second +]" in essay.his_changes
    assert "[+ Added by him. +]" in essay.his_changes


def test_a_save_over_the_owners_text_keeps_that_text_as_an_owner_version(essays):
    draft = essays.draft("lamp-flicker")
    draft.save("Title", "Summary.", True, "The lamp is dim.")
    live = essays.root / "open" / "lamp-flicker.md"
    live.write_text(
        live.read_text(encoding="utf-8") + "I think it is the fuse.\n", encoding="utf-8"
    )
    assert draft.save("Title", "Summary.", True, "A new text.").done is False
    assert draft.save("Title", "Summary.", True, "A new text.").done
    folder = essays.root / "versions" / "lamp-flicker"
    owner = [path for path in folder.glob("*.md") if "owner" in path.name]
    assert len(owner) == 1
    assert "I think it is the fuse." in owner[0].read_text(encoding="utf-8")


def test_a_closed_essay_shows_no_owner_change_for_its_closing_line(essays):
    _save(essays, "lamp-flicker")
    essays.close("lamp-flicker", "Settled.")
    assert essays.find("lamp-flicker").his_changes == ""


def test_a_word_the_owner_adds_is_marked_in_its_place_and_the_paragraph_is_not_repeated(essays):
    draft = essays.draft("lamp-flicker")
    draft.save("Title", "Summary.", True, "It goes on for a while and then the lamp settles.")
    live = essays.root / "open" / "lamp-flicker.md"
    live.write_text(
        live.read_text(encoding="utf-8").replace("It goes on for", "It goes on [why?] for"),
        encoding="utf-8",
    )
    changes = essays.find("lamp-flicker").his_changes
    assert "It goes on [+ [why?] +] for a while" in changes
    assert "settles" not in changes


def test_close_keeps_the_file_with_its_date_and_reason_and_a_save_opens_it_again(essays, clock):
    _save(essays, "lamp-flicker")
    clock.moment = datetime.datetime(2026, 12, 30, 9, 0)
    assert essays.close("lamp-flicker", "  The owner fixed the wire.  ").done
    closed = essays.find("lamp-flicker")
    assert closed.folder == "closed"
    assert closed.text.rstrip().endswith("Closed 2026-12-30: The owner fixed the wire.")
    assert essays.close("lamp-flicker", "again").done is False
    assert _save(essays, "lamp-flicker", waits=False).done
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
        "## Essays\n### lamp-flicker (written 2026-12-29 22:15)\n"
        "Why the lamp flickers\n\nThe lamp is on a loose wire.\n\n"
        "## Closed essays\n- desk-noise: Why the lamp flickers "
        "(Closed 2026-12-29: Settled by the owner.)"
    )


def test_an_essay_the_owner_wrote_without_a_summary_is_listed_by_its_title(essays):
    folder = essays.root / "open"
    folder.mkdir(parents=True)
    (folder / "lamp-flicker.md").write_text("Just a title I typed\n", encoding="utf-8")
    assert essays.find("lamp-flicker").title == "Just a title I typed"
    assert essays.index().startswith("## Essays\n### lamp-flicker (written ")
    assert essays.index().endswith("\nJust a title I typed")


def test_an_invalid_name_is_refused_and_an_absent_essay_is_none(essays):
    with pytest.raises(ValueError):
        essays.draft("Lamp Flicker")
    assert essays.find("../lamp") is None
    assert essays.find("absent-essay") is None
    assert essays.index() == ""


def test_notes_exposes_the_essays_on_the_clock_it_was_given(tmp_path, clock):
    notes = Notes(tmp_path / "memory", tmp_path / "skills", 1000, now=clock)
    assert notes.essays.draft("lamp-flicker").save("Title", "Summary.", True, "Text.").done
    assert notes.essays.find("lamp-flicker").written == MOMENT
    assert (tmp_path / "memory" / "interpretations" / "open" / "lamp-flicker.md").is_file()
