from jarvis.audio.streaming_transcriber import PARAKEET_DIR, StreamingTranscriber
from jarvis.config import JarvisConfig
from jarvis.machine.machine import Machine
from jarvis.machine.macos.caret import caret
from jarvis.machine.macos.global_keys import GlobalKeys
from jarvis.machine.macos.permissions import MacPermissions
from jarvis.machine.macos.transcription_badge import TranscriptionBadge
from jarvis.memory.embedder import Embedder


def macos(config: JarvisConfig) -> Machine:
    """A Mac's drivers: Parakeet, EmbeddingGemma, the pasteboard, Carbon keys and the badge."""
    audio, models_dir = config.audio, config.paths.models_dir
    clipboard, typer = caret()
    return Machine(
        recognizer=StreamingTranscriber(
            models_dir / PARAKEET_DIR,
            audio.stt_chunk_s,
            audio.stt_context,
            window_s=audio.final_window_s,
            overlap_s=audio.final_overlap_s,
        ),
        embedder=Embedder(config.memory.embed_model, models_dir),
        clipboard=clipboard,
        typer=typer,
        keys=GlobalKeys,
        badge=TranscriptionBadge,
        permissions=MacPermissions(config),
    )
