from pydantic import BaseModel, PositiveFloat


class SpeechConfig(BaseModel):
    """Speech rhythm settings of the spoken reply.

    `paragraph_pause_s` is the mean silence, in seconds, played between two paragraphs of one
    reply. `speak_queue_s` is the most unplayed audio, in seconds estimated from characters, that
    queued `speak` lines hold; the call that would exceed it returns once the queue has room.
    """

    paragraph_pause_s: PositiveFloat
    speak_queue_s: PositiveFloat
