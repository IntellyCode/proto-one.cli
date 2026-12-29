"""The app on a version-19 file: it starts, and what the owner held carries over."""

from tests.memory import version_19
from tests.rig.steps import say, silent, use

REMINDER = "a reminder you held is due: call the lease office"
NEWS = "still to say"


def mind(query):
    if "spelled" in query.prompt.rsplit("\n", 1)[-1]:
        yield use("lexicon_correct", heard="sonar bell", meant="Zonar")
        yield say("Noted.")
    elif REMINDER in query.prompt:
        yield say("Call the lease office.")
    elif "[Person" in query.prompt.rsplit("\n", 1)[-1]:
        yield say("Yes.")
    else:
        yield silent()


def carried(rig, line: str) -> int:
    """How many queries carried `line` to System 1 as their news."""
    return sum(line in query.prompt for query in rig.claude.asked())


def heard(run) -> list[str]:
    return [record["text"] for record in run.records() if record["speaker"] == "user"]


async def test_an_upgraded_file_answers_tells_its_reminder_once_and_keeps_its_words(rig):
    path = rig.config.paths.data_dir / "jarvis.db"
    version_19.build(path, pause_bytes=100)
    rig.claude.mind = mind
    async with rig.run() as j:
        await j.until(lambda: "office." in j.room.heard)
        await j.quiet()
        j.say("what is nigh tian risk.", after=0.3)
        await j.until(lambda: "what is Knightian risk." in heard(j))
        await j.until(lambda: "Yes." in j.heard)
        await j.quiet()
        j.say("it is spelled Zonar.", after=0.3)
        await j.until(lambda: "Noted." in j.heard)
        await j.quiet()
    async with rig.run() as j:
        await j.silence(1.0)
        j.say("ring the sonar bell.", after=0.3)
        await j.until(lambda: "ring the Zonar." in heard(j))
        j.say("is it nigh tian.", after=2.0)
        await j.until(lambda: "is it Knightian." in heard(j))
        await j.quiet()
    assert carried(rig, REMINDER) == 1
    assert (rig.config.paths.data_dir / "lexicon.yaml").is_file()
