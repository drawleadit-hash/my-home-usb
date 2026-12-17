"""
The PDFs: proposal, quotation, BOQ and cost estimate, with the company's logo and details.

Uses the built-in PDF fonts, which have no rupee sign and only western letters, so
amounts are printed as "Rs." and other letters as "?".
"""
import io
import re
from datetime import date, datetime

from fastapi.responses import Response
from fpdf import FPDF
from fpdf.enums import TableBordersLayout
from fpdf.fonts import FontFace

from presale.engine import dec, money
from presale.store import IST, now

BRAND, INK, GREY, LINE, SOFT = (177, 78, 47), (23, 19, 16), (110, 104, 98), (222, 218, 214), (250, 244, 240)
SWAPS = {"₹": "Rs. ", "–": "-", "—": "-", "‘": "'", "’": "'", "“": '"', "”": '"', "…": "...",
         "•": "-", " ": " ", "​": "", "\t": " "}
UNITS = {"ls": "LS", "nos": "Nos", "set": "Set"}


def safe(text) -> str:
    text = "" if text is None else str(text)
    for old, new in SWAPS.items():
        text = text.replace(old, new)
    return text.encode("latin-1", "replace").decode("latin-1")


def number(value, places: int = 2) -> str:
    """Indian commas: 1234567.5 -> 12,34,567.50"""
    value = money(value)
    whole, _, rest = f"{abs(value):.{places}f}".partition(".")
    if len(whole) > 3:
        # Commas every two digits, counted from the right, before the last three.
        whole = re.sub(r"(?<=\d)(?=(?:\d{2})+$)", ",", whole[:-3]) + "," + whole[-3:]
    return f"{'-' if value < 0 else ''}{whole}{'.' + rest if rest else ''}"


def quantity(value) -> str:
    text = f"{dec(value):,.3f}".rstrip("0").rstrip(".")
    return text


def day(value: str) -> str:
    return date.fromisoformat(value[:10]).strftime("%d %b %Y") if value else ""


def response(raw: bytes, name: str) -> Response:
    name = re.sub(r"[^A-Za-z0-9._-]", "-", name)
    return Response(raw, media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="{name}.pdf"',
                                                                "Cache-Control": "no-store"})


class Paper(FPDF):
    def __init__(self, settings: dict, title: str, label: str, draft: bool):
        super().__init__(format="A4")
        self.company, self.logo = settings["company"], settings.get("logo")
        self.doc_title, self.label, self.draft = title, label, draft
        self.set_margins(15, 14, 15)
        self.set_auto_page_break(True, 20)
        self.alias_nb_pages()
        self.set_title(safe(f"{title} {label}"))
        self.set_author(safe(self.company["name"]))
        self.set_creator("Drawlead Pre-Sales")
        self.set_draw_color(*LINE)
        self.add_page()

    def font(self, size: float, style: str = "", color=INK):
        self.set_font("Helvetica", style, size)
        self.set_text_color(*color)

    def header(self):
        self.set_fill_color(*BRAND)
        self.rect(0, 0, self.w, 3, "F")
        if self.page_no() > 1:
            self.set_y(8)
            self.font(8, "", GREY)
            self.cell(90, 5, safe(self.company["name"]))
            self.cell(0, 5, safe(f"{self.doc_title} {self.label}"), align="R", new_x="LMARGIN", new_y="NEXT")
            self.ln(3)
            return
        top, left = 10, self.l_margin
        if self.logo:
            info = self.image(io.BytesIO(bytes(self.logo)), x=left, y=top, w=34, h=18, keep_aspect_ratio=True)
            left += info.rendered_width + 5
        self.set_xy(left, top)
        self.font(14, "B")
        self.multi_cell(118 - left, 6, safe(self.company["name"]), align="L", new_x="LEFT", new_y="NEXT")
        self.font(8.5, "", GREY)
        contact = " | ".join(x for x in (self.company.get("phone"), self.company.get("email"), self.company.get("website")) if x)
        gst = f"GSTIN {self.company['gst_number']}" if self.company.get("gst_number") else ""
        for line in (self.company.get("address"), contact, gst):
            if line:
                self.multi_cell(118 - left, 4.2, safe(line), align="L", new_x="LEFT", new_y="NEXT")
        bottom = self.get_y()
        self.set_xy(120, top)
        self.font(15, "B", BRAND)
        self.multi_cell(75, 7, safe(self.doc_title.upper()), align="R", new_x="LEFT", new_y="NEXT")
        self.font(10, "B")
        self.cell(75, 5, safe(self.label), align="R", new_x="LEFT", new_y="NEXT")
        if self.draft:
            self.font(8.5, "B", (180, 35, 24))
            self.cell(75, 5, "DRAFT - NOT APPROVED", align="R", new_x="LEFT", new_y="NEXT")
        self.set_y(max(bottom, self.get_y(), top + 18 if self.logo else 0) + 4)
        self.line(self.l_margin, self.get_y(), self.w - self.r_margin, self.get_y())
        self.ln(4)

    def footer(self):
        self.set_y(-13)
        self.font(7.5, "", GREY)
        self.cell(90, 4, safe(f"{self.company['name']} | Printed {now().astimezone(IST):%d %b %Y}"))
        self.cell(0, 4, f"Page {self.page_no()} of {{nb}}", align="R")

    def heading(self, text: str):
        if self.will_page_break(20):
            self.add_page()
        self.ln(3)
        self.font(11.5, "B", BRAND)
        self.cell(0, 7, safe(text), new_x="LMARGIN", new_y="NEXT")

    def paragraph(self, text: str):
        self.font(9.5)
        self.multi_cell(0, 5, safe(text), align="L", new_x="LMARGIN", new_y="NEXT")
        self.ln(1)

    def bullets(self, title: str, lines: list):
        if not lines:
            return
        self.heading(title)
        self.font(9.5)
        for text in lines:
            if self.will_page_break(6):
                self.add_page()
                self.font(9.5)
            self.set_fill_color(*BRAND)
            self.circle(self.l_margin + 2, self.get_y() + 2.5, 0.7, "F")
            self.set_x(self.l_margin + 6)
            self.multi_cell(0, 5, safe(text), align="L", new_x="LMARGIN", new_y="NEXT")

    def facts(self, left: list, right: list):
        """Two blocks beside each other: customer, and the document's dates."""
        top, ends = self.get_y(), []
        for x, width, rows in ((self.l_margin, 100, left), (125, 70, right)):
            self.set_xy(x, top)
            for name, value in rows:
                if not value:
                    continue
                self.set_x(x)
                self.font(8.5, "", GREY)
                self.cell(26, 5, safe(name))
                self.font(9.5, "B" if name == "Customer" else "")
                self.multi_cell(width - 26, 5, safe(value), align="L", new_x="LMARGIN", new_y="NEXT")
            ends.append(self.get_y())
        self.set_y(max(ends) + 3)

    def grid(self, head: list, rows: list, widths: tuple, align: tuple):
        """`rows`: cells, or ("section", name, amount) for a group heading, or ("sum", name, amount)."""
        self.font(8.5)
        self.set_fill_color(255, 255, 255)
        with self.table(col_widths=widths, text_align=align, line_height=4.6, padding=1.3, width=self.epw, repeat_headings=1,
                        borders_layout=TableBordersLayout.HORIZONTAL_LINES,
                        headings_style=FontFace(emphasis="BOLD", color=(255, 255, 255), fill_color=BRAND)) as table:
            top = table.row()
            for text in head:
                top.cell(safe(text))
            for cells in rows:
                row = table.row()
                if cells[0] in ("section", "sum"):
                    style = FontFace(emphasis="BOLD", fill_color=SOFT if cells[0] == "section" else None, color=INK)
                    row.cell(safe(cells[1]), colspan=len(head) - 1, style=style, align="L" if cells[0] == "section" else "R")
                    row.cell(safe(cells[2]), style=style, align="R")
                else:
                    for text in cells:
                        row.cell(safe(text))
        self.ln(2)

    def sums(self, rows: list):
        """Totals on the right. The last row is the final amount."""
        if self.will_page_break(6 * len(rows) + 6):
            self.add_page()
        for i, (name, value) in enumerate(rows):
            last = i == len(rows) - 1
            self.set_x(105)
            if last:
                self.set_fill_color(*BRAND)
                self.font(10.5, "B", (255, 255, 255))
            else:
                self.font(9.5)
            self.cell(52, 7 if last else 5.6, safe(f" {name}"), fill=last)
            self.cell(38, 7 if last else 5.6, safe(f"{value} "), align="R", fill=last, new_x="LMARGIN", new_y="NEXT")
        self.ln(2)

    def signatures(self):
        if self.will_page_break(32):
            self.add_page()
        self.ln(16)
        y = self.get_y()
        for x, text in ((self.l_margin, f"For {self.company['name']}"), (125, "Accepted by the customer")):
            self.line(x, y, x + 65, y)
            self.set_xy(x, y + 1)
            self.font(8.5, "", GREY)
            self.multi_cell(70, 4.5, safe(text + "\nName, signature and date"), align="L")

    def bytes(self) -> bytes:
        return bytes(self.output())


def _customer(lead: dict) -> list:
    return [("Customer", lead["name"]), ("Company", lead.get("company_name")), ("Phone", lead["phone"]), ("Email", lead.get("email")),
            ("Site", lead.get("location"))]


def _is_draft(doc: dict) -> bool:
    return doc["status"] in ("draft", "submitted")


def _stamp(doc: dict) -> str:
    return datetime.fromisoformat(doc.get("approved_at") or doc["updated_at"]).astimezone(IST).date().isoformat()


def _items(sections: list) -> list:
    rows = []
    for i, section in enumerate((s for s in sections if s["items"]), 1):
        rows.append(("section", f"{i}. {section['name']}", number(section["amount"])))
        rows += [[f"{i}.{n}", item["description"] + (f"\n{item['note']}" if item.get("note") else ""), UNITS.get(item["unit"], item["unit"]),
                  quantity(item["quantity"]), number(item["rate"]), number(item["amount"])] for n, item in enumerate(section["items"], 1)]
    return rows


ITEM_HEAD = ["No.", "Description", "Unit", "Quantity", "Rate (Rs.)", "Amount (Rs.)"]
ITEM_WIDTHS, ITEM_ALIGN = (11, 79, 14, 22, 25, 29), ("LEFT", "LEFT", "CENTER", "RIGHT", "RIGHT", "RIGHT")


def boq_pdf(settings: dict, lead: dict, estimate: dict) -> bytes:
    paper = Paper(settings, "Bill of quantities", f"{estimate['number']} v{estimate['version']}", _is_draft(estimate))
    totals = estimate["totals"]
    paper.facts(_customer(lead), [("Date", day(_stamp(estimate))), ("Project", estimate["title"]), ("Area", f"{number(estimate['area_sqft'], 0)} sqft"),
                                  ("Finish", estimate["quality"].title())])
    paper.grid(ITEM_HEAD, _items(estimate["sections"]), ITEM_WIDTHS, ITEM_ALIGN)
    paper.sums([("Total before GST", number(totals["subtotal"])), (f"GST {estimate['gst_pct']:g}%", number(totals["gst"])),
                ("Total (Rs.)", number(totals["total"]))])
    if totals.get("per_sqft"):
        paper.paragraph(f"This is Rs. {number(totals['per_sqft'])} per sqft before GST.")
    if estimate.get("notes"):
        paper.heading("Notes")
        paper.paragraph(estimate["notes"])
    return paper.bytes()


def cost_pdf(settings: dict, lead: dict, estimate: dict) -> bytes:
    paper = Paper(settings, "Cost estimate", f"{estimate['number']} v{estimate['version']}", _is_draft(estimate))
    totals = estimate["totals"]
    paper.font(8.5, "B", (180, 35, 24))
    paper.cell(0, 5, "INTERNAL - DO NOT SHARE WITH THE CUSTOMER", new_x="LMARGIN", new_y="NEXT")
    paper.facts(_customer(lead), [("Date", day(_stamp(estimate))), ("Project", estimate["title"]), ("Area", f"{number(estimate['area_sqft'], 0)} sqft"),
                                  ("Finish", estimate["quality"].title())])
    rows = []
    for i, section in enumerate((s for s in estimate["sections"] if s["items"]), 1):
        rows.append(("section", f"{i}. {section['name']}", number(section["cost_amount"])))
        for n, item in enumerate(section["items"], 1):
            rows.append([f"{i}.{n}", item["description"], f"{quantity(item['quantity'])} {UNITS.get(item['unit'], item['unit'])}",
                         number(item["material_rate"]), f"{item['wastage_pct']:g}%", number(item["labour_rate"]), number(item["equipment_rate"]),
                         number(item["cost_amount"])])
    paper.grid(["No.", "Description", "Quantity", "Material", "Waste", "Labour", "Equip.", "Cost (Rs.)"], rows,
               (10, 57, 25, 20, 13, 18, 16, 26), ("LEFT", "LEFT", "RIGHT", "RIGHT", "RIGHT", "RIGHT", "RIGHT", "RIGHT"))
    paper.heading("From cost to price")
    paper.sums([("Material, with wastage", number(totals["material"])), ("Labour", number(totals["labour"])), ("Equipment", number(totals["equipment"])),
                ("Direct cost", number(totals["direct"])), (f"Overheads {estimate['overhead_pct']:g}%", number(totals["overhead"])),
                (f"Contingency {estimate['contingency_pct']:g}%", number(totals["contingency"])), ("Our total cost", number(totals["cost_total"])),
                (f"Profit ({totals['margin_pct']:g}% of price)", number(totals["profit"])), ("Price before GST", number(totals["subtotal"])),
                (f"GST {estimate['gst_pct']:g}%", number(totals["gst"])), ("Price with GST (Rs.)", number(totals["total"]))])
    if totals["per_sqft"]:
        paper.paragraph(f"Cost Rs. {number(totals['cost_per_sqft'])} per sqft. Price Rs. {number(totals['per_sqft'])} per sqft before GST.")
    if estimate.get("notes"):
        paper.heading("Notes")
        paper.paragraph(estimate["notes"])
    return paper.bytes()


def quotation_pdf(settings: dict, lead: dict, quotation: dict) -> bytes:
    paper = Paper(settings, "Quotation", f"{quotation['number']} v{quotation['version']}", _is_draft(quotation))
    totals = quotation["totals"]
    paper.facts(_customer(lead), [("Date", day(_stamp(quotation))), ("Valid until", day(quotation["valid_until"])), ("Option", quotation.get("option")),
                                  ("Area", f"{number(quotation['area_sqft'], 0)} sqft" if quotation.get("area_sqft") else ""),
                                  ("Proposal", quotation.get("proposal_number"))])
    paper.font(11, "B")
    paper.multi_cell(0, 6, safe(quotation["title"]), align="L", new_x="LMARGIN", new_y="NEXT")
    paper.ln(1)
    sections: dict = {}
    for line in quotation["lines"]:
        sections.setdefault(line["section"], []).append(line)
    grouped = [{"name": name, "items": lines, "amount": sum((money(x["amount"]) for x in lines), money(0))} for name, lines in sections.items()]
    if quotation["extras"]:
        grouped.append({"name": "Extra work", "amount": sum((money(x["amount"]) for x in quotation["extras"]), money(0)), "items": [
            {**x, "unit": "ls", "quantity": 1, "rate": x["amount"]} for x in quotation["extras"]]})
    if quotation["detail"] == "items":
        paper.grid(ITEM_HEAD, _items(grouped), ITEM_WIDTHS, ITEM_ALIGN)
    else:
        paper.grid(["No.", "Work", "Amount (Rs.)"], [[str(i), s["name"], number(s["amount"])] for i, s in enumerate(grouped, 1)],
                   (12, 128, 40), ("LEFT", "LEFT", "RIGHT"))
    rows = [("Total of all work", number(totals["subtotal"]))]
    if totals["discount"]:
        rows += [(f"Discount {totals['discount_pct']:g}%", f"- {number(totals['discount'])}"), ("After discount", number(totals["taxable"]))]
    rows.append((f"GST {quotation['gst_pct']:g}%", number(totals["gst"])))
    if totals["round_off"]:
        rows.append(("Round off", number(totals["round_off"])))
    paper.sums([*rows, ("Total to pay (Rs.)", number(totals["total"]))])
    if quotation["payment_schedule"]:
        paper.heading("Payment stages")
        # The last stage takes the rounding, so the stages add up to the total.
        total, left, stages = money(totals["total"]), money(totals["total"]), []
        for i, stage in enumerate(quotation["payment_schedule"], 1):
            amount = left if i == len(quotation["payment_schedule"]) else money(total * dec(stage["percent"]) / 100)
            left -= amount
            stages.append([str(i), stage["name"], f"{stage['percent']:g}%", number(amount)])
        paper.grid(["No.", "Stage", "Share", "Amount (Rs.)"], stages, (12, 108, 20, 40), ("LEFT", "LEFT", "RIGHT", "RIGHT"))
    if quotation.get("notes"):
        paper.heading("Notes")
        paper.paragraph(quotation["notes"])
    paper.bullets("Terms", quotation["terms"])
    paper.signatures()
    return paper.bytes()


def proposal_pdf(settings: dict, lead: dict, proposal: dict) -> bytes:
    paper = Paper(settings, "Proposal", f"{proposal['number']} v{proposal['version']}", _is_draft(proposal))
    paper.facts(_customer(lead), [("Date", day(_stamp(proposal))), ("Valid until", day(proposal["valid_until"])),
                                  ("Prepared by", proposal["created_by_name"])])
    paper.font(14, "B")
    paper.multi_cell(0, 7, safe(proposal["title"]), align="L", new_x="LMARGIN", new_y="NEXT")
    paper.ln(1)
    if proposal["intro"]:
        paper.paragraph(proposal["intro"])
    if proposal["understanding"]:
        paper.heading("Your requirements")
        paper.paragraph(proposal["understanding"])
    paper.bullets("Scope of work", proposal["scope"])
    paper.bullets("What you will receive", proposal["deliverables"])
    if proposal["timeline"]:
        paper.heading("Timeline")
        paper.grid(["Phase", "Time"], [[p["name"], p["duration"]] for p in proposal["timeline"]], (130, 50), ("LEFT", "LEFT"))
    price = proposal["price"]
    if proposal["price_mode"] != "hidden":
        paper.heading("Price")
        if proposal["price_mode"] == "sections":
            paper.grid(["Work", "Amount (Rs.)"], [[s["name"], number(s["amount"])] for s in price["sections"] if s["amount"]], (140, 40), ("LEFT", "RIGHT"))
        paper.sums([("Price before GST", number(price["subtotal"])), (f"GST {price['gst_pct']:g}%", number(price["gst"])),
                    ("Total price (Rs.)", number(price["total"]))])
    paper.bullets("Included", proposal["inclusions"])
    paper.bullets("Not included", proposal["exclusions"])
    paper.bullets("Terms", proposal["terms"])
    paper.signatures()
    return paper.bytes()
