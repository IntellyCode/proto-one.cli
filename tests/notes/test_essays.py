import datetime
import difflib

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


def _write(essays: Essays, folder: str, name: str, text: str):
    """Writes a file of essay `name` as the owner's editor does."""
    path = essays.root / folder / f"{name}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _moved_and_written_back(essays: Essays, comment: str = "Only people.\n") -> str:
    """Saves to `ready/`, then anew to `open/`, and writes the first text back with `comment`."""
    _save(essays, "mail", essay="The first thought.", waits=False)
    old = essays.find("mail").text
    _save(essays, "mail", essay="The second thought.", waits=True)
    _write(essays, "ready", "mail", old + comment)
    return old


def _every_file(essays: Essays) -> str:
    return "".join(path.read_text(encoding="utf-8") for path in essays.root.rglob("*.md"))


def test_a_copy_written_back_is_listed_once_and_shows_his_words_as_his(essays):
    _moved_and_written_back(essays)

    index = essays.index()
    essay = essays.find("mail")

    assert index.count("### mail (") == 1 and "written into by hand since" in index
    assert essay.folder == "open" and "The second thought." in essay.text
    assert essay.his_changes.endswith("[+ Only people. +]") and "[- " not in essay.his_changes


def test_a_copy_written_back_without_new_words_is_no_change_of_his(essays):
    _moved_and_written_back(essays, comment="")

    assert essays.find("mail").his_changes == ""
    assert "by hand" not in essays.index()


@pytest.mark.parametrize("action", ["save", "close"])
def test_a_save_and_a_close_keep_the_words_of_every_copy(essays, action):
    _moved_and_written_back(essays)

    if action == "save":
        assert _save(essays, "mail", essay="The third thought.").done
    else:
        assert essays.close("mail", "Settled.").done

    assert "Only people." in _every_file(essays)
    assert len(list(essays.root.glob("[orc]*/mail.md"))) == 1


def test_a_copy_written_back_after_closing_leaves_the_essay_closed(essays):
    _save(essays, "mail")
    old = essays.find("mail").text
    essays.close("mail", "Settled.")
    _write(essays, "open", "mail", old + "Only people.\n")

    essay = essays.find("mail")

    assert essay.folder == "closed" and "[+ Only people. +]" in essay.his_changes
    assert "## Essays" not in essays.index()


def test_a_copy_written_back_during_a_draft_is_named_with_his_words_alone(essays):
    _save(essays, "mail", essay="The first thought.", waits=False)
    old = essays.find("mail").text
    draft = essays.draft("mail")
    assert draft.save("Title", "Summary.", True, "The second thought.").done
    _write(essays, "ready", "mail", old + "Only people.\n")

    refused = draft.save("Title", "Summary.", True, "The third thought.")

    assert refused.done is False and "[+ Only people. +]" in refused.sentence
    assert "[- " not in refused.sentence


def test_an_essay_closed_while_a_draft_is_open_stays_closed(essays):
    _save(essays, "mail")
    draft = essays.draft("mail")
    essays.close("mail", "Not wanted.")

    first = draft.save("Title", "Summary.", True, "A new text.")
    second = draft.save("Title", "Summary.", True, "A new text.")

    assert not first.done and not second.done and draft.closed_meanwhile
    assert "Not wanted." in first.sentence and "End here" in first.sentence
    assert essays.find("mail").folder == "closed"
    assert "A new text." not in _every_file(essays)


def test_an_essay_closed_after_a_save_takes_no_further_write_of_that_draft(essays):
    draft = essays.draft("mail")
    draft.save("Title", "Summary.", True, "The lamp is dim.")
    essays.close("mail", "Not wanted.")

    assert not draft.edit("dim", "dark").done
    assert not draft.save("Title", "Summary.", True, "A new text.").done
    assert essays.find("mail").folder == "closed"


def test_the_index_computes_no_word_differences(essays, monkeypatch):
    _moved_and_written_back(essays)

    def compare(*args, **kwargs):
        raise AssertionError("the index compared words")

    monkeypatch.setattr(difflib, "SequenceMatcher", compare)

    assert "written into by hand since" in essays.index()


def test_an_essay_in_another_encoding_is_read_and_its_bytes_are_kept(essays):
    _save(essays, "mail")
    path = essays.root / "open" / "mail.md"
    written = path.read_bytes() + "Caf\u00e9 only.\n".encode("latin-1")
    path.write_bytes(written)

    assert "written into by hand since" in essays.index()
    assert "only." in essays.find("mail").his_changes
    assert _save(essays, "mail", essay="A new text.").done

    kept = (essays.root / "versions" / "mail").glob("*-owner*.md")
    assert [version.read_bytes() for version in kept] == [written]
