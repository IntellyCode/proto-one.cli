from jarvis.sdk.reply_model import ReplyModel
from jarvis.sleep.episode_draft import EpisodeDraft
from jarvis.sleep.escalation_draft import EscalationDraft
from jarvis.sleep.fact_draft import FactDraft
from jarvis.sleep.marker_resolution import MarkerResolution
from jarvis.sleep.speaker_fix_draft import SpeakerFixDraft
from jarvis.sleep.stance_draft import StanceDraft


class IngestExtraction(ReplyModel):
    """The reply to the first query of a sleep pass: what one conversation adds to memory.

    Every list is empty when the reply leaves it empty.
    """

    episode: EpisodeDraft
    facts: list[FactDraft] = []
    stances: list[StanceDraft] = []
    markers: list[MarkerResolution] = []
    escalate: list[EscalationDraft] = []
    speaker_corrections: list[SpeakerFixDraft] = []
