import asyncio

from jarvis.watch import DirectoryWatch


async def test_creating_and_rewriting_a_file_each_wake_the_watch(tmp_path):
    watch = DirectoryWatch(tmp_path, 0.05)
    watch.set_files({"1.json"})
    watch.start()
    try:
        assert await watch.wait(0.2) is False

        target = tmp_path / "1.json"
        target.write_text("a")
        assert await watch.wait(2.0) is True

        with target.open("w") as f:
            f.write("b")
            f.flush()
        assert await watch.wait(2.0) is True

        target.unlink()
        assert await watch.wait(2.0) is True
        assert await watch.wait(0.2) is False
    finally:
        watch.stop()


async def test_a_burst_of_writes_gives_one_wake(tmp_path):
    watch = DirectoryWatch(tmp_path, 0.1)
    watch.set_files({f"{i}.json" for i in range(5)})
    watch.start()
    try:
        for i in range(5):
            (tmp_path / f"{i}.json").write_text("x")
            await asyncio.sleep(0.01)
        assert await watch.wait(2.0) is True
        assert await watch.wait(0.3) is False
    finally:
        watch.stop()


async def test_a_missing_directory_is_watched_once_it_appears(tmp_path):
    folder = tmp_path / "later"
    watch = DirectoryWatch(folder, 0.05)
    watch.set_files({"1.json", "2.json"})
    watch.start()
    try:
        assert await watch.wait(0.2) is False
        folder.mkdir()
        assert await watch.wait(0.2) is True
        (folder / "1.json").write_text("a")
        assert await watch.wait(2.0) is True
    finally:
        watch.stop()


async def test_a_deleted_and_recreated_directory_resumes_notices(tmp_path):
    folder = tmp_path / "watched"
    folder.mkdir()
    (folder / "1.json").write_text("a")
    watch = DirectoryWatch(folder, 0.05)
    watch.set_files({"1.json", "2.json"})
    watch.start()
    try:
        (folder / "1.json").unlink()
        folder.rmdir()
        assert await watch.wait(2.0) is True
        folder.mkdir()
        await watch.wait(0.2)
        (folder / "2.json").write_text("b")
        assert await watch.wait(2.0) is True
    finally:
        watch.stop()


async def test_a_file_replaced_by_rename_notifies_on_in_place_writes(tmp_path):
    target = tmp_path / "1.json"
    target.write_text("a")
    watch = DirectoryWatch(tmp_path, 0.05)
    watch.set_files({"1.json"})
    watch.start()
    try:
        replacement = tmp_path / "tmp"
        replacement.write_text("b")
        replacement.replace(target)
        assert await watch.wait(2.0) is True
        assert await watch.wait(0.2) is False
        with target.open("w") as f:
            f.write("c")
            f.flush()
        assert await watch.wait(2.0) is True
    finally:
        watch.stop()


async def test_only_the_named_files_are_watched(tmp_path):
    (tmp_path / "1.json").write_text("a")
    (tmp_path / "2.json").write_text("b")
    watch = DirectoryWatch(tmp_path, 0.05)
    watch.start()
    try:
        assert watch.watched == []
        watch.set_files({"1.json"})
        assert watch.watched == ["1.json"]
        watch.set_files(set())
        assert watch.watched == []
        (tmp_path / "2.json").write_text("c")
        assert await watch.wait(0.3) is False
    finally:
        watch.stop()
