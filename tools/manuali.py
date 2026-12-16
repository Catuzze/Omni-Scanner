"""Generate both Word manuals from the Markdown chapters and Demo screenshots."""
from pathlib import Path
import re

from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Mm, Pt, RGBColor

root = Path(__file__).resolve().parents[1]
output = root / "build" / "manuali"
version = (root / "VERSION").read_text().strip()
teal, ink, muted = "006B65", "142E38", "455D69"


def label(p, text, size, color, bold=False):
    r = p.add_run(text)
    r.bold = bold
    r.font.size = Pt(size)
    r.font.color.rgb = RGBColor.from_string(color)


def generate(lang, title):
    doc = Document()
    doc.core_properties.author = "Catalin Dodu"
    doc.core_properties.title = f"Omni-Scanner {version} | {title}"
    page = doc.sections[0]
    page.page_width, page.page_height = Mm(210), Mm(297)
    page.top_margin, page.bottom_margin = Mm(22), Mm(21)
    page.left_margin = page.right_margin = Mm(20)
    normal = doc.styles["Normal"]
    normal.font.name = "Liberation Sans"
    normal.font.size = Pt(11)
    normal.font.color.rgb = RGBColor.from_string(ink)
    normal.paragraph_format.line_spacing = 1.14
    normal.paragraph_format.space_after = Pt(7)
    label(page.header.paragraphs[0], f"OMNI-SCANNER    /    {version}      •      {title.upper()}", 10, teal, True)
    foot = page.footer.paragraphs[0]
    label(foot, f"Catalin Dodu     /     GPL-3.0-only                       {lang.upper()}      •      ", 9, muted)
    field = OxmlElement("w:fldSimple")
    field.set(qn("w:instr"), "PAGE")
    foot._p.append(field)
    chapter = 0
    source = root / "docs" / f"manuale-{lang}.md"
    for line in source.read_text(encoding="utf-8").replace("{version}", version).splitlines():
        if line.startswith("# "):
            chapter += 1
            p = doc.add_heading(level=1)
            p.paragraph_format.page_break_before = chapter > 1
            p.paragraph_format.space_before = Pt(0)
            p.paragraph_format.space_after = Pt(12)
            label(p, f"{chapter:02}   ", 18, teal, True)
            label(p, line[2:], 22, ink, True)
        elif line.startswith("## "):
            p = doc.add_heading(level=2)
            p.paragraph_format.space_before = Pt(8)
            p.paragraph_format.space_after = Pt(4)
            label(p, line[3:], 14, teal, True)
        elif line.startswith("!["):
            caption, name = re.fullmatch(r"!\[(.*?)\]\((.*?)\)", line).groups()
            doc.add_picture(str(source.parent / name), width=Mm(169))
            label(doc.add_paragraph(), caption, 9, muted)
        elif line.startswith("> "):
            p = doc.add_paragraph()
            p.paragraph_format.left_indent = Mm(4)
            label(p, line[2:], 10.5, teal, True)
        elif line:
            doc.add_paragraph(line)
    doc.save(output / f"Omni-Scanner-{lang.upper()}.docx")


if __name__ == "__main__":
    output.mkdir(parents=True, exist_ok=True)
    generate("it", "Manuale utente")
    generate("en", "User guide")
