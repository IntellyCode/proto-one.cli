from jarvis.brain.exchange import Exchange
from jarvis.brain.said_line import SaidLine
from tests.turns.fakes import RecordingBus

SAID = "[Said aloud]: "


def said(text: str = "The paper is from 2021.") -> tuple[Exchange, list[str], SaidLine]:
    exchange = Exchange(RecordingBus(), always=True)
    line = f"{SAID}{text}"
    exchange.said.append(line)
    lines = ["[Person: Denis]: How old is it?", line]
    return exchange, lines, SaidLine(exchange, 0, 1, line)


def test_set_heard_replaces_the_line_in_the_exchange_and_the_lines():
    exchange, lines, line = said()
    line.set_heard("The paper is", lines)
    assert exchange.said == [f"{SAID}The paper is"]
    assert lines == ["[Person: Denis]: How old is it?", f"{SAID}The paper is"]


def test_set_heard_without_words_removes_the_line_from_both():
    exchange, lines, line = said()
    line.set_heard("  ", lines)
    assert exchange.said == []
    assert lines == ["[Person: Denis]: How old is it?"]


def test_set_heard_leaves_a_moved_line_in_the_lines():
    exchange, lines, line = said()
    lines[1] = "[Task]: finished."
    line.set_heard("The paper is", lines)
    assert exchange.said == [f"{SAID}The paper is"]
    assert lines == ["[Person: Denis]: How old is it?", "[Task]: finished."]


def test_set_heard_leaves_lines_shorter_than_its_position():
    exchange, lines, line = said()
    del lines[1]
    line.set_heard("", lines)
    assert exchange.said == []
    assert lines == ["[Person: Denis]: How old is it?"]


def test_a_cut_query_that_said_nothing_changes_nothing():
    exchange, lines, _ = said()
    SaidLine(exchange, None, None, None).set_heard("The paper is", lines)
    assert exchange.said == [f"{SAID}The paper is from 2021."]
    assert lines == ["[Person: Denis]: How old is it?", f"{SAID}The paper is from 2021."]
