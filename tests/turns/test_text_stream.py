from jarvis.turns.text_stream import once


async def test_streams_the_text_as_one_chunk():
    assert [chunk async for chunk in once("Right, that is a good one.")] == [
        "Right, that is a good one."
    ]
