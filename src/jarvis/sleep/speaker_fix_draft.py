from jarvis.sdk.reply_model import ReplyModel


class SpeakerFixDraft(ReplyModel):
    """A turn whose speaker a person in the conversation corrected.

    `turn_id` is the turn, `speaker` the person who spoke it as the transcript labels them or
    by the name they give, and `reason` quotes the words that make the correction.
    """

    turn_id: str
    speaker: str
    reason: str
