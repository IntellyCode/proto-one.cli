from jarvis.contracts import SignalLine
from jarvis.signals.signals import Signals


def test_the_parser_reads_back_what_the_renderer_writes():
    signals = Signals()
    lines = [
        SignalLine(tag="Person", label="Denis", text="Who wrote that paper?"),
        SignalLine(tag="Guest", label="1", text="I think it was Landau."),
        SignalLine(tag="Memory", label=None, text="Varga likes Landau.\nHe read it twice."),
        SignalLine(tag="SecondThought", label=None, text="It is from 2019."),
    ]
    assert signals.parser.parse(signals.renderer.render(lines)) == lines
