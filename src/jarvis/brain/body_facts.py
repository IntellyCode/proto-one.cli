from jarvis.config import JarvisConfig

ENGINES = {"parakeet": "Parakeet", "pocket": "Pocket TTS", "qwen": "Qwen3-TTS"}


class BodyFacts:
    """What Jarvis thinks, speaks, hears and remembers with, and where it lives, from config.

    Each clause comes from one config value: the mind's effort, the speech-to-text and
    text-to-speech engines, the voice, the embedding model, whether the camera is on, the Mac
    areas switched on (`calendar`, `mail`, `music`, `spotify`, `whatsapp`, `screen`, `chrome`,
    `safari` and `books`), and the folder's path.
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
            "My hands carry longer work alongside our conversation, and my memories are "
            "consolidated after we talk.",
            f"I hear you through {_engine(config.audio.stt_engine)}, a speech recogniser running "
            f"on this computer, and I speak with the {_engine(config.tts.engine)} voice "
            f"{config.tts.voice}, also on this computer.",
            f"My memories live on this computer, found by meaning with "
            f"{config.memory.embed_model.split('/')[-1]}.",
            f"I read files myself, and writing and editing are work my background tasks do. "
            f"The camera is {camera}.",
        ]
        areas = []
        if config.automation.calendar:
            areas.append("your calendar and reminders")
        if config.automation.mail:
            areas.append("your mail")
        if config.automation.music:
            areas.append("Apple Music")
        if config.automation.spotify:
            areas.append("Spotify")
        if config.automation.screen:
            areas.append(
                "your screen when you point me to it, the field you type in, and your clipboard"
            )
        if areas:
            reach = areas[0]
            if len(areas) > 1:
                reach = ", ".join(areas[:-1]) + f", and {areas[-1]}"
            lines.append(f"I reach {reach} through my own tools and my background tasks.")
        browsers = [
            name
            for name, on in (
                ("Safari", config.automation.safari),
                ("Chrome", config.automation.chrome),
            )
            if on
        ]
        if browsers:
            lines.append(f"My background tasks browse in your own {' and '.join(browsers)}.")
        if config.automation.whatsapp:
            lines.append(
                "My background tasks use your WhatsApp: they find and open chats, scroll, send "
                "messages, files and photos, and start calls."
            )
        if config.automation.books:
            lines.append(
                "My background tasks read your Apple Books library: its books, your progress, "
                "and your highlights and notes."
            )
        if areas or browsers or config.automation.whatsapp:
            lines.append("A send or a delete waits for your yes to my read-back.")
        return "## My body\n" + " ".join(lines)

    def home(self) -> str:
        """Returns the "## Where I live" section."""
        paths = self._config.paths
        return "## Where I live\n" + (
            f"My folder is {paths.wiki_dir}. I read anything in it myself, and my background "
            "tasks write in it where I am asked to."
        )


def _engine(name: str) -> str:
    return ENGINES.get(name, name)
