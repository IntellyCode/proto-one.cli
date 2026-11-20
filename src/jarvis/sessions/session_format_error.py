from pathlib import Path
from typing import Self

from pydantic import ValidationError


class SessionFormatError(Exception):
    """A Claude Code session file departs from the format the bridge reads.

    Attributes:
        source: The file that failed.
        reason: What differs, naming the field.
    """

    def __init__(self, source: Path, reason: str) -> None:
        super().__init__(f"{source}: {reason}")
        self.source = source
        self.reason = reason

    @classmethod
    def from_validation(cls, source: Path, exc: ValidationError, where: str = "") -> Self:
        """Builds the error from a failed schema check, naming each field that differs."""
        fields = "; ".join(
            f"field {'.'.join(str(p) for p in err['loc'])}: {err['msg']}" for err in exc.errors()
        )
        return cls(source, f"{where}, {fields}" if where else fields)
