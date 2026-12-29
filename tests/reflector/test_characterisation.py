"""What one reflector run reads and writes, byte for byte, over a folder of invented notes.

`characterisation.json` holds, per reply, every file under the memory and skills folders, the
skills history, the intentions, the positions and the warnings; and once the message, the system
prompt and the sections of the session prompt.
"""

import datetime
import json
import os
import subprocess
import time
from pathlib import Path

import pytest
from loguru import logger

from jarvis.brain.context_assembler import ContextAssembler
from jarvis.contracts import ExchangeSummary, Intention
from jarvis.intentions import Intentions
from jarvis.intentions.intention_store import IntentionStore
from jarvis.notes import Notes
from jarvis.personality import Personality
from jarvis.personality.preset import default_preferences_path
from jarvis.reflector.reflector import Reflector
from jarvis.sdk.run_result import RunResult
from jarvis.sdk.text_delta import TextDelta
from tests.brain.conftest import intentions_of
from tests.fakes.owner import owner
from tests.memory.samples import turn

RECORD = Path(__file__).with_name("characterisation.json")
RESULT = RunResult(
    session_id="s-1", num_turns=1, cost_usd=0.01, stop_reason="end_turn", is_error=False, result=""
)
ZONE = "Europe/Berlin"
MTIME = datetime.datetime(2026, 3, 1, 12, 0).timestamp()
START = datetime.datetime(2026, 3, 8, 19, 0, tzinfo=datetime.UTC).timestamp()


def skill(slug: str, body: str) -> str:
    return f"---\nname: {slug}\ndescription: {body}\n---\n\n# {slug}\n\n## Mistakes\nnone\n"


MEMORY = (
    "# What I know about Alex\n\n## Facts\n- Alex bakes on Sunday — sourdough.\n"
    "- twice\n- twice\n\n"
    "## Standing preferences\n- in every reply: be brief [Overrides: greetings]\n\n"
    "## Recent\n- 2026-03-01 planning the garden\n\n## Mistakes\nnone\n"
)
SKILLS = {
    "bread-orders": skill("bread-orders", "Orders flour."),
    "writing-style": skill("writing-style", "Alex's voice."),
    "skill-template": skill("skill-template", "Mine."),
    "landau-thinking": skill("landau-thinking", "Mine."),
}
THREADS = {
    "open/garden-watering": (
        "Watering: the schedule is open.\n\n## Summary\nA watering plan — für the beds.\n\n"
        "## Where it stands\nAsked on 2026-03-01.\n\n## Open questions\nWhether the pump\n"
        'holds.\n\n## Said\n- 2026-03-01 10:00 Alex: "water at seven"\n'
    ),
    "open/no-where": "No where.\n\n## Summary\nSomething.\n",
    "open/legacy": "Legacy.\n\n## Where it stands\nWaiting.\n",
    "closed/book-dinner": (
        "Dinner: booked.\n\n## Summary\nBooked.\n\n## Where it stands\nBooked.\n\n## Said\n"
        '- 2026-03-02 09:00 Alex: "book it"\n'
    ),
}

NEW_THREAD = "Compost: started.\n\n## Summary\nThe compost bin.\n"
EVERY = (
    "=== MEMORY.md\n--- replace\n- Alex bakes on Sunday — sourdough.\n+++\n"
    "- Alex bakes on Saturday.\n--- append ## Mistakes\n- a mistake\n"
    "--- delete\n- 2026-03-01 planning the garden\n"
    "--- section ## Recent\n## Recent\n- 2026-03-08 baking\n"
    "=== skills/bread-orders/SKILL.md summary: bread-orders: proofing time\n"
    "--- append ## Mistakes\nproof longer\n"
    f"=== skills/club-newsletter/SKILL.md\n{skill('club-newsletter', 'Writes the newsletter.')}"
    "=== skills/writing-style/SKILL.md summary: writing-style: short instructed: "
    '"change my writing style"\n--- append ## Mistakes\nshort sentences\n'
    f"=== threads/open/compost-bin.md\n{NEW_THREAD}"
    '=== threads/open/book-dinner.md\n--- append ## Said\n- 2026-03-08 20:00 Alex: "move it"\n'
    "=== close threads/open/garden-watering.md\nThe pump holds;\n the rest is Alex's.\n"
    "=== intentions/flour-order.md\ndue: 2026-03-10 09:30\nAsk whether the mill answered.\n"
    "=== intentions/compost-bin.md\ndue: 2026-03-11 08:00\nTurn the compost,\nif it is dry.\n"
)
REPLIES = {
    "every_block": EVERY,
    "nothing_new": "NOTHING NEW",
    "owners_skill_uninstructed": (
        "=== MEMORY.md\n--- append ## Facts\n- new\n"
        "=== skills/writing-style/SKILL.md\n--- append ## Mistakes\nshort\n"
    ),
    "quote_absent": (
        "=== skills/writing-style/SKILL.md instructed: rewrite my writing style\n"
        + skill("writing-style", "Changed.")
    ),
    "memory_over_cap": (
        "=== MEMORY.md\n--- append ## Facts\n"
        + "- a long line\n" * 60
        + f"=== threads/open/compost-bin.md\n{NEW_THREAD}"
        + "=== intentions/flour-order.md\ndue: 2026-03-10 09:30\nLost.\n"
    ),
    "memory_without_sections": (
        f"=== threads/open/compost-bin.md\n{NEW_THREAD}=== MEMORY.md\n- Alex drinks tea.\n"
    ),
    "text_twice_and_absent": (
        "=== MEMORY.md\n--- replace\n- twice\n+++\n- once\n--- delete\nabsent\n"
        "--- append ## Nowhere\n- x\n"
    ),
    "skill_without_front_matter": (
        "=== MEMORY.md\n--- append ## Facts\n- new\n=== skills/cad-changes/SKILL.md\n# CAD\n"
    ),
    "edits_on_an_absent_skill": "=== skills/absent/SKILL.md\n--- append ## Mistakes\nx\n",
    "path_outside": "=== problems.md\nwish\n",
    "thread_path_wrong": (
        "=== MEMORY.md\n--- append ## Facts\n- new\n=== threads/later/compost-bin.md\nx\n"
    ),
    "threads_refused": (
        "=== threads/open/compost-bin.md\nCompost.\n"
        "=== threads/open/garden-watering.md\n--- delete\n## Summary\n"
        '=== threads/open/absent.md\n--- append ## Said\n- "b"\n'
        "=== close threads/open/book-dinner.md\nDone.\n"
        "=== close threads/open/ghost.md\nDone.\n"
        "=== close threads/open/no-where.md\nDone.\n"
        "=== close threads/open/legacy.md\nDone.\n"
    ),
    "reminder_without_a_time": (
        "=== intentions/flour-order.md\nsoon\nAsk.\n"
        "=== intentions/compost-bin.md\ndue: 2026-03-11 08:00\nTurn it.\n"
    ),
    "reminder_impossible_date": (
        f"=== threads/open/compost-bin.md\n{NEW_THREAD}"
        "=== intentions/new-one.md\ndue: 2026-13-41 08:00\nNever.\n"
    ),
    "text_outside_blocks": "I learned something.\n=== MEMORY.md\nx\n",
    "error_result": EVERY,
}


def git(path: Path, *args: str) -> str:
    identity = ("-c", "user.name=Alex", "-c", "user.email=alex@example.com")
    return subprocess.run(
        ["git", "-C", str(path), *identity, *args], capture_output=True, text=True, check=True
    ).stdout


@pytest.fixture(autouse=True)
def zone(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("TZ", ZONE)
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


def build(config, memory, gateway, prompts, character, plugin: Path, defaults: Path):
    """Returns the reflector over the folders of `config`: the one entry point of this test."""
    config = config.model_copy(
        update={"memory_file": config.memory_file.model_copy(update={"enabled": True})}
    )
    data = config.paths.data_dir / "memory"
    personality = Personality(config, memory, owner())
    return Reflector(
        gateway,
        prompts,
        memory.turns,
        memory.exchanges,
        memory.kv,
        Notes(data, config.owner_skills_dir, 700),
        intentions_of(memory, personality.time.parse),
        config.memory_file,
        owner(),
        "Jarvis",
        character,
        plugin,
        defaults,
        personality.time.parse,
    )


async def seed(config, memory, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Writes the notes, the skills repository, the turns and the held reminders."""
    prompts_dir = config.paths.config_dir / "prompts"
    (prompts_dir / "reflector.md").write_text("# Reflector\n\nKeep the notes of {owner}.\n")
    (prompts_dir / "responder.md").write_text("Answer {owner}.\n\n{tool_summary}\n\nBe brief.\n")
    data = config.paths.data_dir / "memory"
    data.mkdir(parents=True)
    (data / "MEMORY.md").write_text(MEMORY, encoding="utf-8")
    (data / "skills.json").write_text('["bread-orders", "gone"]\n')
    for name, text in THREADS.items():
        path = data / "threads" / f"{name}.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        os.utime(path, (MTIME, MTIME))
    skills = config.owner_skills_dir
    for slug, text in SKILLS.items():
        (skills / slug).mkdir(parents=True)
        (skills / slug / "SKILL.md").write_text(text)
    git(skills, "init", "-q")
    git(skills, "config", "user.name", "Alex")
    git(skills, "config", "user.email", "alex@example.com")
    git(skills, "add", "-A")
    git(skills, "commit", "-qm", "Initial")
    (skills / "writing-style" / "SKILL.md").write_text(SKILLS["writing-style"] + "edited\n")
    plugin = tmp_path / "bundled"
    for slug in ("skill-template", "landau-thinking"):
        (plugin / "skills" / slug).mkdir(parents=True)
        (plugin / "skills" / slug / "SKILL.md").write_text(skill(slug, "Bundled."))
    await memory.conversations.open("C-1", START)
    said = [
        ("user", "Please change my writing style skill: short sentences."),
        ("assistant", "Let me see. Done."),
        ("user", "Remind me about the flour order."),
    ]
    for n, (speaker, text) in enumerate(said):
        extra = {"opener_text": "Let me see."} if speaker == "assistant" else {}
        await memory.turns.append(turn(f"T-{n}", "C-1", START + n, text, speaker=speaker, **extra))
    await memory.turns.append(
        turn("T-x", "C-1", START + 5, "A secret.", speaker="user", off_record=True)
    )
    await memory.exchanges.append(
        ExchangeSummary(ref="T-1", conversation_id="C-1", ts=START + 1.5, summary="searched")
    )
    store = IntentionStore(memory.database)
    for intention_id, text, due in (
        ("I-old", "Ask about the flour.", datetime.datetime(2026, 3, 9, 9, 0).timestamp()),
        ("I-untimed", "Untimed.", None),
    ):
        await store.add(
            Intention(
                intention_id=intention_id, text=text, due_ts=due, status="open", created_ts=1.0
            )
        )
    await memory.kv.set("memory_pass.intention.flour-order", "I-old")
    return plugin


def files(root: Path) -> dict[str, str]:
    return {
        path.relative_to(root).as_posix(): path.read_bytes().decode()
        for path in sorted(root.rglob("*"))
        if path.is_file() and ".git" not in path.parts
    }


async def state(config, memory) -> dict:
    rows = await memory.database.run(
        lambda connection: connection.execute(
            "SELECT intention_id, text, due_ts, status, done_ts IS NOT NULL AS done "
            "FROM intentions ORDER BY rowid"
        ).fetchall()
    )
    kv = await memory.database.run(
        lambda connection: connection.execute(
            "SELECT key, value FROM kv WHERE key LIKE 'memory_pass.%' ORDER BY key"
        ).fetchall()
    )
    texts = {row["intention_id"]: row["text"] for row in rows}
    skills = config.owner_skills_dir
    return {
        "memory": files(config.paths.data_dir / "memory"),
        "skills": files(skills),
        "history": git(skills, "log", "--format=%an|%s", "--name-only").split("\n"),
        "intentions": [[row["text"], row["due_ts"], row["status"], row["done"]] for row in rows],
        # A position naming no stored intention has no effect and stays out of the record.
        "positions": {
            row["key"]: texts.get(row["value"], row["value"])
            for row in kv
            if row["value"] in texts or not row["value"].startswith("I-")
        },
    }


@pytest.mark.parametrize("name", REPLIES)
async def test_a_reply_leaves_the_recorded_files_and_refusals(
    name, config, memory, gateway, prompts, character, tmp_path, monkeypatch
):
    plugin = await seed(config, memory, tmp_path, monkeypatch)
    defaults = default_preferences_path(config.paths.config_dir, config.personality.preset)
    defaults.parent.mkdir(parents=True, exist_ok=True)
    defaults.write_text("- when called: answer first.\n")
    reflector = build(config, memory, gateway, prompts, character, plugin, defaults)
    result = RESULT.model_copy(update={"is_error": name == "error_result"})
    gateway.script("memory", [TextDelta(text=REPLIES[name]), result])
    lines = []

    def sink(message):
        record = message.record
        text = record["message"]
        if record["level"].no < 20 and not text.startswith(("Memory edit", "Reflector")):
            return
        error = record["exception"]
        lines.append(text + (f" | {error.type.__name__}: {error.value}" if error else ""))

    handle = logger.add(sink, level="DEBUG")
    await reflector.run()
    logger.remove(handle)
    today = datetime.date.today().isoformat()

    def fixed(value) -> str:
        text = json.dumps(value, ensure_ascii=False)
        text = text.replace(today, "<TODAY>").replace(str(tmp_path), "<TMP>")
        return json.loads(text)

    seen = {"state": fixed(await state(config, memory)), "log": fixed(lines)}
    if name == "every_block":
        [message] = gateway.sessions[0].prompts
        system = (config.paths.data_dir / "run" / "memory" / "system_prompt.md").read_text()
        seen["message"] = fixed(message.replace(character.text(), "<CHARACTER>"))
        seen["system"] = system
    recorded = json.loads(RECORD.read_text()) if RECORD.is_file() else {}
    if os.environ.get("CHARACTERISE"):
        recorded[name] = seen
        RECORD.write_text(json.dumps(recorded, indent=1, ensure_ascii=False) + "\n")
    assert seen == recorded[name]


async def sections(config, memory, prompts) -> str:
    """Returns the memory, threads and held sections of a session prompt."""
    context = session_context(config, memory, prompts)
    text = (await context.session_prompt("r-1", None, [])).path.read_text()
    return text[text.index("# How you speak") : text.index("## My body")]


def session_context(config, memory, prompts):
    """Returns the context assembler over the folders of `config`."""
    personality = Personality(config, memory, owner())
    intentions = Intentions(
        memory.database,
        [].append,
        personality.time.parse,
        personality.time.local,
        None,
    )
    return ContextAssembler(
        personality,
        memory.turns,
        prompts,
        owner(),
        config,
        "",
        Notes(
            config.paths.data_dir / "memory",
            config.owner_skills_dir,
            config.memory_file.max_chars,
        ),
        intentions.held,
    )


async def test_the_session_prompt_holds_the_recorded_sections(
    config, memory, prompts, tmp_path, monkeypatch
):
    await seed(config, memory, tmp_path, monkeypatch)
    defaults = default_preferences_path(config.paths.config_dir, config.personality.preset)
    defaults.parent.mkdir(parents=True, exist_ok=True)
    defaults.write_text("- when called: answer first.\n")
    seen = await sections(config, memory, prompts)
    recorded = json.loads(RECORD.read_text()) if RECORD.is_file() else {}
    if os.environ.get("CHARACTERISE"):
        recorded["session"] = seen
        RECORD.write_text(json.dumps(recorded, indent=1, ensure_ascii=False) + "\n")
    assert seen == recorded["session"]
