from jarvis.sleep.gist_pages import GistPages


class Books:
    """`BookChapters` stand-in whose download times out."""

    async def page(self, path):
        """Raises the download timeout."""
        raise TimeoutError("«Book» is still downloading from iCloud")


async def test_the_digest_of_a_downloading_book_keeps_the_known_digest():
    assert await GistPages(None, Books()).digest("book:A#2", "abc") == "abc"


async def test_the_page_of_a_downloading_book_is_none():
    assert await GistPages(None, Books()).page("book:A#2") is None
