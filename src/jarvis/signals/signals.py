from jarvis.signals.reply_reader import ReplyReader
from jarvis.signals.signal_parser import SignalParser
from jarvis.signals.signal_renderer import SignalRenderer


class Signals:
    """The paradigm's line format for every prompt, context builder and model reply.

    `renderer` writes `SignalLine` records as `[tag]: text` lines, `parser` reads them back, and
    `reader` reads every voice and mind reply.
    """

    def __init__(self) -> None:
        self.renderer = SignalRenderer()
        self.parser = SignalParser()
        self.reader = ReplyReader()
