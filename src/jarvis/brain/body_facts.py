from jarvis.config import JarvisConfig

ENGINES = {"parakeet": "Parakeet", "pocket": "Pocket TTS", "qwen": "Qwen3-TTS"}


class BodyFacts:
    """What Jarvis thinks, speaks, hears and remembers with, and where it lives, from config.

    Each clause comes from one config value: the mind's effort, the speech-to-text and
    text-to-speech engines, the voice, the Mac areas switched on (`calendar`, `mail`, `music`,
    `spotify`, `whatsapp`, `screen`, `chrome`, `safari` and `books`), the folder's path and the
    write folders, which System 1 writes in under `claude.permissions: auto`.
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
            lines.append(f"I reach {reach} through my own tools.")
        browsers = [
            name
            for name, on in (
                ("Safari", config.automation.safari),
                ("Chrome", config.automation.chrome),
            )
            if on
        ]
        if browsers:
            lines.append(f"I browse in your own {' and '.join(browsers)}.")
        if config.automation.whatsapp:
            lines.append(
                "I use your WhatsApp: I find and open chats, scroll, send messages, files and "
                "photos, and start calls."
            )
        if config.automation.books:
            lines.append(
                "I read your Apple Books library: its books, your progress, and your highlights "
                "and notes."
            )
        if config.automation.mail or config.automation.whatsapp or config.automation.safari:
            lines.append("A send waits for your yes to my read-back.")
        return "## My body\n" + " ".join(lines)

    def home(self) -> str:
        """Returns the "## Where I live" section."""
        paths = self._config.paths
        return "## Where I live\n" + (
            f"My folder is {paths.wiki_dir}. I read anything in it myself.{self._writes()}"
        )

    def _writes(self) -> str:
        """Returns the clause naming the write folders, empty while System 1 reads only."""
        config = self._config
        folders = config.responder.write_folders
        if config.claude.permissions != "auto" or not folders:
            return ""
        return f" I write in {', '.join(str(folder) for folder in folders)}."


def _engine(name: str) -> str:
    return ENGINES.get(name, name)
