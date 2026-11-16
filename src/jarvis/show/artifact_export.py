import asyncio
import shutil
import tempfile
from pathlib import Path

RENDER_S = 30.0


class ArtifactExport:
    """Writes a file as a new file in the owner's folder, an SVG rendered to PNG by macOS `sips`.

    The target is created exclusively, so a write into an existing file raises
    `FileExistsError` and leaves that file as it was.
    """

    async def write(self, source: Path, target: Path, png: bool):
        """Writes `source` to the new file `target`; with `png`, the PNG rendering of the SVG.

        Raises:
            FileExistsError: When `target` exists.
            RuntimeError: When `sips` reports a failure or runs past `RENDER_S`.
        """
        if not png:
            await asyncio.to_thread(_copy_new, source, target)
            return
        with tempfile.TemporaryDirectory() as scratch:
            rendered = Path(scratch) / target.name
            await _render(source, rendered)
            await asyncio.to_thread(_copy_new, rendered, target)


async def _render(source: Path, rendered: Path):
    process = await asyncio.create_subprocess_exec(
        "sips",
        "-s",
        "format",
        "png",
        str(source),
        "--out",
        str(rendered),
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        async with asyncio.timeout(RENDER_S):
            _, err = await process.communicate()
    except TimeoutError:
        process.kill()
        await process.wait()
        raise RuntimeError(f"sips ran past {RENDER_S:.0f} s") from None
    if process.returncode != 0 or not rendered.is_file():
        lines = err.decode(errors="replace").strip().splitlines()
        raise RuntimeError(lines[-1] if lines else f"sips exited with {process.returncode}")


def _copy_new(source: Path, target: Path):
    with source.open("rb") as reader, target.open("xb") as writer:
        shutil.copyfileobj(reader, writer)
