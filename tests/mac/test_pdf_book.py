from pathlib import Path

import pytest
import Quartz

from jarvis.mac.books.pdf_book import PdfBook


def write_pdf(path: Path, pages: list[str]):
    """Writes a PDF with one line of Helvetica text on each page."""
    count = len(pages)
    kids = " ".join(f"{3 + 2 * i} 0 R" for i in range(count))
    font = 3 + 2 * count
    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        f"<< /Type /Pages /Kids [{kids}] /Count {count} >>",
    ]
    for i, words in enumerate(pages):
        stream = f"BT /F1 12 Tf 72 720 Td ({words}) Tj ET"
        objects.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {4 + 2 * i} 0 R "
            f"/Resources << /Font << /F1 {font} 0 R >> >> >>"
        )
        objects.append(f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream")
    objects.append("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    body = b"%PDF-1.4\n"
    offsets = []
    for number, content in enumerate(objects, start=1):
        offsets.append(len(body))
        body += f"{number} 0 obj\n{content}\nendobj\n".encode()
    table = len(body)
    body += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    body += "".join(f"{offset:010d} 00000 n \n" for offset in offsets).encode()
    body += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n".encode()
    body += f"startxref\n{table}\n%%EOF\n".encode()
    path.write_bytes(body)


def test_pages_return_their_text_under_page_lines(tmp_path: Path):
    path = tmp_path / "Book.pdf"
    write_pdf(path, ["First page words", "Second page words"])
    book = PdfBook(path, Quartz)
    assert book.contents() == (2, [])
    assert book.pages(2, 9) == "[page 2]\nSecond page words"
    with pytest.raises(ValueError, match="1 to 2"):
        book.pages(3, 3)
