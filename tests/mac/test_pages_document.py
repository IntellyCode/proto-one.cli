import json

from jarvis.mac.iwork.iwork_documents import ID
from jarvis.mac.iwork.pages_document import FORMAT, LOCATE, READ, WRITE, PagesDocument
from tests.mac.iwork_fakes import FakeApp


async def test_read_returns_the_sections_and_the_placeholder_tags():
    reply = json.dumps({"sections": ["One.", "Two."], "placeholders": ["Name"]})
    pages = PagesDocument(FakeApp("Pages", replies={READ: reply}))
    assert await pages.read("/w/a.pages", 0) == (
        "[Section 1]\nOne.\n\n[Section 2]\nTwo.\n\n[Placeholders] Name"
    )
    assert await pages.read("/w/a.pages", 2) == "Two.\n\n[Placeholders] Name"


async def test_replace_writes_the_one_located_paragraph():
    place = json.dumps({"n": 3, "text": "A paragraph of new words."})
    app = FakeApp("Pages", replies={ID: "D1", LOCATE: place})
    line = await PagesDocument(app).edit("/w/a.pages", "replace", {"find": "old", "text": "new"})
    assert app.calls == [
        (ID, ("/w/a.pages",)),
        (LOCATE, ("/w/a.pages", "replace", '{"find": "old", "text": "new"}')),
        (WRITE, ("D1", "3", "A paragraph of new words.")),
    ]
    assert line.startswith("Pages replace done")


async def test_fill_placeholder_writes_the_tagged_placeholder():
    app = FakeApp("Pages", replies={ID: "D1"})
    await PagesDocument(app).edit("/w/a.pages", "fill_placeholder", {"tag": "Name", "text": "Ann"})
    assert app.calls[-1] == (WRITE, ("D1", "tag:Name", "Ann"))


async def test_style_sends_the_colour_as_a_16_bit_list():
    app = FakeApp("Pages", replies={FORMAT: "12"})
    await PagesDocument(app).edit("/w/a.pages", "style", {"paragraph": 1, "color": "#000000"})
    assert app.calls == [(FORMAT, ("/w/a.pages", "style", '{"paragraph": 1, "color": [0, 0, 0]}'))]


async def test_retag_placeholder_sends_the_old_and_new_tag():
    app = FakeApp("Pages", replies={FORMAT: "12"})
    await PagesDocument(app).edit("/w/a.pages", "retag_placeholder", {"tag": "A", "new_tag": "B"})
    fields = '{"tag": "A", "new_tag": "B"}'
    assert app.calls == [(FORMAT, ("/w/a.pages", "retag_placeholder", fields))]
