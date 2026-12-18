"""The calculations, and the four PDFs."""
import io
import re
import zlib

import pytest
from PIL import Image

from presale import engine, pdf
from presale.settings import DEFAULT_SCORING


def estimate(**item):
    return engine.price_estimate({"overhead_pct": 10, "contingency_pct": 5, "profit_pct": 20, "gst_pct": 18, "area_sqft": 100, "sections": [
        {"name": "Work", "items": [{"quantity": 10, "material_rate": 100, "wastage_pct": 10, "labour_rate": 40, "equipment_rate": 10, **item}]}]})


def test_estimate_by_hand():
    """10 x (100 + 10% waste + 40 + 10) = 1600 cost; +15% = 1840; +20% profit = 2208; GST 18% = 397.44"""
    t = estimate()["totals"]
    assert (t["material"], t["labour"], t["equipment"], t["direct"]) == (1100, 400, 100, 1600)
    assert (t["overhead"], t["contingency"], t["cost_total"]) == (160, 80, 1840)
    assert (t["subtotal"], t["profit"], t["gst"], t["total"]) == (2208, 368, 397.44, 2605.44)
    assert t["margin_pct"] == 16.67 and t["per_sqft"] == 22.08 and t["cost_per_sqft"] == 18.4


def test_typed_rate_and_measurements():
    item = estimate(rate_override=100, nos=2, length=5, breadth=None, height=3)["sections"][0]["items"][0]
    assert (item["quantity"], item["rate"], item["amount"]) == (30, 100, 3000)
    assert estimate(nos=0)["sections"][0]["items"][0]["quantity"] == 0


def test_lines_add_up_to_the_total():
    items = [{"quantity": 1.333, "material_rate": 33.33, "labour_rate": 7.77} for _ in range(97)]
    data = engine.price_estimate({"overhead_pct": 5, "profit_pct": 15, "gst_pct": 18, "sections": [{"name": "A", "items": items}]})
    assert round(sum(i["amount"] for i in data["sections"][0]["items"]), 2) == data["totals"]["subtotal"]


def test_quotation_totals():
    t = engine.price_quotation([{"amount": 100000.55}, {"amount": 50000}], "percent", 10, 18)
    assert t["discount"] == 15000.06 and t["taxable"] == 135000.49 and t["gst"] == 24300.09
    assert t["total"] == 159301 and round(t["taxable"] + t["gst"] + t["round_off"], 2) == t["total"]
    assert engine.price_quotation([{"amount": 100}], "amount", 500, 18)["total"] == 0


def test_score():
    criteria = DEFAULT_SCORING["criteria"]
    assert engine.lead_score(criteria, {c["key"]: "o1" for c in criteria}, 70, 40)["score"] == 100
    r = engine.lead_score(criteria, {"budget": "o2"}, 70, 40)
    assert r["score"] == 15 and r["rating"] == "cold" and len(r["missing"]) == 4


@pytest.mark.parametrize("kind", ["new_house", "villa", "apartment", "commercial", "renovation", "interior", "other"])
def test_smart_boq_for_every_project_type(kind):
    rates = [dict(zip(("code", "category", "description", "unit", "material_rate", "labour_rate", "equipment_rate", "wastage_pct"), r))
             for r in engine.STANDARD_RATES]
    sections = engine.smart_sections({"built_up_area": 1500, "floors": 2, "bedrooms": 3, "bathrooms": 3, "kitchens": 1, "quality": "premium",
                                      "project_type": kind, "compound_wall": True}, rates)
    assert sections and all(i["quantity"] > 0 for s in sections for i in s["items"])


def test_boq_warnings():
    rates = [{"code": "ST-01", "material_rate": 5200, "labour_rate": 1100, "equipment_rate": 250}]
    priced = engine.price_estimate({"area_sqft": 1000, "profit_pct": 10, "sections": [{"name": "A", "items": [
        {"code": "ST-01", "description": "RCC", "quantity": 5, "material_rate": 9999}, {"description": "Wall", "quantity": 0, "material_rate": 5},
        {"description": "wall ", "quantity": 5, "material_rate": 50, "rate_override": 10}]}]})
    text = " ".join(engine.boq_warnings(priced, rates, "standard", {"min_per_sqft": 1600}, True))
    for words in ("above the rate library", "quantity is zero", "more than once", "below our cost", "no reinforcement steel", "below your usual range"):
        assert words in text, words


@pytest.mark.parametrize("value,text", [(0, "0.00"), (999, "999.00"), (1000, "1,000.00"), (99999.5, "99,999.50"), (100000, "1,00,000.00"),
                                        (1234567.891, "12,34,567.89"), (12345678, "1,23,45,678.00"), (1234567890, "1,23,45,67,890.00"), (-2500, "-2,500.00")])
def test_indian_numbers(value, text):
    assert pdf.number(value) == text


def test_no_digit_is_ever_changed():
    for n in [*range(0, 3000, 7), *(10 ** p + 7 * p * k for p in range(3, 12) for k in range(1, 40))]:
        assert pdf.number(n, 0).replace(",", "") == str(n)


# ==================== PDFs through the real API ====================

def words(raw: bytes) -> str:
    """The text inside a PDF made by fpdf2 (its pages are only compressed)."""
    assert raw[:5] == b"%PDF-" and b"%%EOF" in raw[-20:]
    out = ""
    for part in re.findall(rb"stream\r?\n(.*?)\r?\nendstream", raw, re.S):
        try:
            page = zlib.decompress(part)
        except zlib.error:
            continue
        out += " ".join(t.decode("latin-1") for t in re.findall(rb"\(((?:\\.|[^()\\])*)\)", page)) + " "
    return out.replace("\\(", "(").replace("\\)", ")")


@pytest.fixture(scope="module")
def papers(acme, flow):
    logo = io.BytesIO()
    Image.new("RGBA", (300, 120), (177, 78, 47, 255)).save(logo, "PNG")
    r = acme.owner.call("POST", "/settings/logo", files={"file": ("logo.png", logo.getvalue(), "image/png")})
    assert r.status_code == 200, r.text
    lead, est = flow.estimated(name="Priya க O'Neil “Test”", location="Anna Nagar – Chennai")
    pro = acme.executive.ok("POST", f"/leads/{lead}/proposals", {})["proposal_id"]
    quo = flow.quotation(lead, est, send=False, discount_value=3)
    return {"est": est, "pro": pro, "quo": quo}


def get(person, path):
    r = person.call("GET", path)
    assert r.status_code == 200, r.text[:300]
    assert r.headers["content-type"] == "application/pdf" and ".pdf" in r.headers["content-disposition"]
    return words(r.content)


def test_boq_pdf_has_prices_but_no_cost(acme, papers):
    # The lead is in Sale now; the engineer works on both parts.
    text = get(acme.engineer, f"/estimates/{papers['est']}/pdf?kind=boq")
    assert "BILL OF QUANTITIES" in text and "Reinforcement steel" in text and "Anna Nagar - Chennai" in text
    total = acme.engineer.ok("GET", f"/estimates/{papers['est']}")["totals"]
    assert pdf.number(total["total"]) in text
    for word in ("Profit", "Overheads", "Our total cost", pdf.number(total["cost_total"])):
        assert word not in text
    assert "NOT APPROVED" not in text


def test_cost_pdf(acme, papers):
    text = get(acme.engineer, f"/estimates/{papers['est']}/pdf?kind=cost")
    assert "INTERNAL" in text and "Our total cost" in text and "Contingency 3%" in text


def test_proposal_pdf(acme, papers):
    text = get(acme.engineer, f"/proposals/{papers['pro']}/pdf")
    for word in ("PROPOSAL", "Scope of work", "Not included", "Timeline", "Total price", "NOT APPROVED"):
        assert word in text, word


def test_quotation_pdf(acme, papers):
    text = get(acme.sales, f"/quotations/{papers['quo']}/pdf")
    q = acme.sales.ok("GET", f"/quotations/{papers['quo']}")
    for word in ("QUOTATION", "Discount 3%", "Payment stages", "Handover", pdf.number(q["totals"]["total"]), "Accepted by the customer"):
        assert word in text, word


def test_pdf_with_long_and_strange_text(acme, flow, papers):
    quo = papers["quo"]
    flow.save_quotation(quo, notes="x" * 3900, terms=["W" * 490, "<b>bold</b> **stars** % { } \\ ()"], detail="sections")
    assert "<b>bold</b>" in get(acme.sales, f"/quotations/{quo}/pdf")
