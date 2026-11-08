from jarvis.voice.rolling_handover import RollingHandover


async def test_a_close_error_leaves_the_new_session_live():
    closed = []

    async def summarise(summary, lines, job_id):
        return "summary"

    async def open_session(summary, carried):
        return "new", "J-2", None

    async def close(session):
        closed.append(session)
        if session == "old":
            raise RuntimeError("close failed")

    handover = RollingHandover[str, None](
        handover_at=1,
        force_at=1,
        carry_verbatim=1,
        summarise=summarise,
        open_session=open_session,
        close=close,
    )
    handover.attach("old", "J-1")
    handover.lines.append("Denis: hello")
    assert await handover.now()
    assert (handover.session, handover.job_id) == ("new", "J-2")
    assert closed == ["old"]
