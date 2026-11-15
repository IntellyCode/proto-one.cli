from jarvis.contracts import SignalLine
from jarvis.signals.signal_renderer import SignalRenderer


def test_render_writes_speech_and_signal_heads():
    lines = [
        SignalLine(tag="Person", label="Denis", text="Who wrote that paper?"),
        SignalLine(tag="Guest", label="1", text="I think it was Landau."),
        SignalLine(tag="Context", label=None, text="Present: Denis, Guest 1."),
        SignalLine(tag="Said aloud", label=None, text="Let me look."),
    ]
    assert SignalRenderer().render(lines) == (
        "[Person: Denis]: Who wrote that paper?\n"
        "[Guest 1]: I think it was Landau.\n"
        "[Context]: Present: Denis, Guest 1.\n"
        "[Said aloud]: Let me look."
    )


def test_an_approval_line_renders_its_id():
    line = SignalLine(tag="Approval", label="A-7", text="x")
    assert SignalRenderer().render([line]) == "[Approval A-7]: x"
