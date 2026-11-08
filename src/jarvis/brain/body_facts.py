from jarvis.config import JarvisConfig

ENGINES = {"parakeet": "Parakeet", "pocket": "Pocket TTS"}


class BodyFacts:
    """What Jarvis thinks, speaks, hears and remembers with, and where it lives, from config.

    Each clause comes from one config value: the mind's effort, the speech-to-text and
    text-to-speech engines, the voice, the embedding model, whether the camera is on, and the
    folder's description and sections.
    """

    def __init__(self, config: JarvisConfig):
        self._config = config

    def body(self) -> str:
        """Returns the "## My body" section."""
        config = self._config
        camera = "on" if config.vision.enabled else "off"
        lines = [
            f"I think here, on this computer, at {config.responder.effort} effort.",
            "A quicker, lighter part of me words everything I speak: my quick replies, the words "
            "I say while I think, and my answers.",
            "My background research runs as separate work, and my memories are consolidated "
            "after we talk.",
            f"I hear you through {_engine(config.audio.stt_engine)}, a speech recogniser running "
            f"on this computer, and I speak with the {_engine(config.tts.engine)} voice "
            f"{config.tts.voice}, also on this computer.",
            f"My memories live on this computer, found by meaning with "
            f"{config.memory.embed_model.split('/')[-1]}.",
            f"I read my sources and never change them. The camera is {camera}.",
        ]
        return "## My body\n" + " ".join(lines)

    def home(self) -> str:
        """Returns the "## Where I live" section."""
        paths = self._config.paths
        return (
            "## Where I live\n"
            f"The folder I was given holds {paths.folder_description}: "
            f"{', '.join(paths.wiki_sections)}. I read it, and I never change it."
        )


def _engine(name: str) -> str:
    return ENGINES.get(name, name)
