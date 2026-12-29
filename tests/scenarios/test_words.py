"""The owner's word list: what he wrote stays, a correction is added, a wrong line is told."""

from tests.rig.steps import say, use


def mind(query):
    last = query.prompt.rsplit("\n", 1)[-1]
    if "spelled" in last:
        yield use("lexicon_correct", heard="quorble", meant="Quarbel")
        yield say("Noted.")
    else:
        yield say("Yes.")


def heard(run) -> list[str]:
    return [record["text"] for record in run.records() if record["speaker"] == "user"]


def words(rig):
    data = rig.config.paths.data_dir
    data.mkdir(parents=True, exist_ok=True)
    return data / "lexicon.yaml"


async def test_a_wrong_line_in_the_word_list_leaves_jarvis_starting_and_says_so(rig, capsys):
    path = words(rig)
    path.write_text("- term: Zonar\n  aliases: [sonar bell]\n- term: 1984\n")
    rig.claude.mind = mind
    async with rig.run() as j:
        j.say("ring the sonar bell.")
        await j.until(lambda: "ring the Zonar." in heard(j))
        shown = j.screen + capsys.readouterr().out
    assert f"{path} line 3" in shown


async def test_a_corrected_word_survives_a_restart_beside_his_comment(rig):
    path = words(rig)
    path.write_text("# the lab\n- term: Zonar\n")
    rig.claude.mind = mind
    async with rig.run() as j:
        j.say("it is spelled Quarbel.")
        await j.until(lambda: "Noted." in j.heard)
        await j.quiet()
    async with rig.run() as j:
        j.say("call quorble.", after=0.3)
        await j.until(lambda: "call Quarbel." in heard(j))
    assert path.read_text().startswith("# the lab\n- term: Zonar\n")
