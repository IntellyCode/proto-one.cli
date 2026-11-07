from pathlib import Path


class PromptLibrary:
    """The role prompts in `config/prompts/`, rendered with the owner's name.

    Every `{owner}` in a prompt becomes the owner's name by plain string replacement, so every
    other brace stays as written. Each call reads the prompt file again, so an edit reaches the
    next session.
    """

    def __init__(self, prompts_dir: Path, run_dir: Path, owner: str):
        self._prompts_dir = prompts_dir
        self._rendered_dir = run_dir / "prompts"
        self._owner = owner

    def text(self, name: str) -> str:
        """Returns the prompt `<prompts_dir>/<name>.md` with `{owner}` replaced."""
        return (self._prompts_dir / f"{name}.md").read_text().replace("{owner}", self._owner)

    def file(self, name: str) -> Path:
        """Writes the rendered prompt `name` to `<run_dir>/prompts/<name>.md`.

        Returns:
            The absolute path of the written file.
        """
        self._rendered_dir.mkdir(parents=True, exist_ok=True)
        path = (self._rendered_dir / f"{name}.md").absolute()
        path.write_text(self.text(name))
        return path
