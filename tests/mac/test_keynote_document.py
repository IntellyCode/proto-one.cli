import json

from jarvis.mac.keynote_document import EDIT, READ, KeynoteDocument
from tests.mac.iwork_fakes import FakeApp


def slide(n: int, title: str, notes: str = "", transition: str = "") -> dict:
    """Returns a slide as the read script describes it."""
    return {
        "n": n,
        "layout": "Title & Bullets",
        "title": title,
        "body": "",
        "notes": notes,
        "skipped": False,
        "transition": transition,
    }


async def test_read_returns_the_chosen_slides_with_notes_and_transitions():
    reply = json.dumps(
        {
            "layouts": ["Title", "Title, Bullets & Photo"],
            "slides": [
                slide(1, "Intro", transition="no transition effect"),
                slide(2, "Plan", "Say it slowly", "dissolve"),
            ],
        }
    )
    keynote = KeynoteDocument(FakeApp("Keynote", replies={READ: reply}))
    assert await keynote.read("/w/d.key", 0, 0) == (
        "2 slides. Layouts: Title; Title, Bullets & Photo.\n"
        "[Slide 1] Title & Bullets\nTitle: Intro\n"
        "[Slide 2] Title & Bullets, transition dissolve\nTitle: Plan\nNotes: Say it slowly"
    )


async def test_edit_reports_the_slide_and_the_deck_size():
    app = FakeApp("Keynote", replies={EDIT: "3\t3"})
    line = await KeynoteDocument(app).edit("/w/d.key", "add_slide", {"title": "End"})
    assert app.calls == [(EDIT, ("/w/d.key", "add_slide", '{"title": "End"}'))]
    assert line == "Keynote add_slide done on slide 3; the deck holds 3 slides."
