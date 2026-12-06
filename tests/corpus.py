"""Builds a small Polish and English fixture corpus on disk (MOD-02.3 starter set)."""

from __future__ import annotations

from email.message import EmailMessage
from pathlib import Path

import docx


def _pdf_escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def make_pdf(path: Path, pages: list[list[str]], title: str | None = None) -> None:
    """Minimal text PDF with Helvetica (WinAnsi), one content stream per page. Empty pages
    produce a PDF without a text layer, like a scan."""
    objs: list[bytes] = []
    n_pages = len(pages)
    page_ids = [3 + i * 2 for i in range(n_pages)]
    font_id = 3 + n_pages * 2
    info_id = font_id + 1
    objs.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    kids = " ".join(f"{pid} 0 R" for pid in page_ids)
    objs.append(f"<< /Type /Pages /Kids [{kids}] /Count {n_pages} >>".encode())
    for i, lines in enumerate(pages):
        content_id = page_ids[i] + 1
        objs.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents {content_id} 0 R "
            f"/Resources << /Font << /F1 {font_id} 0 R >> >> >>".encode()
        )
        ops = ["BT", "/F1 11 Tf", "14 TL", "50 800 Td"]
        for line in lines:
            ops.append(f"({_pdf_escape(line)}) Tj T*")
        ops.append("ET")
        stream = "\n".join(ops).encode("cp1252")
        objs.append(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")
    objs.append(
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"
    )
    if title:
        info = (
            f"<< /Title ({_pdf_escape(title)}) /Author (Jan Kowalski) "
            "/CreationDate (D:20070312090000Z) >>"
        )
        objs.append(info.encode("cp1252"))
    else:
        objs.append(b"<< >>")
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, obj in enumerate(objs, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n".encode() + obj + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    for off in offsets:
        out += f"{off:010d} 00000 n \n".encode()
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R /Info {info_id} 0 R >>\n".encode()
    out += f"startxref\n{xref}\n%%EOF\n".encode()
    path.write_bytes(bytes(out))


def make_docx(
    path: Path,
    paragraphs: list[str],
    author: str = "",
    title: str = "",
    table: list[list[str]] | None = None,
) -> None:
    d = docx.Document()
    for p in paragraphs:
        d.add_paragraph(p)
    if table:
        t = d.add_table(rows=len(table), cols=len(table[0]))
        for r, row in enumerate(table):
            for col, value in enumerate(row):
                t.cell(r, col).text = value
    d.core_properties.author = author
    d.core_properties.title = title
    d.save(str(path))


def make_eml(
    path: Path,
    sender: str,
    to: str,
    subject: str,
    date: str,
    body: str,
    html: bool = False,
    attachment: str | None = None,
) -> None:
    m = EmailMessage()
    m["From"], m["To"], m["Subject"], m["Date"] = sender, to, subject, date
    if html:
        m.set_content(f"<html><body><p>{body}</p></body></html>", subtype="html")
    else:
        m.set_content(body)
    if attachment:
        m.add_attachment(b"%PDF-1.4", maintype="application", subtype="pdf", filename=attachment)
    path.write_bytes(bytes(m))


def build(root: Path, salt: str = "") -> dict[str, Path]:
    """Return the important paths by name. `salt` makes every file's content unique per corpus."""
    files: dict[str, Path] = {}

    def p(rel: str) -> Path:
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        files[rel] = path
        return path

    make_docx(
        p("Klienci/Acme Sp. z o.o./2007/umowa_najmu.docx"),
        [
            "UMOWA NAJMU LOKALU UŻYTKOWEGO",
            "zawarta w Warszawie dnia 12 marca 2007 r. pomiędzy Acme Sp. z o.o. a Janem Nowakiem.",
            "§1. Wynajmujący oddaje Najemcy do używania lokal przy ul. Marszałkowskiej 10.",
            "§2. Czynsz najmu wynosi 4 500 zł miesięcznie i jest płatny do 10. dnia miesiąca.",
            f"Egzemplarz {salt}",
        ],
        author="Anna Zielińska",
        title="Umowa najmu - Acme",
        table=[["Strona", "Nazwa"], ["Wynajmujący", "Acme Sp. z o.o."], ["Najemca", "Jan Nowak"]],
    )
    make_docx(
        p("Klienci/Acme Sp. z o.o./2008/aneks.docx"),
        [
            "Aneks nr 1 do umowy najmu z dnia 12 marca 2007 r.",
            "Strony zgodnie postanawiają podwyższyć czynsz do kwoty 5 000 zł.",
            f"Egzemplarz {salt}",
        ],
    )
    make_pdf(
        p("Klienci/Beta SA/2009/faktura_123.pdf"),
        [
            [
                "Faktura VAT nr FV/123/2009",
                "Data wystawienia: 15.06.2009",
                "Sprzedawca: Kancelaria Prawna",
                "Nabywca: Beta SA, ul. Prosta 1, Krakow",
                "Usluga: doradztwo prawne w sprawie sporu z kontrahentem",
                "Kwota do zaplaty: 12 300,00 PLN",
                f"Egzemplarz {salt}",
            ],
            ["Strona druga faktury: warunki platnosci 14 dni."],
        ],
        title="Faktura FV/123/2009",
    )
    make_pdf(
        p("Clients/Gamma Ltd/2015/claim.pdf"),
        [
            [
                "IN THE HIGH COURT OF JUSTICE",
                "Case No. HC 12/2015",
                "Statement of claim filed on March 3, 2015 by Gamma Ltd against Delta plc",
                "The claimant seeks damages for breach of the supply agreement.",
                f"Copy {salt}",
            ]
        ],
    )
    make_pdf(p("Scans/skan_001.pdf"), [[], []])  # no text layer
    make_eml(
        p("Poczta/2011/wezwanie.eml"),
        "Piotr Lis <piotr.lis@kancelaria.pl>",
        "biuro@acme.pl",
        "Wezwanie do zapłaty - Acme",
        "Tue, 15 Mar 2011 10:00:00 +0100",
        "Szanowni Państwo,\n\nwzywamy do zapłaty kwoty 4 500 zł tytułem zaległego czynszu "
        f"najmu lokalu przy ul. Marszałkowskiej 10.\n\nZ poważaniem\nPiotr Lis {salt}",
        attachment="wezwanie.pdf",
    )
    make_eml(
        p("Mail/2016/settlement.eml"),
        "John Smith <john@gamma.co.uk>",
        "lawyer@firm.pl",
        "Settlement proposal",
        "Mon, 04 Apr 2016 09:30:00 +0000",
        f"Dear Sir, we propose to settle the claim against Delta plc for GBP 50,000. {salt}",
        html=True,
    )
    dup = p("Kopie/umowa_najmu_kopia.docx")
    dup.write_bytes(files["Klienci/Acme Sp. z o.o./2007/umowa_najmu.docx"].read_bytes())
    p("Stare/pismo.doc").write_bytes(b"\xd0\xcf\x11\xe0legacy word")
    p(".hidden/ignore.docx").write_bytes(b"x")
    p("Klienci/~$umowa.docx").write_bytes(b"lock file")
    return files
