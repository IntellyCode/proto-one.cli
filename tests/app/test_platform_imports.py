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


def test_another_system_gets_an_empty_machine_and_the_wiring_imports() -> None:
    """`this_machine` answers `Machine()` there, and the app and its roots import."""
    result = _run(
        """
        import jarvis.app.jarvis_app
        import jarvis.app.initializer
        from jarvis.machine.machine import Machine
        from jarvis.machine.this_machine import this_machine

        sys.platform = "win32"
        assert this_machine(None) == Machine()
        """
    )
    assert result.returncode == 0, result.stderr


def test_the_command_line_and_the_mac_drivers_load_no_claude_or_database() -> None:
    """What `jarvis --transcription` imports leaves Claude, the database and the mind out."""
    result = _run(
        """
        import jarvis.cli
        import jarvis.machine.macos.drivers

        heavy = (
            "claude_agent_sdk", "mcp", "sqlite3", "jarvis.sdk", "jarvis.brain",
            "jarvis.memory.memory_store", "jarvis.speech.speech_output", "jarvis.ui.terminal_ui",
        )
        assert not [name for name in sys.modules if name.startswith(heavy)]
        """
    )
    assert result.returncode == 0, result.stderr


def test_the_reload_check_imports_the_whole_app() -> None:
    """A broken module of the app stops a reload: the check imports past the command line."""
    result = _run(
        """
        from jarvis.app.reload_preflight import START_CHECK

        sys.argv = ["check"]
        exec(START_CHECK)
        assert "jarvis.app.voice_builder" in sys.modules
        """
    )
    assert result.returncode == 0, result.stderr
