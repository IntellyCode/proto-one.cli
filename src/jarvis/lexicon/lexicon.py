from collections.abc import Iterable
from pathlib import Path

from loguru import logger

from jarvis.atomic_write import atomic_write
from jarvis.config.lexicon_config import LexiconConfig
from jarvis.lexicon.lexicon_file import LexiconEntry, LexiconFile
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
    (`config.seed`) reads first, then his. Entries of one term add up, and of two entries that
    disagree about a spelling the later one wins; within one entry `blocked` wins.

    `matcher` corrects every transcript, and the name search reads it before a turn exists.
    `start` loads it, and each change adds to the owner's files and loads it again. `faults`
    holds what `start` could not read of his file.
    """

    def __init__(self, folder: Path, config: LexiconConfig, ordinary: OrdinaryWords) -> None:
        self._own = LexiconFile(folder / OWN_FILE)
        self._known = folder / KNOWN_FILE
        self._shipped = LexiconFile(config.seed)
        self._ordinary = ordinary
        self.matcher = LexiconMatcher(config, ordinary)
        self.faults: list[str] = []

    async def start(self) -> None:
        """Loads the matcher from the files and logs each fault of the owner's file."""
        own = self._own.read()
        self.faults = [own.broken] if own.broken else own.faults
        for fault in self.faults:
            logger.warning("{}", fault)
        self._load()

    async def add_name(self, name: str) -> None:
        """Holds `name`, and each of its words, as terms the matcher corrects towards."""
        parts = name.split()
        words = [name, *parts] if len(parts) > 1 else [name]
        own = self._own.read().entries
        have = {_key(e.term) for e in [*self._shipped.read().entries, *own]}
        have -= {_key(k) for k in self._read_known()}
        missing = [word for word in words if _key(word) not in have]
        for word in missing:
            if _key(word) in {_key(e.term) for e in own}:
                continue
            if refusal := self._own.append(LexiconEntry(term=word, kind="name")):
                logger.warning("The name is not added: {}", refusal)
                return
        if missing:
            self._unprotect(missing)
            self._load()

    async def correct_now(self, heard: str, meant: str) -> str:
        """Teaches the lexicon that `heard` stands for `meant` and reloads the matcher.

        `meant` becomes a term of the owner's file, and `heard` its alias, taken from any other
        term. A `heard` that is a single ordinary word or spells a term stays as heard.

        Returns:
            A short line for the responder.
        """
        own = self._own.read()
        if own.broken:
            return f"Not saved: {own.broken}"
        entries = [*self._shipped.read().entries, *own.entries]
        terms, aliases = _merge(entries)[:2]
        terms |= {_key(k): k for k in self._read_known()}
        if _key(heard) in terms:
            return f"{heard} is a stored term; it stays as heard. {ALREADY_SAID}"
        if len(heard.split()) == 1 and self._ordinary.contains(heard):
            return f"{heard} is an ordinary word; it stays as heard. {ALREADY_SAID}"
        key = _key(meant)
        term = terms.get(key, meant)
        if aliases.get(_key(heard), ("", ""))[1] != key:
            kind = "phrase" if " " in term else "term"
            if refusal := self._own.append(LexiconEntry(term=term, kind=kind, aliases=[heard])):
                return f"Not saved: {refusal}"
        self._unprotect([meant])
        self._load()
        return f"Saved: {heard} now reads as {term}. {ALREADY_SAID}"

    def _unprotect(self, words: list[str]) -> None:
        """Drops the lines of `lexicon_known.txt` that spell one of `words`."""
        if not self._known.is_file():
            return
        keys = {_key(word) for word in words}
        lines = self._known.read_text(encoding="utf-8").splitlines(keepends=True)
        kept = [line for line in lines if _key(line) not in keys]
        if kept != lines:
            atomic_write(self._known, "".join(kept))

    def _read_known(self) -> list[str]:
        if not self._known.is_file():
            return []
        text = self._known.read_text(encoding="utf-8", errors="replace")
        return [line.strip() for line in text.splitlines() if line.strip()]

    def _load(self) -> None:
        shipped, own = self._shipped.read().entries, self._own.read().entries
        known = self._read_known()
        terms, aliases, blocked = _merge([*shipped, *own])
        protected = {_key(k) for k in known} - {_key(entry.term) for entry in shipped}
        self.matcher.load(
            [term for key, term in terms.items() if key not in protected],
            known,
            [(heard, terms[key]) for heard, key in aliases.values()],
            list(blocked.values()),
        )


def _merge(
    entries: Iterable[LexiconEntry],
) -> tuple[dict[str, str], dict[str, tuple[str, str]], dict[str, str]]:
    """Returns the entries as one, each map keyed by spelling key, later entries winning.

    Returns:
        The term of each term key; `(heard, term key)` of each alias; each blocked form.
    """
    terms: dict[str, str] = {}
    aliases: dict[str, tuple[str, str]] = {}
    blocked: dict[str, str] = {}
    for entry in entries:
        key = _key(entry.term)
        terms[key] = entry.term
        for heard in entry.aliases:
            aliases[_key(heard)] = (heard, key)
            blocked.pop(_key(heard), None)
        for heard in entry.blocked:
            blocked[_key(heard)] = heard
            aliases.pop(_key(heard), None)
    return terms, aliases, blocked


def _key(text: str) -> str:
    return PhoneticKey.spelling(text)
