from jarvis.contracts import Injection, SignalLine, SpeechProposal
from jarvis.ids import new_id
from jarvis.signals.signal_renderer import SignalRenderer


def status_proposal(text: str, now: float, expiry_s: float) -> SpeechProposal:
    """Returns the status proposal of `text`: one `[Context]` line System 1 hears at `now`.

    The proposal expires `expiry_s` seconds after `now`.
    """
    line = SignalRenderer().render([SignalLine(tag="Context", label=None, text=text)])
    ref = new_id("R")
    return SpeechProposal(
        proposal_id=new_id("Q"),
        source="status",
        source_ref=ref,
        priority=2,
        injection=Injection(kind="status", lines=[line], source_ref=ref),
        evidence_ids=[],
        created_ts=now,
        expires_ts=now + expiry_s,
    )
