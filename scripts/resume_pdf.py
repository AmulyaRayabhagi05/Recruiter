"""Lays out a resume as a real PDF document: the file recruiters preview and download.

Used by scripts.seed_resumes so every synthetic resume has an original file, like a
loaded one would. fpdf2 (vs reportlab, or the hand-written PDF in tests/fakes): small,
pure Python, does wrapping, links and bold; a dev dependency only, never in the API image.
"""

from fpdf import FPDF

from app.models.resume import NewResume
from app.services.kb_core import core_skills

BLUE = (10, 102, 194)
GREY = (90, 90, 90)
MARGIN = 18


def _latin(text: str) -> str:
    # The built-in Helvetica covers Latin-1 only; anything else becomes "?" rather than
    # failing the whole file.
    return text.replace("–", "-").replace("—", "-").encode("latin-1", "replace").decode("latin-1")


class _Doc(FPDF):
    def heading(self, title: str) -> None:
        self.ln(3)
        self.set_font("helvetica", "B", 11)
        self.set_text_color(*BLUE)
        self.cell(0, 6, title.upper(), new_x="LMARGIN", new_y="NEXT")
        self.set_draw_color(*BLUE)
        self.line(MARGIN, self.get_y(), self.w - MARGIN, self.get_y())
        self.ln(1.5)
        self.set_text_color(0, 0, 0)

    def para(
        self, text: str, size: float = 10, style: str = "", color: tuple[int, ...] = (0, 0, 0)
    ) -> None:
        self.set_font("helvetica", style, size)
        self.set_text_color(*color)
        self.multi_cell(0, size * 0.5, _latin(text), new_x="LMARGIN", new_y="NEXT")
        self.set_text_color(0, 0, 0)

    def row(self, left: str, right: str) -> None:
        """Bold text on the left, grey text on the same line at the right."""
        self.set_font("helvetica", "B", 10.5)
        width = self.w - 2 * MARGIN
        self.cell(width * 0.7, 5.5, _latin(left))
        self.set_font("helvetica", "", 9.5)
        self.set_text_color(*GREY)
        self.cell(width * 0.3, 5.5, _latin(right), align="R", new_x="LMARGIN", new_y="NEXT")
        self.set_text_color(0, 0, 0)

    def bullet(self, text: str) -> None:
        self.set_font("helvetica", "", 10)
        self.cell(5, 5, "-")
        self.multi_cell(0, 5, _latin(text), new_x="LMARGIN", new_y="NEXT")


def render(r: NewResume) -> bytes:
    """The resume as PDF bytes. Contact details are included: it is the person's own file."""
    pdf = _Doc(format="Letter")
    pdf.set_margins(MARGIN, 16, MARGIN)
    pdf.set_auto_page_break(True, margin=16)
    pdf.set_title(_latin(r.name))
    pdf.add_page()

    pdf.para(r.name, size=22, style="B")
    if r.headline:
        pdf.para(r.headline, size=12.5, color=BLUE)
    contact = r.contact
    facts = [r.location, contact.email if contact else None, contact.phone if contact else None]
    pdf.para("  |  ".join(f for f in facts if f), size=9.5, color=GREY)
    for link in contact.links if contact else []:
        pdf.set_font("helvetica", "U", 9.5)
        pdf.set_text_color(*BLUE)
        pdf.cell(0, 5, _latin(link), link=link, new_x="LMARGIN", new_y="NEXT")
    pdf.set_text_color(0, 0, 0)

    if r.summary:
        pdf.heading("Professional summary")
        pdf.para(r.summary)
    if r.jobs:
        pdf.heading("Experience")
        for j in r.jobs:
            end = f"{j.end:%b %Y}" if j.end else "Present"
            start = f"{j.start:%b %Y} - " if j.start else ""
            pdf.row(f"{j.title}, {j.company}", f"{start}{end}")
            for b in j.bullets:
                pdf.bullet(b)
            pdf.ln(1.5)
    if r.projects:
        pdf.heading("Projects")
        for p in r.projects:
            pdf.row(p.name, p.url.removeprefix("https://") if p.url else "")
            if p.description:
                pdf.para(p.description)
            pdf.ln(1.5)
    if r.skills:
        pdf.heading("Skills")
        known = core_skills()
        pdf.para(", ".join(known[s].name if s in known else s for s in r.skills))
    if r.certifications:
        pdf.heading("Certifications")
        for c in r.certifications:
            pdf.row(c.name, " | ".join(str(x) for x in (c.issuer, c.year) if x))
    if r.education:
        pdf.heading("Education")
        for e in r.education:
            pdf.row(e.school, str(e.year or ""))
            pdf.para(", ".join(x for x in (e.degree, e.field) if x), color=GREY)
    if r.languages:
        pdf.heading("Languages")
        pdf.para(
            ", ".join(f"{x.language} ({x.level})" if x.level else x.language for x in r.languages)
        )
    return bytes(pdf.output())
