import io
import zipfile

import pytest

from microviva import reading
from microviva.reading import Unreadable, read


def texts(name, data):
    return [(p.where, p.text) for p in read(name, data)]


def test_markdown_keeps_the_heading_and_joins_wrapped_lines():
    got = texts("a.md", b"# Costs\n\nIt costs\nfour pounds.\n\n## Risks\n\n- One\n- Two\n")
    assert got == [
        ("under “Costs”", "Costs\nIt costs four pounds."),
        ("under “Risks”", "Risks\n- One\n- Two"),
    ]


def test_a_table_row_carries_its_headings():
    [(where, text)] = texts("a.csv", b"Week,Hours\nWeek 1,8.9\nWeek 2,7.6\n")
    assert where == "rows 2 to 3"
    assert text == "Week: Week 1; Hours: 8.9\nWeek: Week 2; Hours: 7.6"


def test_word():
    from docx import Document

    d = Document()
    d.add_heading("Results", 1)
    d.add_paragraph("Sales rose by 4%.")
    t = d.add_table(2, 2)
    for cell, v in zip(
        [*t.rows[0].cells, *t.rows[1].cells], ["Region", "Sales", "North", "12"], strict=True
    ):
        cell.text = v
    out = io.BytesIO()
    d.save(out)
    got = texts("a.docx", out.getvalue())
    assert ("under “Results”", "Results\nSales rose by 4%.") in got
    assert ("under “Results”, in a table", "Region: North; Sales: 12") in got


def test_powerpoint_reads_slides_charts_and_notes():
    from pptx import Presentation
    from pptx.chart.data import CategoryChartData
    from pptx.enum.chart import XL_CHART_TYPE
    from pptx.util import Inches

    p = Presentation()
    s = p.slides.add_slide(p.slide_layouts[5])
    s.shapes.title.text = "Growth doubled"
    data = CategoryChartData()
    data.categories = ["2024", "2025"]
    data.add_series("Revenue", (1.5, 3))
    box = (Inches(1), Inches(1), Inches(4), Inches(3))
    s.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, *box, data)
    s.notes_slide.notes_text_frame.text = "Mention the one-off order."
    out = io.BytesIO()
    p.save(out)
    got = dict(texts("a.pptx", out.getvalue()))
    assert "Growth doubled" in got["slide 1"]
    assert "Chart, Revenue: 2024: 1.5; 2025: 3" in got["slide 1"]
    assert got["slide 1, in the notes"] == "Mention the one-off order."


def test_excel_reads_percentages_as_shown():
    from openpyxl import Workbook

    b = Workbook()
    b.active.title = "Sales"
    b.active.append(["Region", "Share"])
    b.active.append(["North", 0.31])
    b.active["B2"].number_format = "0%"
    out = io.BytesIO()
    b.save(out)
    assert texts("a.xlsx", out.getvalue()) == [("Sales, rows 2 to 2", "Region: North; Share: 31%")]


def pdf(text: str) -> bytes:
    """The smallest PDF with one line of text."""
    stream = f"BT /F1 12 Tf 72 700 Td ({text}) Tj ET".encode()
    objects = [
        b"<</Type/Catalog/Pages 2 0 R>>",
        b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
        b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Contents 4 0 R"
        b"/Resources<</Font<</F1 5 0 R>>>>>>",
        b"<</Length %d>>stream\n%s\nendstream" % (len(stream), stream),
        b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>",
    ]
    out, at = b"%PDF-1.4\n", []
    for n, o in enumerate(objects, 1):
        at.append(len(out))
        out += b"%d 0 obj%s\nendobj\n" % (n, o)
    start = len(out)
    out += b"xref\n0 6\n0000000000 65535 f \n" + b"".join(b"%010d 00000 n \n" % a for a in at)
    return out + b"trailer<</Size 6/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF" % start


def test_pdf():
    assert texts("a.pdf", pdf("The pilot cut waiting by 38%.")) == [
        ("page 1", "The pilot cut waiting by 38%.")
    ]


def test_long_text_is_split_between_sentences():
    long = "This sentence is here to fill space. " * 60
    got = read("a.txt", long.encode())
    assert len(got) > 2
    assert all(len(p.text) <= reading.MAX_CHARS and p.text.endswith(".") for p in got)


def test_text_with_no_sentence_ends_still_fits():
    assert all(len(p.text) <= reading.MAX_CHARS for p in read("a.txt", b"word " * 2000))
    assert all(len(p.text) <= reading.MAX_CHARS for p in read("a.txt", b"x" * 5000))


@pytest.mark.parametrize(
    ("name", "data", "says"),
    [
        ("a.exe", b"MZ", "not supported"),
        ("a", b"hello", "not supported"),
        ("a.pdf", b"not a pdf", "could not be opened"),
        ("a.docx", b"PK\x03\x04broken", "could not be opened"),
        ("a.pdf", pdf(""), "looks like a scan"),
        ("a.txt", b"  \n ", "no text"),
        ("a.txt", b"\x00\x81\x00\x82", "not look like a text file"),
    ],
)
def test_a_bad_file_gets_a_plain_explanation(name, data, says):
    with pytest.raises(Unreadable, match=says):
        read(name, data)


def test_a_file_that_unpacks_to_something_huge_is_refused(monkeypatch):
    monkeypatch.setattr(reading, "MAX_UNPACKED", 1000)
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("word/document.xml", "0" * 5000)
    with pytest.raises(Unreadable, match="too large"):
        read("a.docx", out.getvalue())


def test_a_path_in_the_name_is_dropped():
    assert read("../../etc/notes.txt", b"Some words here.")[0].file == "notes.txt"
