from jarvis.reflector.reply_blocks import ReplyBlocks


def test_a_reply_path_line_carries_a_summary_and_a_quote():
    reply = (
        '=== skills/a-b/SKILL.md summary: a-b: new entry instructed: "change a b"\nbody\n'
        "=== skills/c/SKILL.md summary: c: update\nbody\n"
    )
    _, quotes, summaries = ReplyBlocks.parse(reply)
    assert quotes == {"skills/a-b/SKILL.md": "change a b"}
    assert summaries == {"skills/a-b/SKILL.md": "a-b: new entry", "skills/c/SKILL.md": "c: update"}
