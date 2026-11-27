import asyncio

from jarvis.brain.piece import Piece, batch_heard
from jarvis.contracts import Heard, HeardRun


def piece(text: str, at: float) -> Piece:
    run = HeardRun(
        person_id="owner", display="Alex", band="known", text=text, start_ts=at, end_ts=at + 1
    )
    return Piece(Heard(runs=[run]), "U-1", at + 1, asyncio.get_event_loop().create_future())


async def test_a_lowercase_piece_joins_a_piece_ending_in_one_full_stop():
    batch = [piece("main branch.", 0.0), piece("and not on lean.", 2.0)]
    heard = batch_heard(batch)
    assert [run.text for run in heard.runs] == ["main branch", "and not on lean."]
    assert [run.text for run in batch[0].heard.runs] == ["main branch."]


async def test_other_pieces_stay_as_written():
    batch = [
        piece("Really?", 0.0),
        piece("and e.g.", 2.0),
        piece("then...", 4.0),
        piece("Next idea.", 6.0),
        piece("Last.", 8.0),
    ]
    heard = batch_heard(batch)
    assert [run.text for run in heard.runs] == [run.heard.runs[0].text for run in batch]
