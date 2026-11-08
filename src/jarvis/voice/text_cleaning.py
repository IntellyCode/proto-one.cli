import re
from typing import get_args

from jarvis.contracts import HumourType
from jarvis.voice.voice_session import NOTHING

HUMOUR_TAG = re.compile(r"⟨h:\s*(\w+)\s*⟩")
HUMOUR_TYPES = frozenset(get_args(HumourType))


def clean(text: str) -> tuple[str, list[HumourType]]:
    """Returns the voice's reply as spoken and the humour types its tags named.

    Humour tags and surrounding quotes leave the reply, which closes with a full stop. The reply
    `<|nothing|>` stands alone and passes as it is.
    """
    humour = [kind for kind in HUMOUR_TAG.findall(text) if kind in HUMOUR_TYPES]
    text = " ".join(HUMOUR_TAG.sub("", text).split()).strip("\"“”'")
    if text and text != NOTHING and text[-1] not in ".!?…":
        text += "."
    return text, humour
