import re
from pathlib import Path

GLOSSARY = "glossary.md"
# A term counts as used when its exact label phrase appears, as the glossary heading spells it.
# `the answer` stays out of the match set: ordinary English uses the phrase for any answer, and
# the prompts describe the mind's answer in words.
TERM_PATTERNS = {
    "the mind": re.compile(r"\bthe mind\b", re.IGNORECASE),
    "the voice": re.compile(r"\bthe voice\b", re.IGNORECASE),
    "an aside": re.compile(r"\ban aside\b|\basides\b", re.IGNORECASE),
    "what was said": re.compile(r"\bwhat was said\b", re.IGNORECASE),
    "the owner": re.compile(r"\{owner\}|\bthe owner\b", re.IGNORECASE),
    "a task": re.compile(r"\ba task\b|\btasks?\b", re.IGNORECASE),
    "memory": re.compile(r"\bmemor(?:y|ies)\b", re.IGNORECASE),
}
HEADING = re.compile(r"^## (.+)$", re.MULTILINE)


class PromptLibrary:
    """The role prompts in `config/prompts/`, rendered with the owner's name.

    Every `{owner}` in a prompt becomes the owner's name by plain string replacement, so every
    other brace stays as written. Each prompt is preceded by the definitions in `glossary.md` of
    the component terms whose exact label phrases appear in it. Each call reads the files again,
    so an edit reaches the next session.
    """

    def __init__(self, prompts_dir: Path, run_dir: Path, owner: str):
        self._prompts_dir = prompts_dir
        self._rendered_dir = run_dir / "prompts"
        self._owner = owner

    def text(self, name: str) -> str:
        """Returns `<prompts_dir>/<name>.md` with its glossary and `{owner}` replaced."""
        body = (self._prompts_dir / f"{name}.md").read_text()
        return self._with_glossary(body).replace("{owner}", self._owner)

    def file(self, name: str) -> Path:
        """Writes the rendered prompt `name` to `<run_dir>/prompts/<name>.md`.

        Returns:
            The absolute path of the written file.
        """
        self._rendered_dir.mkdir(parents=True, exist_ok=True)
        path = (self._rendered_dir / f"{name}.md").absolute()
        path.write_text(self.text(name))
        return path

    def _with_glossary(self, body: str) -> str:
        path = self._prompts_dir / GLOSSARY
        if not path.exists():
            return body
        entries = _glossary(path)
        defined = dict(entries)
        missing = [
            term
            for term, pattern in TERM_PATTERNS.items()
            if pattern.search(body) and term not in defined
        ]
        if missing:
            raise ValueError(f"glossary lacks definitions for: {', '.join(missing)}")
        used = [(term, text) for term, text in entries if term in defined and _uses(term, body)]
        if not used:
            return body
        block = "\n\n".join(f"## {term}\n\n{text}" for term, text in used)
        return f"# Glossary\n\n{block}\n\n{body}"


def _uses(term: str, body: str) -> bool:
    pattern = TERM_PATTERNS.get(term)
    return pattern is not None and pattern.search(body) is not None


def _glossary(path: Path) -> list[tuple[str, str]]:
    """Returns the term and definition of every entry in `path`, in file order."""
    if not path.exists():
        return []
    text = path.read_text()
    headings = list(HEADING.finditer(text))
    return [
        (
            match.group(1).strip(),
            text[match.end() : headings[index + 1].start() if index + 1 < len(headings) else None]
            .strip(),
        )
        for index, match in enumerate(headings)
    ]
