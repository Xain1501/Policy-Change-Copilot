"""Build docs/REPORT.docx (and optionally docs/REPORT.pdf) from docs/REPORT.md.

Usage (needs python-docx: pip install -r requirements-docs.txt):
    python scripts/build_report.py            # REPORT.docx
    python scripts/build_report.py --pdf      # also REPORT.pdf via LibreOffice (soffice)

Handles the subset of Markdown used in REPORT.md: the HTML title block (logo, title, subtitle, details),
headings, paragraphs, bullet/numbered lists, tables, block quotes and **bold** / *italic* / `code`.
"""
from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
from pathlib import Path

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
SRC, OUT = DOCS / "REPORT.md", DOCS / "REPORT.docx"
LOGO_WIDTH = Inches(1.3)
FONT, CODE_FONT = "Calibri", "Consolas"
ACCENT = RGBColor(0x1F, 0x3A, 0x5F)
INLINE_RE = re.compile(r"(\*\*[^*]+\*\*|`[^`]+`|\*[^*\s][^*]*\*)")


def add_inline(par, text: str, size: Pt | None = None, base_bold: bool = False) -> None:
    """Add text with **bold**, *italic* and `code` spans to a paragraph."""
    for part in INLINE_RE.split(text):
        if not part:
            continue
        if part.startswith("**") and part.endswith("**"):
            run = par.add_run(part[2:-2])
            run.bold = True
        elif part.startswith("`") and part.endswith("`"):
            run = par.add_run(part[1:-1])
            run.font.name = CODE_FONT
            run.font.size = Pt(9.5)
        elif part.startswith("*") and part.endswith("*") and len(part) > 2:
            run = par.add_run(part[1:-1])
            run.italic = True
        else:
            run = par.add_run(part)
        if base_bold:
            run.bold = True
        if size is not None and not part.startswith("`"):
            run.font.size = size


def add_page_number_footer(section) -> None:
    par = section.footer.paragraphs[0]
    par.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = par.add_run()
    for tag, text in (("begin", None), (None, "PAGE"), ("end", None)):
        if tag:
            el = OxmlElement("w:fldChar")
            el.set(qn("w:fldCharType"), tag)
        else:
            el = OxmlElement("w:instrText")
            el.set(qn("xml:space"), "preserve")
            el.text = text
        run._r.append(el)
    run.font.size = Pt(9)


def set_styles(doc: Document) -> None:
    normal = doc.styles["Normal"]
    normal.font.name = FONT
    normal.font.size = Pt(11)
    normal.paragraph_format.space_after = Pt(6)
    normal.paragraph_format.line_spacing = 1.1
    for level, size in ((1, 16), (2, 13.5), (3, 12)):
        st = doc.styles[f"Heading {level}"]
        st.font.name = FONT
        st.font.size = Pt(size)
        st.font.bold = True
        st.font.color.rgb = ACCENT
        st.paragraph_format.space_before = Pt(14 if level == 1 else 10)
        st.paragraph_format.space_after = Pt(6)
        st.paragraph_format.keep_with_next = True


def title_page(doc: Document, block: str) -> None:
    """Render the HTML title block at the top of REPORT.md."""
    logo = re.search(r'<img src="([^"]+)"', block)
    title = re.search(r"<h1[^>]*>(.*?)</h1>", block, re.S)
    subtitle = re.search(r"<em>(.*?)</em>", block, re.S)
    details = re.findall(r"<b>(.*?)</b>\s*(.*?)(?:<br>|\n</p>|$)", block)

    if logo:
        par = doc.add_paragraph()
        par.alignment = WD_ALIGN_PARAGRAPH.CENTER
        par.paragraph_format.space_before = Pt(0)
        par.add_run().add_picture(str(DOCS / logo.group(1)), width=LOGO_WIDTH)
    par = doc.add_paragraph()
    par.alignment = WD_ALIGN_PARAGRAPH.CENTER
    par.paragraph_format.space_before = Pt(60)
    run = par.add_run(title.group(1).strip() if title else "Report")
    run.bold, run.font.size, run.font.color.rgb = True, Pt(28), ACCENT
    if subtitle:
        par = doc.add_paragraph()
        par.alignment = WD_ALIGN_PARAGRAPH.CENTER
        run = par.add_run(subtitle.group(1).strip())
        run.italic, run.font.size = True, Pt(14)
    par = doc.add_paragraph()
    par.paragraph_format.space_before = Pt(70)
    for label, value in details:
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.space_after = Pt(4)
        r = p.add_run(label.strip() + " ")
        r.bold, r.font.size = True, Pt(12)
        r = p.add_run(value.strip())
        r.font.size = Pt(12)
    doc.add_paragraph().add_run().add_break(WD_BREAK.PAGE)


def add_table(doc: Document, lines: list[str]) -> None:
    rows = [[c.strip() for c in ln.strip().strip("|").split("|")] for ln in lines]
    rows = [r for r in rows if not all(re.fullmatch(r":?-{3,}:?", c) for c in r)]
    ncols = max(len(r) for r in rows)
    table = doc.add_table(rows=len(rows), cols=ncols)
    table.style = "Table Grid"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.autofit = False
    # column widths proportional to content; every column at least as wide as its longest word
    plain = [[re.sub(r"[*`]", "", r[j]) if j < len(r) else "" for j in range(ncols)] for r in rows]
    longest_word = [max((len(w) for row in plain for w in row[j].split()), default=4) for j in range(ncols)]
    content = [min(max(len(row[j]) for row in plain), 60) for j in range(ncols)]
    char_in, pad_in, total_in = 0.085, 0.22, 6.27                 # ~9.5 pt bold char width + cell padding
    min_in = [lw * char_in + pad_in for lw in longest_word]       # no word may break across lines
    spare = max(total_in - sum(min_in), 0)
    extra = [spare * c / sum(content) for c in content]
    widths = [Inches(m + e) for m, e in zip(min_in, extra)]
    for j, col in enumerate(table.columns):          # grid widths (LibreOffice/Word read these)
        col.width = widths[j]
    for row in table.rows:                            # never split one table row across two pages
        row._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
    for i, r in enumerate(rows):
        for j in range(ncols):
            cell = table.cell(i, j)
            cell.width = widths[j]
            cell.paragraphs[0].paragraph_format.space_after = Pt(0)
            add_inline(cell.paragraphs[0], r[j] if j < len(r) else "", size=Pt(9.5), base_bold=(i == 0))
            if i == 0:
                shd = OxmlElement("w:shd")
                shd.set(qn("w:val"), "clear")
                shd.set(qn("w:color"), "auto")
                shd.set(qn("w:fill"), "DCE6F0")
                cell._tc.get_or_add_tcPr().append(shd)
    doc.add_paragraph().paragraph_format.space_after = Pt(2)


def build() -> Path:
    text = SRC.read_text(encoding="utf-8")
    m = re.match(r"(.*?)\n---\n", text, re.S)
    head, body = (m.group(1), text[m.end():]) if m and "<h1" in m.group(1) else ("", text)

    doc = Document()
    sec = doc.sections[0]
    sec.page_width, sec.page_height = Inches(8.27), Inches(11.69)        # A4
    for side in ("left_margin", "right_margin", "top_margin", "bottom_margin"):
        setattr(sec, side, Inches(1))
    sec.top_margin = Inches(0.6)                                          # logo sits at the very top
    set_styles(doc)
    if head:
        title_page(doc, head)
    add_page_number_footer(sec)

    lines = body.splitlines()
    i, para = 0, []

    def flush():
        if para:
            add_inline(doc.add_paragraph(), " ".join(s.strip() for s in para))
            para.clear()

    while i < len(lines):
        ln = lines[i]
        s = ln.strip()
        if not s:
            flush()
        elif s.startswith("#"):
            flush()
            level = len(s) - len(s.lstrip("#"))
            doc.add_heading(s.lstrip("#").strip(), level=min(level, 3))
        elif s.startswith("|"):
            flush()
            block = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                block.append(lines[i])
                i += 1
            add_table(doc, block)
            continue
        elif s.startswith(">"):
            flush()
            quote = []
            while i < len(lines) and lines[i].strip().startswith(">"):
                quote.append(lines[i].strip().lstrip(">").strip())
                i += 1
            p = doc.add_paragraph()
            p.paragraph_format.left_indent = Inches(0.3)
            add_inline(p, " ".join(quote), size=Pt(10))
            for r in p.runs:
                r.italic = True
            continue
        elif re.match(r"^(\s*)[-*] ", ln) or re.match(r"^\s*\d+\. ", ln):
            flush()
            numbered = bool(re.match(r"^\s*\d+\. ", ln))
            indent = len(ln) - len(ln.lstrip())
            item = re.sub(r"^\s*(?:[-*]|\d+\.) ", "", ln)
            while i + 1 < len(lines) and lines[i + 1].startswith(" " * (indent + 2)) and lines[i + 1].strip() \
                    and not re.match(r"^\s*(?:[-*]|\d+\.) ", lines[i + 1]):
                i += 1
                item += " " + lines[i].strip()
            style = "List Number" if numbered else ("List Bullet 2" if indent >= 2 else "List Bullet")
            p = doc.add_paragraph(style=style)
            p.paragraph_format.space_after = Pt(3)
            add_inline(p, item)
        elif s == "---":
            flush()
        else:
            para.append(ln)
        i += 1
    flush()
    doc.save(OUT)
    return OUT


def to_pdf(docx_path: Path) -> Path:
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    if not soffice:
        sys.exit("LibreOffice (soffice) not found: install it or export the PDF from Word.")
    subprocess.run([soffice, "--headless", "--convert-to", "pdf", "--outdir", str(docx_path.parent), str(docx_path)],
                   check=True, capture_output=True)
    return docx_path.with_suffix(".pdf")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--pdf", action="store_true", help="also export REPORT.pdf with LibreOffice")
    args = ap.parse_args()
    out = build()
    print("wrote", out.relative_to(ROOT))
    if args.pdf:
        print("wrote", to_pdf(out).relative_to(ROOT))
