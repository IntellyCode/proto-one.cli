import os
from pathlib import Path


def atomic_write(path: Path, text: str):
    """Replaces the file at `path` with `text` in one step, creating its folder."""
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(f".{path.name}.partial")
    partial.write_text(text, encoding="utf-8")
    os.replace(partial, path)
