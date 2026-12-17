"""
The calculations: BOQ and cost, quotation totals, lead score, and the smart BOQ.
Nothing here reads a database, so every rule can be tested on its own.

Money is worked out with Decimal and rounded to paise once for each line, so the
lines on a PDF always add up to its total.
"""
from decimal import ROUND_HALF_UP, Decimal
from typing import List, Optional

PAISE = Decimal("0.01")
HUNDRED = Decimal(100)


def dec(value) -> Decimal:
    return Decimal(str(value or 0))


def money(value) -> Decimal:
    return dec(value).quantize(PAISE, ROUND_HALF_UP)


def percent_of(amount: Decimal, percent) -> Decimal:
    return money(amount * dec(percent) / HUNDRED)


# ==================== BOQ and cost ====================

def item_quantity(item: dict) -> Decimal:
    """Typed quantity, or Nos x L x B x H when any measurement is given."""
    sizes = [item.get(k) for k in ("nos", "length", "breadth", "height")]
    if any(s is not None for s in sizes):
        quantity = Decimal(1)
        for size in sizes:
            if size is not None:
                quantity *= dec(size)
    else:
        quantity = dec(item.get("quantity"))
    return quantity.quantize(Decimal("0.001"), ROUND_HALF_UP)


def price_estimate(estimate: dict) -> dict:
    """A copy of `sections` with amounts, plus `totals`.

    Our cost   = material with wastage + labour + equipment, then overheads and contingency
    Sell rate  = our cost + profit, or the rate typed by the estimator
    """
    overhead, contingency = dec(estimate.get("overhead_pct")), dec(estimate.get("contingency_pct"))
    loading = 1 + (overhead + contingency) / HUNDRED
    markup = 1 + dec(estimate.get("profit_pct")) / HUNDRED
    sums = dict.fromkeys(("material", "labour", "equipment", "subtotal"), Decimal(0))
    sections = []
    for section in estimate.get("sections") or []:
        items, section_cost, section_amount = [], Decimal(0), Decimal(0)
        for item in section.get("items") or []:
            quantity = item_quantity(item)
            material = dec(item.get("material_rate")) * (1 + dec(item.get("wastage_pct")) / HUNDRED)
            labour, equipment = dec(item.get("labour_rate")), dec(item.get("equipment_rate"))
            parts = {"material": money(quantity * material), "labour": money(quantity * labour),
                     "equipment": money(quantity * equipment)}
            cost = sum(parts.values())
            override = item.get("rate_override")
            rate = money(override) if override is not None else money((material + labour + equipment) * loading * markup)
            amount = money(quantity * rate)
            for key, value in parts.items():
                sums[key] += value
            section_cost += cost
            section_amount += amount
            items.append({**item, "quantity": float(quantity), "cost_amount": float(cost), "rate": float(rate),
                          "amount": float(amount)})
        sums["subtotal"] += section_amount
        sections.append({**section, "items": items, "cost_amount": float(section_cost), "amount": float(section_amount)})

    direct = sums["material"] + sums["labour"] + sums["equipment"]
    overhead_amount, contingency_amount = percent_of(direct, overhead), percent_of(direct, contingency)
    cost_total = direct + overhead_amount + contingency_amount
    subtotal = sums["subtotal"]
    gst = percent_of(subtotal, estimate.get("gst_pct"))
    profit = subtotal - cost_total
    area = dec(estimate.get("area_sqft"))
    totals = {
        "material": sums["material"], "labour": sums["labour"], "equipment": sums["equipment"], "direct": direct,
        "overhead": overhead_amount, "contingency": contingency_amount, "cost_total": cost_total, "profit": profit,
        "subtotal": subtotal, "gst": gst, "total": subtotal + gst,
        "margin_pct": (profit / subtotal * HUNDRED).quantize(PAISE, ROUND_HALF_UP) if subtotal else Decimal(0),
        "per_sqft": money(subtotal / area) if area else Decimal(0),
        "cost_per_sqft": money(cost_total / area) if area else Decimal(0),
    }
    return {"sections": sections, "totals": {k: float(v) for k, v in totals.items()}}


# Hidden from people without "cost.view".
COST_ITEM_KEYS = ("material_rate", "labour_rate", "equipment_rate", "wastage_pct", "cost_amount", "rate_override")
COST_TOTAL_KEYS = ("material", "labour", "equipment", "direct", "overhead", "contingency", "cost_total", "profit",
                   "margin_pct", "cost_per_sqft")
COST_KEYS = ("overhead_pct", "contingency_pct", "profit_pct", "warnings")


def without_cost(estimate: dict) -> dict:
    """The estimate as someone may see it who must not know our cost and profit."""
    return {
        **{k: v for k, v in estimate.items() if k not in COST_KEYS},
        "totals": {k: v for k, v in (estimate.get("totals") or {}).items() if k not in COST_TOTAL_KEYS},
        "sections": [{**{k: v for k, v in s.items() if k != "cost_amount"},
                      "items": [{k: v for k, v in i.items() if k not in COST_ITEM_KEYS} for i in s.get("items") or []]}
                     for s in estimate.get("sections") or []],
    }


# ==================== Quotation ====================

def price_quotation(lines: List[dict], discount_type: str, discount_value, gst_pct, round_total: bool = True) -> dict:
    subtotal = sum((money(line["amount"]) for line in lines), Decimal(0))
    if discount_type == "percent":
        discount = percent_of(subtotal, discount_value)
    else:
        discount = money(discount_value)
    discount = min(max(discount, Decimal(0)), subtotal)
    taxable = subtotal - discount
    gst = percent_of(taxable, gst_pct)
    exact = taxable + gst
    total = exact.quantize(Decimal(1), ROUND_HALF_UP) if round_total else exact
    return {k: float(v) for k, v in {
        "subtotal": subtotal, "discount": discount, "taxable": taxable, "gst": gst, "round_off": total - exact, "total": total,
        "discount_pct": (discount / subtotal * HUNDRED).quantize(PAISE, ROUND_HALF_UP) if subtotal else Decimal(0),
    }.items()}


# ==================== Lead score ====================

def lead_score(criteria: List[dict], answers: dict, hot: int, warm: int) -> dict:
    """Points of the chosen answers as a share (0 to 100) of the best possible points."""
    best = sum(max((o["points"] for o in c["options"]), default=0) for c in criteria)
    got, missing = 0, []
    for criterion in criteria:
        option = next((o for o in criterion["options"] if o["key"] == answers.get(criterion["key"])), None)
        if option is None:
            missing.append(criterion["label"])
        else:
            got += option["points"]
    score = int(dec(got * 100 / best).quantize(Decimal(1), ROUND_HALF_UP)) if best else 0
    return {"score": score, "rating": "hot" if score >= hot else "warm" if score >= warm else "cold", "missing": missing}


# ==================== Smart BOQ ====================

SQFT_TO_SQM = 0.092903
QUALITY = {"basic": 0.9, "standard": 1.0, "premium": 1.3, "luxury": 1.75}
WET_AREA_SQFT = 60  # floor area of one bathroom

# The standard rate library, in rupees. A starting point only: each company changes
# the rates to its own. code, section, description, unit, material, labour, equipment, wastage %
STANDARD_RATES = [
    ("EW-01", "Earthwork", "Site clearing and levelling", "sqft", 0, 3, 4, 0),
    ("EW-02", "Earthwork", "Excavation for foundation, including side dressing", "cum", 0, 180, 220, 0),
    ("EW-03", "Earthwork", "Backfilling with available earth, watering and compaction", "cum", 0, 130, 60, 0),
    ("FN-01", "Foundation and structure", "PCC 1:4:8 below footings and floors", "cum", 4200, 900, 100, 3),
    ("ST-01", "Foundation and structure", "RCC M20 for footings, columns, beams and slabs", "cum", 5200, 1100, 250, 3),
    ("ST-02", "Foundation and structure", "Reinforcement steel Fe 500D, cut, bent and placed", "kg", 66, 11, 0, 4),
    ("ST-03", "Foundation and structure", "Shuttering and centring for RCC work", "sqft", 16, 26, 0, 5),
    ("MS-01", "Masonry and plaster", "Brick or block masonry in cement mortar 1:6", "cum", 4300, 1250, 0, 5),
    ("MS-02", "Masonry and plaster", "Internal wall and ceiling plaster 1:4", "sqft", 14, 20, 0, 5),
    ("MS-03", "Masonry and plaster", "External wall plaster 1:4 in two coats", "sqft", 18, 27, 2, 5),
    ("WP-01", "Waterproofing", "Waterproofing for bathrooms and terrace", "sqft", 32, 18, 0, 5),
    ("FL-01", "Flooring and tiling", "Vitrified tile flooring with skirting", "sqft", 78, 32, 0, 7),
    ("FL-02", "Flooring and tiling", "Bathroom wall and floor tiling", "sqft", 58, 34, 0, 7),
    ("FL-03", "Flooring and tiling", "Granite kitchen counter with support", "sqft", 190, 85, 0, 5),
    ("DW-01", "Doors and windows", "Flush door with frame, fittings and finish", "nos", 11500, 1900, 0, 0),
    ("DW-02", "Doors and windows", "UPVC window with grill and glass", "sqft", 480, 45, 0, 0),
    ("DW-03", "Doors and windows", "Teak wood main door with frame and lock", "nos", 38000, 4500, 0, 0),
    ("PT-01", "Painting", "Internal putty, primer and two coats emulsion", "sqft", 10, 12, 0, 5),
    ("PT-02", "Painting", "External primer and two coats weatherproof paint", "sqft", 9, 10, 1, 5),
    ("PL-01", "Plumbing and sanitary", "Bathroom plumbing, sanitary ware and fittings", "set", 34000, 11000, 0, 0),
    ("PL-02", "Plumbing and sanitary", "Kitchen plumbing with sink and tap", "set", 11000, 3800, 0, 0),
    ("PL-03", "Plumbing and sanitary", "Overhead tank, sump connection and main lines", "ls", 42000, 16000, 0, 0),
    ("EL-01", "Electrical", "Wiring point with switch, conduit and box", "nos", 620, 330, 0, 3),
    ("EL-02", "Electrical", "Main board, distribution boards, earthing and service line", "ls", 36000, 12000, 0, 0),
    ("SW-01", "Finishing and site works", "Staircase and balcony handrail, stainless steel", "rft", 850, 220, 0, 3),
    ("SW-02", "Finishing and site works", "Compound wall with plaster and paint", "rft", 1050, 480, 0, 3),
    ("SW-03", "Finishing and site works", "Main gate, mild steel, painted", "nos", 42000, 7000, 0, 0),
    ("RN-01", "Renovation", "Dismantling and debris removal", "sqft", 0, 24, 12, 0),
    ("IN-01", "Interiors", "Modular kitchen cabinets with shutters", "sqft", 1150, 320, 0, 0),
    ("IN-02", "Interiors", "Wardrobe with laminate finish", "sqft", 980, 290, 0, 0),
    ("IN-03", "Interiors", "Gypsum false ceiling with lights cut-out", "sqft", 62, 38, 0, 5),
]


def smart_quantities(need: dict) -> List[tuple]:
    """(code, quantity) from the customer's requirements, by common thumb rules for
    RCC-framed houses in India. A first draft for the estimator to correct."""
    area = float(need.get("built_up_area") or 0)
    floors = max(1, int(need.get("floors") or 1))
    bedrooms, bathrooms = int(need.get("bedrooms") or 0), int(need.get("bathrooms") or 0)
    kitchens = int(need.get("kitchens") or 0)
    kind = need.get("project_type")
    footprint = area / floors
    plot = float(need.get("plot_area") or 0) or footprint * 1.4
    points = round(area / 20)

    finishes = [
        ("FL-01", area * 0.85), ("FL-02", bathrooms * 220), ("FL-03", kitchens * 30),
        ("PT-01", area * 3.2), ("PL-01", bathrooms), ("PL-02", kitchens),
    ]
    if kind == "renovation":
        return [("RN-01", area * 0.6), ("MS-02", area * 1.0), ("WP-01", bathrooms * WET_AREA_SQFT), *finishes,
                ("DW-01", bedrooms + bathrooms), ("EL-01", round(points * 0.6))]
    if kind == "interior":
        return [("IN-01", kitchens * 120), ("IN-02", bedrooms * 60), ("IN-03", area * 0.7), ("PT-01", area * 3.2),
                ("EL-01", round(points * 0.5))]

    earth = footprint * SQFT_TO_SQM * 0.75
    return [
        ("EW-01", plot), ("EW-02", earth), ("EW-03", earth * 0.55),
        ("FN-01", footprint * SQFT_TO_SQM * 0.1), ("ST-01", area * 0.038), ("ST-02", area * 4.0), ("ST-03", area * 2.2),
        ("MS-01", area * 0.022), ("MS-02", area * 3.2), ("MS-03", area * 1.2),
        ("WP-01", bathrooms * WET_AREA_SQFT + footprint), *finishes[:3],
        ("DW-03", 1), ("DW-01", bedrooms + bathrooms + (1 if area >= 1500 else 0)), ("DW-02", area * 0.11),
        ("PT-01", area * 3.2), ("PT-02", area * 1.2), ("PL-01", bathrooms), ("PL-02", kitchens), ("PL-03", 1),
        ("EL-01", points), ("EL-02", 1), ("SW-01", (floors - 1) * 35 + (20 if floors > 1 else 0)),
        ("SW-02", (plot ** 0.5) * 4 if need.get("compound_wall") else 0), ("SW-03", 1 if need.get("compound_wall") else 0),
    ]


def smart_sections(need: dict, rates: List[dict]) -> List[dict]:
    """A draft BOQ with quantities from the requirements and the company's own rates."""
    library = {r["code"]: r for r in rates if r.get("active", True)}
    quality = QUALITY.get(need.get("quality"), 1.0)
    sections: dict = {}
    for code, quantity in smart_quantities(need):
        rate = library.get(code)
        if not rate or quantity <= 0:
            continue
        sections.setdefault(rate["category"], []).append({
            "code": code, "description": rate["description"], "unit": rate["unit"],
            "quantity": round(quantity, 2 if rate["unit"] in ("cum", "sqft", "kg", "rft") else 0),
            "nos": None, "length": None, "breadth": None, "height": None,
            "material_rate": float(money(rate["material_rate"] * quality)), "labour_rate": rate["labour_rate"],
            "equipment_rate": rate["equipment_rate"], "wastage_pct": rate["wastage_pct"], "rate_override": None, "note": "",
        })
    return [{"name": name, "items": items} for name, items in sections.items()]


def boq_warnings(priced: dict, rates: List[dict], quality: Optional[str], limits: dict, building: bool) -> List[str]:
    """Things an estimator should look at before sending the BOQ for approval."""
    library = {r["code"]: r for r in rates}
    factor = QUALITY.get(quality, 1.0)
    found, seen, codes = [], set(), set()
    for section in priced["sections"]:
        for item in section["items"]:
            name = item["description"]
            codes.add(item.get("code"))
            if not item["quantity"]:
                found.append(f"{name}: the quantity is zero.")
            if not item["rate"]:
                found.append(f"{name}: there is no rate.")
            key = (section["name"], name.strip().lower())
            if key in seen:
                found.append(f"{name}: listed more than once in {section['name']}.")
            seen.add(key)
            if item.get("rate_override") is not None and item["amount"] < item["cost_amount"]:
                found.append(f"{name}: the typed rate is below our cost.")
            known = library.get(item.get("code"))
            if known:
                usual = known["material_rate"] * factor + known["labour_rate"] + known["equipment_rate"]
                used = (item.get("material_rate") or 0) + (item.get("labour_rate") or 0) + (item.get("equipment_rate") or 0)
                if usual and abs(used - usual) / usual > 0.25:
                    found.append(f"{name}: the cost rate is {'above' if used > usual else 'below'} the rate library by more than 25%.")
    if "ST-01" in codes and "ST-02" not in codes:
        found.append("There is RCC work but no reinforcement steel.")
    per_sqft = priced["totals"]["per_sqft"]
    low, high = limits.get("min_per_sqft") or 0, limits.get("max_per_sqft") or 0
    if building and per_sqft and low and per_sqft < low:
        found.append(f"Rs. {per_sqft:,.0f} per sqft is below your usual range.")
    if building and per_sqft and high and per_sqft > high:
        found.append(f"Rs. {per_sqft:,.0f} per sqft is above your usual range.")
    if priced["totals"]["subtotal"] and priced["totals"]["profit"] < 0:
        found.append("This estimate makes a loss.")
    return found
