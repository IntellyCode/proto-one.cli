from pathlib import Path

from jarvis.contracts.records.evidence import Evidence
from jarvis.workers.evidence_check import EvidenceCheck


async def test_a_quote_present_with_other_line_breaks_is_found(tmp_path: Path):
    page = tmp_path / "notes.md"
    page.write_text("The first line.\nThe code word is   HERON.\nThe last line.\n")
    note, misses = await EvidenceCheck().check(
        [Evidence(path=str(page), line=2, quote="The code word\nis HERON.")], tmp_path
    )
    assert note == "1 of 1 quotes found in their files"
    assert misses == []


async def test_a_changed_quote_is_a_miss_with_its_path(tmp_path: Path):
    page = tmp_path / "notes.md"
    page.write_text("The code word is HERON.\n")
    note, misses = await EvidenceCheck().check(
        [Evidence(path=str(page), line=3, quote="The code word is OSPREY.")], tmp_path
    )
    assert note == "0 of 1 quotes found in their files"
    assert misses == [f"{page}:3: quote absent from the file: The code word is OSPREY."]


async def test_a_relative_path_reads_from_the_task_folder(tmp_path: Path):
    folder = tmp_path / "project"
    folder.mkdir()
    (folder / "notes.md").write_text("The code word is KESTREL.\n")
    note, misses = await EvidenceCheck().check(
        [Evidence(path="notes.md", quote="The code word is KESTREL.")], folder
    )
    assert note == "1 of 1 quotes found in their files"
    assert misses == []


async def test_a_url_counts_as_web(tmp_path: Path):
    page = tmp_path / "notes.md"
    page.write_text("The code word is HERON.\n")
    note, misses = await EvidenceCheck().check(
        [
            Evidence(path="https://example.org/page", quote="Anything."),
            Evidence(path=str(page), quote="The code word is HERON."),
        ],
        tmp_path,
    )
    assert note == "1 of 1 quotes found in their files; 1 web quotes unchecked"
    assert misses == []


async def test_a_missing_file_is_unreadable(tmp_path: Path):
    missing = tmp_path / "gone.md"
    note, misses = await EvidenceCheck().check(
        [Evidence(path=str(missing), quote="The code word is HERON.")], tmp_path
    )
    assert note == "0 of 1 quotes found in their files"
    assert misses == [f"{missing}: unreadable (FileNotFoundError)"]


async def test_no_evidence_gives_no_note(tmp_path: Path):
    assert await EvidenceCheck().check([], tmp_path) == (None, [])
