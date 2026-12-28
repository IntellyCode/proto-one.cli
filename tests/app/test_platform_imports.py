"""Tests that importing `jarvis.cli` needs no Apple, MLX or POSIX-only library.

It runs in a separate Python process where the blocked libraries raise ImportError.
"""

import subprocess
import sys
import textwrap

BLOCKED = (
    "objc",
    "AppKit",
    "Foundation",
    "Quartz",
    "EventKit",
    "ApplicationServices",
    "Carbon",
    "CoreAudio",
    "mlx",
    "mlx_lm",
    "mlx_audio",
    "mlx_embeddings",
    "parakeet_mlx",
    "termios",
    "resource",
)

PRELUDE = textwrap.dedent(
    """
    import sys

    BLOCKED = {blocked!r}

    class Block:
        def find_spec(self, name, path=None, target=None):
            if name.split(".")[0] in BLOCKED:
                raise ImportError(f"blocked for this test: {{name}}")
            return None

    for name in list(sys.modules):
        if name.split(".")[0] in BLOCKED:
            del sys.modules[name]
    sys.meta_path.insert(0, Block())
    """
)


def _run(body: str) -> subprocess.CompletedProcess[str]:
    script = PRELUDE.format(blocked=BLOCKED) + textwrap.dedent(body)
    return subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )


def test_cli_imports_and_help_runs_without_platform_libraries() -> None:
    """`jarvis.cli` imports, and `--help` prints usage and exits 0, with every block in place."""
    result = _run(
        """
        import jarvis.cli

        try:
            jarvis.cli.main(["--help"])
        except SystemExit as exc:
            raise SystemExit(exc.code)
        """
    )
    assert result.returncode == 0, result.stderr
    assert "usage: jarvis" in result.stdout
