from jarvis.contracts import Notice, SignalLine
from jarvis.signals.signal_renderer import SignalRenderer

EXPIRY_S = 86_400.0


def agent_notice(name: str, key: str, news: str, ts: float) -> Notice:
    """Returns the notice `[Agent <name>] <news>`, which lapses a day after `ts`."""
    line = SignalRenderer().render([SignalLine(tag="Agent", label=name, text=news)])
    return Notice(ts=ts, key=key, kind="agent", text=line, expires_ts=ts + EXPIRY_S)
