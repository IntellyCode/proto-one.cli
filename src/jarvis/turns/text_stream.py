from collections.abc import AsyncIterator


async def once(text: str) -> AsyncIterator[str]:
    """Streams `text` as a single chunk."""
    yield text
