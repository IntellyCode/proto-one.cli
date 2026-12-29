from pathlib import Path

from jarvis.config.lexicon_config import LexiconConfig
from jarvis.lexicon.lexicon_file import LexiconEntry, LexiconFile, replace_text
from jarvis.lexicon.lexicon_matcher import LexiconMatcher
from jarvis.lexicon.ordinary_words import OrdinaryWords
from jarvis.lexicon.phonetic_key import PhoneticKey

OWN_FILE = "lexicon.yaml"
KNOWN_FILE = "lexicon_known.txt"
ALREADY_SAID = "You already said so; the reply ends here unless more was asked."


class Lexicon:
    """The names and terms Jarvis hears, from the shipped file and the owner's two files.

    `folder` holds `lexicon.yaml`, the owner's terms with their aliases and blocked forms in the
    format of the shipped file, and `lexicon_known.txt`, one protected spelling per line: a word
    that stays as heard and is never a fuzzy target. An entry of the owner's file whose term is
    also listed there keeps its aliases without being a fuzzy target. The shipped file
    (`config.seed`) loads first, so the owner's spelling and alias win; an entry of his file takes
    the place of the shipped entry of the same spelling.

    `matcher` corrects every transcript, and the name search reads it before a turn exists.
    `start` loads it, and each change writes the owner's files and loads it again.
    """

    def __init__(self, folder: Path, config: LexiconConfig, ordinary: OrdinaryWords) -> None:
        self._own = LexiconFile(folder / OWN_FILE)
        self._known = folder / KNOWN_FILE
        self._shipped = LexiconFile(config.seed)
        self._ordinary = ordinary
        self.matcher = LexiconMatcher(config, ordinary)

    async def start(self) -> None:
        """Loads the matcher from the files."""
        self._load()

    async def add_name(self, name: str) -> None:
        """Holds `name`, and each of its words, as terms the matcher corrects towards."""
        parts = name.split()
        words = [name, *parts] if len(parts) > 1 else [name]
        entries, known = self._own.read(), self._read_known()
        have = {_key(e.term) for e in [*self._shipped.read(), *entries]}
        have -= {_key(k) for k in known}
        missing = [word for word in words if _key(word) not in have]
        if not missing:
            return
        kept = [k for k in known if _key(k) not in {_key(word) for word in missing}]
        entries += [
            LexiconEntry(term=word, kind="name")
            for word in missing
            if _key(word) not in {_key(e.term) for e in entries}
        ]
        self._save(entries, known, kept)

    async def correct_now(self, heard: str, meant: str) -> str:
        """Teaches the lexicon that `heard` stands for `meant` and reloads the matcher.

        `meant` becomes a term of the owner's file, and `heard` its alias, taken from any other
        term. A `heard` that is a single ordinary word or spells a term stays as heard.

        Returns:
            A short line for the responder.
        """
        entries, known = self._own.read(), self._read_known()
        shipped = self._shipped.read()
        terms = {_key(e.term): e.term for e in [*shipped, *entries]}
        terms |= {_key(k): k for k in known}
        if _key(heard) in terms:
            return f"{heard} is a stored term; it stays as heard. {ALREADY_SAID}"
        if len(heard.split()) == 1 and self._ordinary.contains(heard):
            return f"{heard} is an ordinary word; it stays as heard. {ALREADY_SAID}"
        key = _key(meant)
        term = terms.get(key, meant)
        for entry in entries:
            entry.aliases = [a for a in entry.aliases if _key(a) != _key(heard)]
        entry = next((e for e in entries if _key(e.term) == key), None)
        if entry is None:
            entry = LexiconEntry(term=term, kind="phrase" if " " in term else "term")
            entries.append(entry)
        entry.blocked = [b for b in entry.blocked if _key(b) != _key(heard)]
        entry.aliases.append(heard)
        self._save(entries, known, [k for k in known if _key(k) != key])
        return f"Saved: {heard} now reads as {entry.term}. {ALREADY_SAID}"

    def _save(self, entries: list[LexiconEntry], before: list[str], known: list[str]) -> None:
        self._own.write(entries)
        if known != before:
            replace_text(self._known, "".join(f"{spelling}\n" for spelling in known))
        self._load()

    def _read_known(self) -> list[str]:
        if not self._known.is_file():
            return []
        return [line.strip() for line in self._known.read_text().splitlines() if line.strip()]

    def _load(self) -> None:
        shipped, own, known = self._shipped.read(), self._own.read(), self._read_known()
        his = {_key(entry.term): entry.term for entry in own}
        shipped_keys = {_key(entry.term) for entry in shipped}
        protected = {_key(spelling) for spelling in known} - shipped_keys
        terms = [e.term for e in shipped if _key(e.term) not in his]
        terms += [e.term for e in own if _key(e.term) not in protected]
        aliases = [(a, his.get(_key(e.term), e.term)) for e in shipped for a in e.aliases]
        aliases += [(a, e.term) for e in own for a in e.aliases]
        blocked = [b for e in [*shipped, *own] for b in e.blocked]
        self.matcher.load(terms, known, aliases, blocked)


def _key(text: str) -> str:
    return PhoneticKey.spelling(text)
