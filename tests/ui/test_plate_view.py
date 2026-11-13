from datetime import datetime

from jarvis.ui.palette import INK, INK_DIM, WARM
from jarvis.ui.plate_view import PlateView
from tests.contracts.samples import TS


def test_heading_appends_the_note_in_dim_ink():
    text = PlateView.heading("Title", "note")
    assert text.plain == "Title   note"
    assert INK_DIM in str(text.spans[0].style)


def test_heading_without_a_note_is_the_title_alone():
    text = PlateView.heading("Title")
    assert text.plain == "Title"
    assert text.spans == []


def test_table_colours_only_the_accent_column():
    table = PlateView.table(["a", "b"], [("1", "2"), ("3", "4")], accent=0, color=WARM)
    assert all(WARM in str(cell.style) for cell in table.columns[0].cells)
    assert all(
        INK in str(cell.style) and WARM not in str(cell.style)
        for cell in table.columns[1].cells
    )


def test_clock_reads_hours_and_minutes():
    assert PlateView.clock(TS) == datetime.fromtimestamp(TS).strftime("%H:%M")
