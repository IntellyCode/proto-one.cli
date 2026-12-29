"""The INFO calls under `src/` are the level contract: each module and template is fixed here."""

import ast
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1] / "src"

INFO_CALLS = {
    (
        "jarvis.agents.agent_opener",
        "Agent {} opened on {} at {} effort",
    ),
    ("jarvis.app.app_lifecycle", "Garbage collector skips {} startup objects"),
    ("jarvis.app.app_lifecycle", "Jarvis started in {} mode"),
    ("jarvis.app.app_lifecycle", "Jarvis stopped"),
    ("jarvis.app.app_lifecycle", "Reload state saved for {}"),
    ("jarvis.app.app_lifecycle", "Resumed conversation {}"),
    ("jarvis.app.core_builder", "Closed orphaned conversations {}"),
    (
        "jarvis.app.health_beat",
        "Health: up={:.0f} turns={} replies={} agents={}{} loop_lag_ms={:.0f} "
        "audio={} mind={} voice={} usage={}",
    ),
    ("jarvis.app.log_setup", "Jarvis starting: run={} pid={} data_dir={} debug={}"),
    ("jarvis.app.model_fetcher", "Fetching {}"),
    ("jarvis.app.reload_trigger", "Reload requested by the mind"),
    ("jarvis.app.shutdown_trigger", "Shutdown requested by the mind"),
    ("jarvis.app.status_publisher", "Memory after {}: {}"),
    ("jarvis.app.status_publisher", "System {} {} in {:.2f} s"),
    ("jarvis.audio.duplex_audio", "Duplex audio on input {} and output {}"),
    ("jarvis.audio.duplex_audio", "Separate audio streams: their clocks differ by {:.1f} ms"),
    ("jarvis.audio.streaming_transcriber", "Parakeet loaded from {}"),
    ("jarvis.reflector.reflector", "Reflector read {} turns and wrote {}"),
    ("jarvis.brain.responder", "Responder session stays closed: usage paused"),
    ("jarvis.brain.responder_session", "Responder session open: session={} effort={} judged={}"),
    ("jarvis.cli", "Reloading: {}"),
    ("jarvis.helpers.helper", "{} helper ready (pid {})"),
    (
        "jarvis.lexicon.word_sources",
        "No Parakeet vocabulary at {}; ordinary words come from the dictionary alone",
    ),
    (
        "jarvis.lexicon.word_sources",
        "No dictionary at {}; ordinary words come from Parakeet alone",
    ),
    ("jarvis.mac.calendar.calendar_tools", "Calendar delete: id={}"),
    ("jarvis.mac.calendar.calendar_tools", "Calendar remove"),
    (
        "jarvis.mac.chrome.chrome_opener",
        "Chrome ready in {:.1f} s (socket {:.1f} s, bridge {:.1f} s)",
    ),
    ("jarvis.mac.iwork.iwork_tools", "iWork move to the Trash: {} document {}"),
    ("jarvis.mac.mail.mail_log", "Mail {} outcome: failed, {}{}"),
    ("jarvis.mac.mail.mail_log", "Mail {} outcome: ok{}"),
    ("jarvis.mac.mail.mail_log", "Mail {} submitted{}"),
    ("jarvis.mac.reminders.reminders_tools", "Reminder delete: id={}"),
    ("jarvis.mac.reminders.reminders_tools", "Reminder list delete"),
    ("jarvis.tools.send_approval", "Send {} released by its code"),
    ("jarvis.mac.whatsapp.whatsapp_app", "WhatsApp {} call started"),
    ("jarvis.memory.database", "Opened database {}"),
    ("jarvis.memory.embedder", "Embedding model loads from the hub's current revision"),
    ("jarvis.memory.migrations.migrator", "Migrated {} to schema version {}; snapshot {}"),
    ("jarvis.memory.migrations.migrator", "Snapshot {} holds {} tables with equal row counts"),
    ("jarvis.personality.owner_name", "Owner's name: {}"),
    (
        "jarvis.brain.handover",
        "Responder handed over from {} to {}: {} lines summarised, {} carried, {} caught up",
    ),
    ("jarvis.sdk.usage_gate", "Claude usage is available again"),
    ("jarvis.skills.skills", "Skills loaded: {} (plugin roots: {})"),
    ("jarvis.speech.pocket_tts_engine", "Pocket TTS loaded with voice {}"),
    (
        "jarvis.speech.qwen_tts_engine",
        "Qwen3-TTS {} loaded from {} with voice {}: {:.2f} GB of MLX memory "
        "(peak {:.2f} GB), warm-up real-time factor {:.2f}",
    ),
}


def _is_info_call(node: ast.AST) -> bool:
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "info"
        and isinstance(node.func.value, ast.Name)
        and node.func.value.id == "logger"
    )


def _info_calls() -> set[tuple[str, str]]:
    """Returns the module and the literal template of every `logger.info` call under `src/`."""
    found = set()
    for path in SOURCE.rglob("*.py"):
        module = ".".join(path.relative_to(SOURCE).with_suffix("").parts).removesuffix(".__init__")
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if _is_info_call(node):
                template = node.args[0]
                assert isinstance(template, ast.Constant), f"{module}:{node.lineno} is not literal"
                found.add((module, template.value))
    return found


def test_info_calls_match_the_contract():
    assert _info_calls() == INFO_CALLS
