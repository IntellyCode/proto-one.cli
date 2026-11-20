import asyncio
from pathlib import Path

from jarvis.skills.skills import Skills
from tests.fakes.owner import owner


def write(root: Path, name: str, description: str, body: str = "Steps.") -> None:
    folder = root / "skills" / name
    folder.mkdir(parents=True)
    front = f"---\nname: {name}\ndescription: {description}\n---\n"
    (folder / "SKILL.md").write_text(front + body + "\n")


def built(
    learned: Path, owned: Path | None, menu_max: int = 10, uses: dict[str, float] | None = None
) -> Skills:
    async def recent() -> dict[str, float]:
        return uses or {}

    skills = Skills(learned, owned, owner(), "Jarvis", menu_max, recent)
    asyncio.run(skills.refresh())
    return skills


def test_the_menu_lists_both_kinds_most_recently_used_first(tmp_path: Path):
    learned, owned = tmp_path / "learned", tmp_path / "owned"
    write(learned, "email-drafts", "Drafting an email.")
    write(learned, "derivations", "Checking a derivation.")
    write(owned, "landau-thinking", "A way of thinking.")

    menu = built(learned, owned, uses={"derivations": 9.0}).menu().splitlines()

    assert menu[0] == "## My skills"
    assert f"Learned from Denis's work, in {learned / 'skills'}:" in menu
    assert f"Denis's skills, in {owned / 'skills'}:" in menu
    assert [line for line in menu if line.startswith("- ")] == [
        "- derivations: Checking a derivation.",
        "- email-drafts: Drafting an email.",
        "- landau-thinking: A way of thinking.",
    ]


def test_admit_resolves_names_and_names_the_unknown_ones(tmp_path: Path):
    learned, owned = tmp_path / "learned", tmp_path / "owned"
    write(learned, "email-drafts", "Drafting.")
    write(owned, "landau-thinking", "Thinking.")
    skills = built(learned, owned)

    assert skills.admit(["landau-thinking", "email-drafts", "email-drafts"]) == (
        ["landau-thinking", "email-drafts"],
        None,
    )
    assert skills.admit(["email-drafts", "ghost", "phantom"]) == (
        ["email-drafts"],
        "No skill is called ghost, phantom; the task runs without them.",
    )


def test_section_fills_a_learned_skills_placeholders_and_skips_unknown_names(tmp_path: Path):
    learned = tmp_path / "learned"
    write(learned, "email-drafts", "Drafting.", "{owner} asks {name} for {brace}.")

    assert built(learned, None).section(["email-drafts", "ghost"]) == (
        "## Your skill: email-drafts\nDenis asks Jarvis for {brace}."
    )
