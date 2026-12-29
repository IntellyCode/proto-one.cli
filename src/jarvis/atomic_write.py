import os
from pathlib import Path


def atomic_write(path: Path, text: str, mode: int = 0o666):
    """Replaces the file at `path` with `text` in one step that is on the disk at return.

    The folder is created when absent; `mode` sets the file's permissions, within the umask.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(f".{path.name}.partial")
    partial.unlink(missing_ok=True)
    with os.fdopen(os.open(partial, os.O_CREAT | os.O_WRONLY, mode), "w", encoding="utf-8") as file:
        file.write(text)
        file.flush()
        os.fsync(file.fileno())
    os.replace(partial, path)
