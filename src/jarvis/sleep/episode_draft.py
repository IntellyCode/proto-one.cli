from jarvis.sdk.reply_model import ReplyModel


class EpisodeDraft(ReplyModel):
    """The summary of a conversation proposed by the ingest query.

    `importance` is on a 1 to 10 scale, 5 when the reply leaves it empty.
    """

    text: str
    topics: list[str]
    importance: int = 5
