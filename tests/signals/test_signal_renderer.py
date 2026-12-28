from jarvis.contracts import SignalLine
from jarvis.signals.signal_renderer import SignalRenderer


def test_render_writes_speech_and_signal_heads():
    lines = [
        SignalLine(tag="Person", label="Alex", text="Who wrote that paper?"),
        SignalLine(tag="Context", label=None, text="Present: Alex."),
        SignalLine(tag="Said aloud", label=None, text="Let me look."),
    ]
    assert SignalRenderer().render(lines) == (
        "[Person: Alex]: Who wrote that paper?\n"
        "[Context]: Present: Alex.\n"
        "[Said aloud]: Let me look."
    )


def test_session_and_agent_lines_render_their_names():
    lines = [
        SignalLine(tag="Session", label="s1-60", text="x"),
        SignalLine(tag="Agent", label="tea", text="y"),
    ]
    assert SignalRenderer().render(lines) == "[Session s1-60]: x\n[Agent tea]: y"
