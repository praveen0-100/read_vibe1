"""Pictures, tables and equations survive an import, in reading order, and do not leak markup into search, study or narration."""
import io
import uuid
import zipfile

import pytest
from PIL import Image, ImageDraw

from app.services import assets, blocks, extraction, mathtext

PROSE = "The river carries water from the hills to the sea, and every town beside it depends on that slow and steady work. " * 4


def picture(color="navy", size=(320, 200)) -> bytes:
    img = Image.new("RGB", size, "white")
    ImageDraw.Draw(img).ellipse((2, 2, size[0] - 3, size[1] - 3), fill=color)
    out = io.BytesIO()
    img.save(out, "PNG")
    return out.getvalue()


def read(name: str, data: bytes):
    stored = {}
    sink = assets.AssetSink(lambda i, *rest: stored.__setitem__(i, rest))
    doc = extraction.extract(name, data, sink)
    paras = [p for c in doc.chapters for p in c.content.split("\n\n")]
    return paras, [blocks.kind(p) for p in paras], stored


def docx_file() -> bytes:
    import docx
    from docx.oxml import parse_xml

    m = 'xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math"'
    d = docx.Document()
    d.add_paragraph(PROSE)
    t = d.add_table(rows=2, cols=3)
    for i, words in enumerate(["Town", "People", "Bridges", "Salem", "900", "3 | 4"]):
        t.cell(i // 3, i % 3).text = words
    d.add_paragraph("After the table.")
    d.add_picture(io.BytesIO(picture()))
    d.add_paragraph()._p.append(parse_xml(f"<m:oMathPara {m}><m:oMath><m:f><m:num><m:r><m:t>a</m:t></m:r></m:num><m:den><m:r><m:t>b</m:t></m:r></m:den></m:f></m:oMath></m:oMathPara>"))
    p = d.add_paragraph("Area is ")
    p._p.append(parse_xml(f"<m:oMath {m}><m:sSup><m:e><m:r><m:t>r</m:t></m:r></m:e><m:sup><m:r><m:t>2</m:t></m:r></m:sup></m:sSup></m:oMath>"))
    out = io.BytesIO()
    d.save(out)
    return out.getvalue()


def epub_file() -> bytes:
    page = f"""<html xmlns="http://www.w3.org/1999/xhtml"><head><title>x</title></head><body><h1>Rivers</h1><p>{PROSE}</p>
      <p><img src="../img/my%20map.png" alt="A map of the river"/></p><p>After the map.</p><img src="../img/my%20map.png"/>
      <table><tr><th colspan="2">Length</th><th>Name</th></tr><tr><td><p>10</p><p>km</p></td><td>long</td><td>Vaigai</td></tr></table>
      <math xmlns="http://www.w3.org/1998/Math/MathML" display="block"><mfrac><mi>x</mi><msqrt><mn>2</mn></msqrt></mfrac></math>
      <p>So <math><msup><mi>x</mi><mn>2</mn></msup></math> grows.</p><p>{PROSE}</p></body></html>"""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("mimetype", "application/epub+zip")
        z.writestr("META-INF/container.xml", '<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles><rootfile full-path="OEBPS/c.opf"/></rootfiles></container>')
        z.writestr("OEBPS/c.opf", '<package xmlns="http://www.idpf.org/2007/opf"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>Rivers</dc:title></metadata>'
                   '<manifest><item id="a" href="text/a.xhtml" media-type="application/xhtml+xml"/></manifest><spine><itemref idref="a"/></spine></package>')
        z.writestr("OEBPS/text/a.xhtml", page)
        z.writestr("OEBPS/img/my map.png", picture())
    return out.getvalue()


def pdf_file() -> bytes:
    from fpdf import FPDF

    pdf = FPDF()
    pdf.set_font("helvetica", size=11)
    pdf.add_page()
    pdf.multi_cell(0, 6, PROSE)
    pdf.ln(4)
    with pdf.table() as t:
        for r in (("Town", "People"), ("Salem", "900"), ("Erode", "500")):
            row = t.row()
            for c in r:
                row.cell(c)
    pdf.ln(4)
    pdf.multi_cell(0, 6, "Below the table comes a drawing of the river.")
    pdf.image(io.BytesIO(picture()), w=80)
    pdf.ln(4)
    pdf.multi_cell(0, 6, "Words printed under the drawing. " + PROSE)
    return bytes(pdf.output())


def at(paras, words):
    return next(i for i, p in enumerate(paras) if words in p)


def test_word_keeps_order_tables_pictures_and_equations():
    paras, kinds, stored = read("a.docx", docx_file())
    table = kinds.index("table")
    assert blocks.table_rows(paras[table]) == [["Town", "People", "Bridges"], ["Salem", "900", "3 | 4"]]
    assert table < at(paras, "After the table") < kinds.index("image") < kinds.index("equation")
    assert paras[kinds.index("equation")] == r"$$ \frac{a}{b} $$"
    assert "Area is r²" in paras and len(stored) == 1


def test_epub_keeps_order_and_shows_a_repeated_picture_once():
    paras, kinds, stored = read("a.epub", epub_file())
    assert kinds.count("image") == 1 and len(stored) == 1
    assert "A map of the river" in paras[kinds.index("image")]
    assert kinds.index("image") < at(paras, "After the map") < kinds.index("table") < kinds.index("equation")
    assert blocks.table_rows(paras[kinds.index("table")]) == [["Length", "", "Name"], ["10 km", "long", "Vaigai"]]
    assert paras[kinds.index("equation")] == r"$$ \frac{x}{\sqrt{2}} $$"
    assert "So x² grows." in paras


def test_pdf_tables_and_pictures_sit_where_they_are_printed():
    paras, kinds, stored = read("a.pdf", pdf_file())
    assert blocks.table_rows(paras[kinds.index("table")]) == [["Town", "People"], ["Salem", "900"], ["Erode", "500"]]
    assert kinds.index("table") < at(paras, "Below the table") < kinds.index("image") < at(paras, "Words printed under")
    assert sum("Salem" in p for p in paras) == 1 and len(stored) == 1


def test_markdown_html_and_latex():
    paras, kinds, _ = read("a.md", f"{PROSE}\nTowns:\nTown | People\n--- | ---\nSalem | 900\n\nThen $$E = mc^2$$ follows.".encode())
    assert blocks.table_rows(paras[kinds.index("table")]) == [["Town", "People"], ["Salem", "900"]]
    assert "$$ E = mc^2 $$" in paras
    paras, kinds, _ = read("a.html", f"<p>{PROSE}</p><table><tr><td><h2>Layout</h2><p>{PROSE}</p></td><td><p>{PROSE}</p></td></tr></table>".encode())
    assert "table" not in kinds  # a table that only lays out the page stays ordinary text
    paras, kinds, _ = read("a.tex", (PROSE + r" \begin{align} a &= b \\ c &= d \label{x} \end{align} done.").encode())
    assert paras[kinds.index("equation")] == r"$$ \begin{aligned} a &= b \\ c &= d \end{aligned} $$"


@pytest.mark.parametrize("data", [b"", b"not a picture", b"\x89PNG\r\n\x1a\nbroken", picture(size=(16, 16)), picture(size=(900, 42))])
def test_unusable_pictures_are_left_out(data):
    assert assets.AssetSink(lambda *a: pytest.fail("stored")).add(data) is None


def test_large_pictures_shrink_and_a_book_has_a_limit(monkeypatch):
    kept = []
    sink = assets.AssetSink(lambda *a: kept.append(a))
    assert sink.add(picture(size=(3000, 1500))) and max(kept[0][2:4]) == assets.MAX_SIDE
    monkeypatch.setattr(assets, "MAX_COUNT", 1)
    assert sink.add(picture("red")) is None and sink.skipped == 1


def test_readable_math():
    assert mathtext.readable(r"\frac{a+b}{2}") == "(a+b)/2"
    assert mathtext.readable(r"x_{1}^{2} + \sqrt{y}") == "x₁² + √y"


def test_a_book_with_blocks_across_the_app(client, auth):
    r = client.post("/api/documents/upload", headers=auth, files={"file": ("rivers.epub", epub_file(), "application/epub+zip")})
    assert r.status_code in (200, 201, 202), r.text
    doc = next(d for d in client.get("/api/documents", headers=auth).json() if d["title"] == "Rivers")
    url = f"/api/documents/{doc['id']}"
    assert "asset:" not in doc["description"]
    asset = client.get(f"{url}/package", headers=auth).json()["assets"][0]
    got = client.get(f"{url}/assets/{asset['id']}", headers=auth)
    assert got.status_code == 200 and got.headers["content-type"] == "image/webp" and "default-src 'none'" in got.headers["content-security-policy"]
    assert Image.open(io.BytesIO(got.content)).size == (asset["width"], asset["height"])

    other = client.post("/api/auth/register", json={"name": "O", "email": f"o{uuid.uuid4().hex[:6]}@example.com", "password": "Str0ng-pass-phrase!"}).json()["access_token"]
    assert client.get(f"{url}/assets/{asset['id']}", headers={"Authorization": f"Bearer {other}"}).status_code == 404
    assert client.get(f"{url}/assets/{asset['id']}").status_code == 401

    hits = client.get(f"{url}/search", params={"q": "Vaigai"}, headers=auth).json()["matches"]
    assert len(hits) == 1 and "|" not in hits[0]["before"]
    assert client.get(f"{url}/search", params={"q": "asset"}, headers=auth).json()["total"] == 0
    assert client.delete(url, headers=auth).status_code in (200, 204)
    from app.database import SessionLocal
    from app.models import DocumentAsset

    with SessionLocal() as db:
        assert db.get(DocumentAsset, asset["id"]) is None
