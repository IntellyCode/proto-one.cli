from jarvis.config import JarvisConfig

ENGINES = {"parakeet": "Parakeet", "pocket": "Pocket TTS"}


class BodyFacts:
    """What Jarvis thinks, speaks, hears and remembers with, and where it lives, from config.

    Each clause comes from one config value: the mind's effort, the speech-to-text and
    text-to-speech engines, the voice, the embedding model, whether the camera is on, and the
    folder's path, description and sections.
    """

    def __init__(self, config: JarvisConfig):
        self._config = config

    def body(self) -> str:
        """Returns the "## My body" section."""
        config = self._config
        camera = "on" if config.vision.enabled else "off"
        lines = [
            f"I think here, on this computer, at {config.responder.effort} effort.",
            "I speak my thoughts as I form them, sentence by sentence.",
            "My background research runs as separate work, and my memories are consolidated "
            "after we talk.",
            f"I hear you through {_engine(config.audio.stt_engine)}, a speech recogniser running "
            f"on this computer, and I speak with the {_engine(config.tts.engine)} voice "
            f"{config.tts.voice}, also on this computer.",
            f"My memories live on this computer, found by meaning with "
            f"{config.memory.embed_model.split('/')[-1]}.",
            f"I read files myself, and writing and editing are work my background tasks do. "
            f"The camera is {camera}.",
        ]
        return "## My body\n" + " ".join(lines)

    def home(self) -> str:
        """Returns the "## Where I live" section."""
        paths = self._config.paths
        lines = [
            f"My folder is {paths.wiki_dir}. I read anything in it myself, and my background "
            "tasks write in it where I am asked to."
        ]
        if paths.folder_description:
            lines.append(f"It holds {paths.folder_description}.")
        if paths.wiki_sections:
            lines.append(f"The parts I read on my own are {', '.join(paths.wiki_sections)}.")
        return "## Where I live\n" + " ".join(lines)


def _engine(name: str) -> str:
    return ENGINES.get(name, name)
