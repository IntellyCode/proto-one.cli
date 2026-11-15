from pathlib import Path

import pytest

from jarvis.show.show_folder import ShowFolder


def show_folder(root: Path, max_bytes: int = 1_000_000) -> ShowFolder:
    return ShowFolder(root, max_bytes)


def test_write_svg_makes_the_drawing_and_its_viewer(tmp_path: Path):
    folder = show_folder(tmp_path)
    source, page, kind = folder.write("K-1", "svg", "<svg/>")
    assert source == tmp_path / "K-1" / "drawing.svg"
    assert source.read_text() == "<svg/>"
    assert page == tmp_path / "K-1" / "view.html"
    assert 'src="drawing.svg"' in page.read_text()
    assert kind == "picture"


def test_write_html_loads_the_page_itself(tmp_path: Path):
    folder = show_folder(tmp_path)
    source, page, kind = folder.write("K-1", "html", "<!doctype html><p>hi</p>")
    assert source == tmp_path / "K-1" / "page.html"
    assert page == source
    assert kind == "web"


def test_write_stl_loads_a_model(tmp_path: Path):
    folder = show_folder(tmp_path)
    source, page, kind = folder.write("K-1", "stl", "solid t\nendsolid t\n")
    assert source == tmp_path / "K-1" / "model.stl"
    assert page == source
    assert kind == "model"


def test_a_second_write_leaves_only_the_new_files(tmp_path: Path):
    folder = show_folder(tmp_path)
    folder.write("K-1", "svg", "<svg/>")
    folder.write("K-1", "html", "<!doctype html><p>hi</p>")
    assert sorted(path.name for path in folder.folder("K-1").iterdir()) == ["page.html"]


def test_copy_of_a_pdf_loads_it_itself(tmp_path: Path):
    pdf = tmp_path / "plan.pdf"
    pdf.write_bytes(b"%PDF-1.4")
    folder = show_folder(tmp_path)
    source, page, kind = folder.copy("K-1", pdf)
    assert source == tmp_path / "K-1" / "plan.pdf"
    assert page == source
    assert kind == "web"
    assert [path.name for path in folder.folder("K-1").iterdir()] == ["plan.pdf"]


def test_copy_of_a_png_writes_the_viewer(tmp_path: Path):
    png = tmp_path / "shot.png"
    png.write_bytes(b"\x89PNG")
    folder = show_folder(tmp_path)
    source, page, kind = folder.copy("K-1", png)
    assert source == tmp_path / "K-1" / "shot.png"
    assert page == tmp_path / "K-1" / "view.html"
    assert 'src="shot.png"' in page.read_text()
    assert kind == "picture"


def viewer_of(tmp_path: Path, name: str) -> str:
    source = tmp_path / "in"
    source.mkdir(exist_ok=True)
    picture = source / name
    picture.write_bytes(b"\x89PNG")
    _, page, _ = show_folder(tmp_path / "root").copy("K-1", picture)
    return page.read_text()


def test_a_file_name_with_a_quote_and_an_attribute_stays_inside_the_src_value(tmp_path: Path):
    view = viewer_of(tmp_path, 'x" onerror="fetch(1)" a=".png')
    assert view.endswith(
        '<img src="x%22%20onerror%3D%22fetch%281%29%22%20a%3D%22.png">'
    )
    assert view.count("<img") == 1
    assert 'onerror="' not in view


def test_copy_of_an_unknown_suffix_answers_the_suffix_line(tmp_path: Path):
    docx = tmp_path / "notes.docx"
    docx.write_bytes(b"PK")
    folder = show_folder(tmp_path)
    with pytest.raises(ValueError) as raised:
        folder.copy("K-1", docx)
    assert str(raised.value) == (
        "The panel shows .svg, .html, .htm, .png, .jpg, .jpeg, .gif, .pdf and .stl files; "
        "notes.docx is a .docx file."
    )


def test_content_above_max_bytes_answers_the_size_line(tmp_path: Path):
    folder = show_folder(tmp_path, max_bytes=10)
    with pytest.raises(ValueError) as raised:
        folder.write("K-1", "svg", "0123456789x")
    assert str(raised.value) == "drawing.svg is 0.0 MB; the panel takes up to 0 MB."


def test_copy_above_max_bytes_answers_the_size_line(tmp_path: Path):
    source = tmp_path / "drawing.svg"
    source.write_text("<svg/>01234")
    folder = show_folder(tmp_path, max_bytes=10)
    with pytest.raises(ValueError) as raised:
        folder.copy("K-1", source)
    assert str(raised.value) == "drawing.svg is 0.0 MB; the panel takes up to 0 MB."


def test_sweep_removes_every_task_outside_keep(tmp_path: Path):
    folder = show_folder(tmp_path)
    folder.write("K-1", "svg", "<svg/>")
    folder.write("K-2", "html", "<!doctype html>")
    folder.sweep({"K-2"})
    assert not folder.folder("K-1").exists()
    assert folder.folder("K-2").exists()


def test_settle_removes_the_files_before_the_latest_write(tmp_path: Path):
    folder = show_folder(tmp_path)
    folder.write("K-1", "svg", "<svg/>")
    folder.write("K-1", "html", "<!doctype html>")
    folder.settle("K-1")
    assert sorted(path.name for path in folder.folder("K-1").iterdir()) == ["page.html"]
    assert not (tmp_path / "K-1.previous").exists()


def test_restore_puts_back_the_files_before_the_latest_write(tmp_path: Path):
    folder = show_folder(tmp_path)
    folder.write("K-1", "svg", "<svg/>")
    folder.write("K-1", "html", "<!doctype html>")
    folder.restore("K-1")
    assert sorted(path.name for path in folder.folder("K-1").iterdir()) == [
        "drawing.svg",
        "view.html",
    ]
    assert not (tmp_path / "K-1.previous").exists()


def test_clear_removes_the_folder_and_its_earlier_files(tmp_path: Path):
    folder = show_folder(tmp_path)
    folder.write("K-1", "svg", "<svg/>")
    folder.write("K-1", "html", "<!doctype html>")
    folder.clear("K-1")
    assert not folder.folder("K-1").exists()
    assert not (tmp_path / "K-1.previous").exists()
