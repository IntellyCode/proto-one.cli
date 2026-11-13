from jarvis.workers.session_lost_error import SessionLostError


def test_the_error_names_its_session():
    error = SessionLostError("s-9")
    assert error.session_id == "s-9"
    assert str(error) == "Session s-9 failed to reopen"
