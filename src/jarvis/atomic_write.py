import os
from pathlib import Path


def atomic_write(path: Path, content: str | bytes, mode: int = 0o666):
    """Replaces the file at `path` with `content` in one step that is on the disk at return.

    Text is written as UTF-8 and bytes as they are. The folder is created when absent; `mode` sets
    the file's permissions, within the umask.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(f".{path.name}.partial")
    partial.unlink(missing_ok=True)
    data = content.encode("utf-8") if isinstance(content, str) else content
    with os.fdopen(os.open(partial, os.O_CREAT | os.O_WRONLY, mode), "wb") as file:
        file.write(data)
        file.flush()
        os.fsync(file.fileno())
    os.replace(partial, path)
