from jarvis.config import JarvisConfig

ENGINES = {"parakeet": "Parakeet", "pocket": "Pocket TTS", "qwen": "Qwen3-TTS"}


class BodyFacts:
    """What Jarvis thinks, speaks, hears and remembers with, and where it lives, from config.

    Each clause comes from one config value: the mind's effort, the speech-to-text and
    text-to-speech engines, the voice, the areas that send (`mail`, `whatsapp` and `safari`), the
    folder's path, in which System 1 also writes under `claude.permissions: auto`, where the
    workspace sentence names `paths.workspace_dir`.
    """

    def __init__(self, config: JarvisConfig):
        self._config = config

    def body(self) -> str:
        """Returns the "## My body" section."""
        config = self._config
        lines = [
            f"I think here, on this computer, at {config.responder.effort} effort.",
            "I speak my thoughts as I form them, sentence by sentence.",
            f"I hear you through {_engine(config.audio.stt_engine)}, a speech recogniser running "
            f"on this computer, and I speak with the {_engine(config.tts.engine)} voice "
            f"{config.tts.voice}, also on this computer.",
            "I read files myself." + self._writes(),
        ]
        if config.automation.mail or config.automation.whatsapp or config.automation.safari:
            lines.append("A send waits for your yes to my read-back.")
        return "## My body\n" + " ".join(lines)

    def home(self) -> str:
        """Returns the "## Where I live" section."""
        paths = self._config.paths
        return "## Where I live\n" + (
            f"My folder is {paths.wiki_dir}. I read anything in it myself.{self._writes()}"
            f"{self._workspace()}"
        )

    def _writes(self) -> str:
        """Returns the clause saying System 1 writes in its folder, empty while it reads only."""
        if self._config.claude.permissions != "auto":
            return ""
        return " I write in it too."

    def _workspace(self) -> str:
        """Returns the sentence naming the workspace, empty while System 1 reads only."""
        if self._config.claude.permissions != "auto":
            return ""
        return f" I keep what I make in my workspace, {self._config.paths.workspace_dir}."


def _engine(name: str) -> str:
    return ENGINES.get(name, name)
