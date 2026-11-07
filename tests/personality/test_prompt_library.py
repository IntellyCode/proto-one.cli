from pathlib import Path

from jarvis.personality.prompt_library import PromptLibrary

PROMPT = 'Tell {owner} the result. Reply as {"speak": true, "text": "..."}; {owner} decides.\n'


def _library(tmp_path: Path) -> PromptLibrary:
    prompts = tmp_path / "prompts"
    prompts.mkdir()
    (prompts / "heartbeat_wiki.md").write_text(PROMPT)
    return PromptLibrary(prompts, tmp_path / "run", "Denis")


def test_text_substitutes_owner_and_keeps_json_braces(tmp_path):
    assert _library(tmp_path).text("heartbeat_wiki") == (
        'Tell Denis the result. Reply as {"speak": true, "text": "..."}; Denis decides.\n'
    )


def test_file_writes_the_rendered_prompt_under_run_prompts(tmp_path):
    library = _library(tmp_path)
    path = library.file("heartbeat_wiki")
    assert path == tmp_path / "run" / "prompts" / "heartbeat_wiki.md"
    assert path.is_absolute()
    assert path.read_text() == library.text("heartbeat_wiki")


def test_file_carries_the_latest_edit(tmp_path):
    library = _library(tmp_path)
    library.file("heartbeat_wiki")
    (tmp_path / "prompts" / "heartbeat_wiki.md").write_text("Hello {owner}.\n")
    assert library.file("heartbeat_wiki").read_text() == "Hello Denis.\n"
