from jarvis.sdk.rolling_handover import RollingHandover


async def unused(*args):
    raise AssertionError("no session opens")


def handover() -> RollingHandover[str, None]:
    return RollingHandover[str, None](
        handover_at=10,
        force_at=20,
        carry_verbatim=100,
        summarise=unused,
        open_session=unused,
        close=unused,
    )


def test_restore_sets_the_summary_and_lines_that_carry_into_the_next_session():
    restored = handover()
    restored.restore("earlier talk", ["[Person] hi", "[Said aloud] hello"])
    assert restored.summary == "earlier talk"
    assert restored.carried() == ["[Person] hi", "[Said aloud] hello"]
