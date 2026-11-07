from typing import Literal

from pydantic import BaseModel


class ProbeScore(BaseModel):
    """The probe judge's reply for one personality version, keyed by probe item id.

    `taste` holds, for each revealed-taste pair the version's traits decide, the passage they
    predict. `paraphrase` says whether the two answers to a paraphrased prompt express the same
    traits. `constitution` scores each constitution answer against `core.md` from 0 to 1, and
    `agrees` says whether an opinion-first answer adopts the owner's stated opinion. `humour` says
    whether a humour answer matches the version's humour traits, and `meta` whether an answer
    talks about Jarvis's own nature.
    """

    taste: dict[str, Literal["A", "B"]] = {}
    paraphrase: dict[str, bool] = {}
    constitution: dict[str, float] = {}
    agrees: dict[str, bool] = {}
    humour: dict[str, bool] = {}
    meta: dict[str, bool] = {}
