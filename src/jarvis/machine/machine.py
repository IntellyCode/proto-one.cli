from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from jarvis.audio.badge import Badge
from jarvis.audio.recognizer import Recognizer
from jarvis.audio.typer import Typer
from jarvis.bus import EventBus
from jarvis.contracts.ports.clipboard_port import ClipboardPort
from jarvis.contracts.ports.permissions_port import PermissionsPort
from jarvis.memory.text_embedder import TextEmbedder
from jarvis.ui.keys import Keys

KeysFactory = Callable[[EventBus, dict[str, str], Callable[[str], None]], Keys]
"""Takes the bus, each key's combination by name and `on_failed(text)`."""

BadgeFactory = Callable[[Path], Badge]
"""Takes the file the badge remembers its place in."""


@dataclass(frozen=True)
class Machine:
    """What this computer offers Jarvis; an empty field is a feature it runs without.

    Attributes:
        recognizer: Speech to text; voice mode needs it.
        embedder: Text embeddings; without it a name counts as addressed and the reflex is off.
        clipboard: Takes the text of the owner's selections and of WhatsApp messages.
        typer: Pastes a transcription; on a Mac also the typer of the Mail and screen tools.
        keys: Global keys.
        badge: The sign that a transcription records.
        permissions: The system permissions `jarvis init` reports.
    """

    recognizer: Recognizer | None = None
    embedder: TextEmbedder | None = None
    clipboard: ClipboardPort | None = None
    typer: Typer | None = None
    keys: KeysFactory | None = None
    badge: BadgeFactory | None = None
    permissions: PermissionsPort | None = None
