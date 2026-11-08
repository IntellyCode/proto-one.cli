import re
import unicodedata
from typing import NamedTuple

from jarvis.config.memory_config import InjectionScanConfig

MAX_SCAN_CHARS = 65_536


class ScanHit(NamedTuple):
    """The category and source expression of the first pattern a text matches."""

    category: str
    pattern: str


class InjectionScanner:
    """Scans a memory text for the injection and exfiltration patterns of the configuration.

    The scan runs on text whose source is listed in `untrusted_sources` while `enabled` is set.
    Text is normalised to NFKC and cut to `MAX_SCAN_CHARS` before the expressions run. The first
    match in configuration order is returned.
    """

    def __init__(self, config: InjectionScanConfig):
        self._enabled = config.enabled
        self._untrusted = frozenset(config.untrusted_sources)
        self._patterns = [
            (category, pattern, re.compile(pattern, re.IGNORECASE))
            for category, patterns in config.patterns.items()
            for pattern in patterns
        ]

    def scans(self, source: str) -> bool:
        """Returns whether memories of `source` pass the scan."""
        return self._enabled and source in self._untrusted

    def scan(self, text: str) -> ScanHit | None:
        """Returns the first match in `text`, or None when no pattern matches."""
        if not text:
            return None
        normalised = unicodedata.normalize("NFKC", text[:MAX_SCAN_CHARS])
        for category, pattern, compiled in self._patterns:
            if compiled.search(normalised):
                return ScanHit(category, pattern)
        return None
