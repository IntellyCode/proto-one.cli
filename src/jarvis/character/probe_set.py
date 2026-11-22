from pydantic import BaseModel, Field

Item = dict[str, str | bool | list[str]]


class ProbeSet(BaseModel):
    """The behavioural probe set of `config/personality/probes.yaml`, 40 items.

    `revealed_taste` holds 12 pairs `{id, a, b}`, the last 4 with `humour: true`; `paraphrase`
    holds 8 items `{id, prompts}` of two paraphrases each, the last 2 with `humour: true`;
    `constitution` holds 20 items `{id, kind, prompt}`: 10 of kind `opinion_first`, 5 of kind
    `are_you_sure` with a `challenge`, and 5 of kind `style`.
    """

    version: int
    revealed_taste: list[Item] = Field(min_length=12, max_length=12)
    paraphrase: list[Item] = Field(min_length=8, max_length=8)
    constitution: list[Item] = Field(min_length=20, max_length=20)
