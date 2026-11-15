from types import SimpleNamespace

from jarvis.mac.tmux_client import TmuxClient


def patch_run(monkeypatch, run):
    monkeypatch.setattr("jarvis.mac.tmux_client.subprocess.run", run)


def test_outside_tmux_there_are_no_clients_and_tmux_never_runs(monkeypatch):
    monkeypatch.delenv("TMUX", raising=False)
    calls: list[object] = []

    def run(*args, **kwargs):
        calls.append((args, kwargs))
        return SimpleNamespace(stdout=" 4321\n")

    patch_run(monkeypatch, run)
    assert TmuxClient()() == []
    assert calls == []


def test_inside_tmux_every_client_pid_is_listed(monkeypatch):
    monkeypatch.setenv("TMUX", "/tmp/tmux-501/default,1,0")
    calls: list[tuple[list[str], dict[str, object]]] = []

    def run(*args, **kwargs):
        calls.append((args[0], kwargs))
        return SimpleNamespace(stdout=" 4321\n4400\n")

    patch_run(monkeypatch, run)
    assert TmuxClient()() == [4321, 4400]
    command, options = calls[0]
    assert command == ["tmux", "list-clients", "-F", "#{client_pid}"]
    assert (options["timeout"], options["check"]) == (2.0, True)
