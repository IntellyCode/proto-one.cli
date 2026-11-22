from jarvis.app.claude_md_section import SECTION, ClaudeMdSection


def test_the_section_is_appended_once_and_an_existing_heading_stays_unchanged(tmp_path):
    path = tmp_path / ".claude" / "CLAUDE.md"
    path.parent.mkdir()
    path.write_text("# Notes\n")
    section = ClaudeMdSection()

    assert section.ensure(path) is True
    first = path.read_bytes()
    assert section.ensure(path) is False

    assert path.read_bytes() == first
    assert SECTION in path.read_text()
    other = tmp_path / "other.md"
    other.write_text("### messages from jarvis\nown words\n")
    assert section.ensure(other) is False
    assert other.read_text() == "### messages from jarvis\nown words\n"


def test_a_heading_that_starts_with_the_name_counts_as_the_section(tmp_path):
    path = tmp_path / "CLAUDE.md"
    path.write_text("## Messages from Jarvis: rules\nexisting\n")

    assert ClaudeMdSection().ensure(path) is False
