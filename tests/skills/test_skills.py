import asyncio
from pathlib import Path

from jarvis.skills.skills import Skills
from tests.fakes.owner import owner


def write(root: Path, name: str, description: str, body: str = "Steps.") -> None:
    folder = root / "skills" / name
    folder.mkdir(parents=True)
    front = f"---\nname: {name}\ndescription: {description}\n---\n"
    (folder / "SKILL.md").write_text(front + body + "\n")


def built(owned: Path | None, menu_max: int = 10, uses: dict[str, float] | None = None) -> Skills:
    async def recent() -> dict[str, float]:
        return uses or {}

    skills = Skills(owned, owner(), menu_max, recent)
    asyncio.run(skills.refresh())
    return skills


def test_the_menu_lists_the_owners_skills_most_recently_used_first(tmp_path: Path):
    write(tmp_path, "landau-thinking", "A way of thinking.")
    write(tmp_path, "derivations", "Checking a derivation.")

    menu = built(tmp_path, uses={"derivations": 9.0}).menu().splitlines()

    assert menu[0] == "## My skills"
    assert f"Alex's skills, in {tmp_path / 'skills'}:" in menu
    assert [line for line in menu if line.startswith("- ")] == [
        "- derivations: Checking a derivation.",
        "- landau-thinking: A way of thinking.",
    ]


def test_the_menu_counts_the_skills_beyond_menu_max(tmp_path: Path):
    for name in ("a-one", "b-two", "c-three"):
        write(tmp_path, name, "Does it.")

    menu = built(tmp_path, menu_max=2).menu().splitlines()

    assert [line for line in menu if line.startswith("- ")] == [
        "- a-one: Does it.",
        "- b-two: Does it.",
    ]
    assert menu[-1] == "1 more."


def test_the_menu_without_a_plugin_names_the_missing_folder():
    assert built(None).menu().splitlines()[-1] == "No skills folder is configured."


def test_plugins_returns_the_owner_root(tmp_path: Path):
    write(tmp_path, "landau-thinking", "Thinking.")

    assert built(tmp_path).plugins() == [tmp_path]
    assert built(None).plugins() == []


def test_admit_resolves_names_and_names_the_unknown_ones(tmp_path: Path):
    write(tmp_path, "landau-thinking", "Thinking.")
    write(tmp_path, "orchestrator", "Orchestrating.")
    skills = built(tmp_path)

    assert skills.admit(["landau-thinking", "orchestrator", "orchestrator"]) == (
        ["landau-thinking", "orchestrator"],
        None,
    )
    assert skills.admit(["orchestrator", "ghost", "phantom"]) == (
        ["orchestrator"],
        "No skill is called ghost, phantom; the task runs without them.",
    )


def test_section_carries_the_text_of_the_known_names(tmp_path: Path):
    write(tmp_path, "orchestrator", "Orchestrating.", "Plan {owner} {brace}.")

    assert built(tmp_path).section(["orchestrator", "ghost"]) == (
        "## Your skill: orchestrator\nPlan {owner} {brace}."
    )
