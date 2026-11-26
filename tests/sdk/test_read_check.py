import os

from jarvis.sdk.read_check import ReadCheck


async def test_a_file_inside_a_read_root_is_readable(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    page = root / "page.md"
    page.write_text("notes")
    check = ReadCheck([root], [], root)
    assert await check.reason(str(page)) is None


async def test_a_file_outside_every_root_answers_the_readable_folders_reason(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    outside = tmp_path / "outside.txt"
    outside.write_text("outside")
    check = ReadCheck([root], [], root)
    reason = await check.reason(str(outside))
    assert reason is not None and "outside the readable folders" in reason


async def test_a_file_matching_a_deny_pattern_is_closed_to_every_session(tmp_path):
    secret = tmp_path / "secret"
    secret.mkdir()
    key = secret / "key.txt"
    key.write_text("key")
    check = ReadCheck([tmp_path], [f"{tmp_path}/secret/**"], tmp_path)
    reason = await check.reason(str(key))
    assert reason is not None and "closed to every session" in reason


async def test_a_symlink_inside_a_root_pointing_outside_answers_a_reason(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    outside = tmp_path / "outside.txt"
    outside.write_text("outside")
    link = root / "link.txt"
    os.symlink(outside, link)
    check = ReadCheck([root], [], root)
    assert await check.reason(str(link)) is not None


async def test_write_reason_follows_the_write_roots_of_the_same_policy(tmp_path):
    work = tmp_path / "work"
    work.mkdir()
    check = ReadCheck([tmp_path], [f"{work}/secret/**"], tmp_path, [work])
    assert await check.write_reason(str(work / "a.pages")) is None
    assert "may write" in await check.write_reason(str(tmp_path / "b.pages"))
    assert "closed to every session" in await check.write_reason(str(work / "secret" / "c.key"))
    assert await check.reason(str(tmp_path / "b.pages")) is None


async def test_a_check_with_the_root_as_write_root_writes_inside_it_and_nowhere_else(tmp_path):
    root = tmp_path / "root"
    (root / "secret").mkdir(parents=True)
    check = ReadCheck([root], [f"{root}/secret/**"], tmp_path, [root])
    assert await check.write_reason(str(root / "a.md")) is None
    assert await check.write_reason(str(root / "secret" / "k")) is not None
    assert await check.write_reason(str(tmp_path / "outside.md")) is not None


async def test_a_check_without_write_roots_refuses_every_write(tmp_path):
    check = ReadCheck([tmp_path], [], tmp_path)
    assert await check.write_reason(str(tmp_path / "a.md")) is not None
