from pydantic import BaseModel


class InjectionScanConfig(BaseModel):
    """The write-time scan of memories derived from other sources.

    `untrusted_sources` names the memory sources the scan covers; a memory of any other source is
    stored as written. `patterns` maps a category, such as `instruction` or `exfiltration`, to the
    regular expressions that category matches. A match stores the memory with
    `attrs.flagged = {category, pattern}` and logs a WARNING.
    """

    enabled: bool
    untrusted_sources: list[str]
    patterns: dict[str, list[str]]
