"""From a new lead in Pre-sale to an onboarded project in Sale, each step done by the role that does it at work."""
import io
import re
from datetime import datetime, timedelta, timezone

from PIL import Image

from tests_presale.conftest import GOOD, NEED, Flow, lead_body


def moment(**delta):
    return (datetime.now(timezone.utc) + timedelta(**delta)).isoformat()


def photo():
    out = io.BytesIO()
    Image.new("RGB", (1200, 800), (120, 90, 60)).save(out, "JPEG")
    return out.getvalue()


def stage(person, lead):
    return person.ok("GET", f"/leads/{lead}")["stage"]


def test_pre_sale_to_onboarded(acme):
    ex, sales, seller, accountant, owner = acme.executive, acme.sales, acme.seller, acme.accountant, acme.owner

    # Pre-sale: a new lead, moved freely between its stages
    lead = ex.ok("POST", "/leads", lead_body(name="Full Flow"))["lead_id"]
    first = ex.ok("GET", f"/leads/{lead}")
    assert first["stage"] == "new_lead" and first["track"] == "presale"
    result = ex.ok("POST", f"/leads/{lead}/qualification", {"answers": GOOD, "decision": "qualified", "notes": "Ready to build"})
    assert result == {"score": 100, "rating": "hot"}
    for step in ("rnr", "follow_up", "package_sent", "appointment", "follow_up", "office_visit"):
        ex.ok("POST", f"/leads/{lead}/stage", {"stage": step})
        assert stage(ex, lead) == step
    ex.refused(400, "POST", f"/leads/{lead}/stage", {"stage": "re_request"})  # a Sale stage
    ex.refused(400, "POST", f"/leads/{lead}/stage", {"stage": "won"})
    ex.refused(403, "POST", f"/leads/{lead}/close-deal", {"amount": 100})  # no "deals.close"
    seller.refused(404, "GET", f"/leads/{lead}")  # Sale does not see Pre-sale leads

    # Send to Sale: Sale sees it, the Pre-sale executive does not any more
    assert "cannot do this work" in ex.refused(400, "POST", f"/leads/{lead}/to-sale", {"owner_id": acme.manager.id})
    ex.ok("POST", f"/leads/{lead}/to-sale", {"owner_id": seller.id, "note": "Appointment on Monday"})
    moved = seller.ok("GET", f"/leads/{lead}")
    assert moved["track"] == "sale" and moved["stage"] == "new_appointment" and moved["owner_id"] == seller.id
    assert moved["presale_owner_name"] == "Esha Executive"
    ex.refused(404, "GET", f"/leads/{lead}")
    seller.refused(409, "POST", f"/leads/{lead}/to-sale", {})
    for step in ("sale_office_visit", "re_request", "re_planning", "re_client", "land_visit", "projects_visit"):
        seller.ok("POST", f"/leads/{lead}/stage", {"stage": step})
    for step in ("deal_close", "accountant_approval", "revision", "new_lead"):
        seller.refused(400, "POST", f"/leads/{lead}/stage", {"stage": step})

    # Deal Close with the amount, then the accountant
    seller.refused(409, "POST", f"/leads/{lead}/to-accountant")  # not closed yet
    seller.refused(400, "POST", f"/leads/{lead}/close-deal", {"amount": 0})
    seller.ok("POST", f"/leads/{lead}/close-deal", {"amount": 4250000, "notes": "Signed"})
    closed = seller.ok("GET", f"/leads/{lead}")
    assert closed["stage"] == "deal_close" and closed["value"] == 4250000 and closed["deal"]["amount"] == 4250000
    accountant.refused(409, "POST", f"/leads/{lead}/accountant", {"approve": True})  # not sent yet
    seller.ok("POST", f"/leads/{lead}/to-accountant")
    assert [d["lead_id"] for d in accountant.ok("GET", "/reminders")["deals"]] == [lead]
    assert lead in [d["lead_id"] for d in owner.ok("GET", "/dashboard")["approvals"]]
    assert seller.ok("GET", "/reminders")["deals"] == []
    seller.refused(409, "POST", f"/leads/{lead}/stage", {"stage": "re_client"})  # waiting for the accountant
    seller.refused(409, "POST", f"/leads/{lead}/close-deal", {"amount": 1})
    seller.refused(403, "POST", f"/leads/{lead}/accountant", {"approve": True})

    # Sent back for revision, closed again, approved
    accountant.refused(400, "POST", f"/leads/{lead}/accountant", {"approve": False})  # needs a reason
    accountant.ok("POST", f"/leads/{lead}/accountant", {"approve": False, "note": "Advance not received"})
    back = seller.ok("GET", f"/leads/{lead}")
    assert back["stage"] == "revision" and back["revision"]["note"] == "Advance not received"
    seller.ok("POST", f"/leads/{lead}/close-deal", {"amount": 4200000})
    seller.ok("POST", f"/leads/{lead}/to-accountant")
    f = seller.ok("POST", f"/leads/{lead}/followups", {"kind": "call", "due_at": moment(days=1)})["followup_id"]
    accountant.ok("POST", f"/leads/{lead}/accountant", {"approve": True, "note": "Advance received"})
    done = seller.ok("GET", f"/leads/{lead}")
    assert done["stage"] == "won" and done["value"] == 4200000 and done["won"]["closed_by_name"] == "Sami Seller"
    assert seller.ok("GET", f"/followups?lead_id={lead}&state=pending")["total"] == 0  # closed with the deal
    assert seller.ok("GET", "/followups", params={"state": "all", "lead_id": lead})["rows"][0]["followup_id"] == f

    # A closed deal cannot be changed, until it is opened again
    seller.refused(409, "PUT", f"/leads/{lead}/requirements", NEED)
    sales.refused(409, "POST", f"/leads/{lead}/lost", {"reason": "No budget"})
    seller.refused(403, "POST", f"/leads/{lead}/reopen", {"reason": "Mistake"})
    sales.ok("POST", f"/leads/{lead}/reopen", {"reason": "Customer asked for changes"})
    again = sales.ok("GET", f"/leads/{lead}")
    assert again["stage"] == "revision" and again["won"] is None and again["value"] == 4200000

    # Every step is on the timeline and in the audit log
    texts = " ".join(a["text"] for a in owner.ok("GET", f"/leads/{lead}/timeline?size=100")["rows"])
    for word in ("Added enquiry", "Qualified", "Moved from New Lead to RNR", "Sent to Sale, for Sami Seller", "Deal closed for Rs. 42,50,000",
                 "Sent to the accountant", "sent the deal back", "Project onboarded: Rs. 42,00,000", "Opened the deal again"):
        assert word in texts, word
    assert owner.ok("GET", "/audit?search=Project onboarded")["total"] >= 1


def test_lists_and_boxes_by_part(world):
    company = world.company()
    flow = Flow(company)
    a = flow.lead(name="Boxes A", budget_min=500000, budget_max=1000000)
    company.executive.ok("POST", f"/leads/{a}/stage", {"stage": "rnr"})
    flow.lead(name="Boxes B", budget_min=500000, budget_max=2000000)
    c = flow.to_sale(flow.lead(name="Boxes C", budget_max=3000000))
    company.db.followups.insert_one({"followup_id": "fup_x", "lead_id": c, "status": "pending", "due_at": moment(days=2)})
    pre = company.owner.ok("GET", "/leads/summary", params={"track": "presale"})
    counts = {s["stage"]: s["count"] for s in pre["stages"]}
    assert pre["total"] == 2 and counts["rnr"] == 1 and counts["new_lead"] == 1 and "won" not in counts and "lost" in counts
    sale = company.owner.ok("GET", "/leads/summary", params={"track": "sale"})
    assert sale["total"] == 1 and sale["value"] == 3000000 and [s["stage"] for s in sale["stages"]][-2:] == ["won", "lost"]
    rows = company.owner.ok("GET", "/leads", params={"track": "sale"})["rows"]
    assert [r["name"] for r in rows] == ["Boxes C"] and rows[0]["next_followup_at"]
    assert company.owner.ok("GET", "/leads", params={"track": "presale", "stage": "rnr"})["total"] == 1
    columns = [c["stage"] for c in company.owner.ok("GET", "/leads/board", params={"track": "presale"})]
    assert columns[0] == "new_lead" and columns[-1] == "lost"
    # Each role sees its own part
    assert company.sales.ok("GET", "/leads")["total"] == 1 and company.manager.ok("GET", "/leads")["total"] == 2
    assert list(company.sales.ok("GET", "/dashboard")["pipelines"]) == ["sale"]
    assert list(company.owner.ok("GET", "/dashboard")["pipelines"]) == ["presale", "sale"]
    # A sales person adds a lead straight into Sale
    made = company.sales.ok("POST", "/leads", lead_body(name="Walk in"))["lead_id"]
    assert company.sales.ok("GET", f"/leads/{made}")["stage"] == "new_appointment"
    company.sales.refused(403, "POST", "/leads", lead_body(track="presale"))


def test_old_leads_are_moved_to_the_new_stages(world):
    from presale.upgrade import upgrade
    company = world.company()
    db = company.db
    old = [("enquiry", None), ("requirements", None), ("proposal", None), ("won", "quotation"), ("lost", "estimation"), ("lost", "qualified")]
    for i, (step, before) in enumerate(old):
        db.leads.insert_one({"lead_id": f"old_{i}", "number": f"LD-9{i:03d}", "name": f"Old {i}", "phone": "1", "stage": step,
                             "stage_before_close": before, "archived": False, "owner_id": company.owner.id, "created_at": moment(),
                             "value": 0, "stage_history": []})
    record = world.pdb.companies.find_one({"company_id": company.record["company_id"]}, {"_id": 0})
    record.pop("leads_version", None)
    world.client.portal.call(upgrade, record)
    found = {d["lead_id"]: (d["track"], d["stage"], d.get("stage_before_close")) for d in db.leads.find({"lead_id": {"$regex": "^old_"}})}
    assert found == {"old_0": ("presale", "new_lead", None), "old_1": ("presale", "new_lead", None), "old_2": ("sale", "re_client", None),
                     "old_3": ("sale", "won", "sale_follow_up"), "old_4": ("sale", "lost", "re_planning"),
                     "old_5": ("presale", "lost", "new_lead")}


def test_permissions_saved_before_get_the_new_ones(world):
    from presale.access import role_permissions
    company = {"role_permissions": {"presales_executive": ["leads.create"]}}
    assert role_permissions(company, "presales_executive") == {"leads.create", "presale.view"}
    assert role_permissions({**company, "permissions_version": 2}, "presales_executive") == {"leads.create"}

def test_visit_estimate_proposal_quotation(acme):
    """These pages are out of the menu for now; the server keeps them working."""
    ex, manager, engineer, sales = acme.executive, acme.manager, acme.engineer, acme.sales
    lead = ex.ok("POST", "/leads", lead_body(name="Documents Flow"))["lead_id"]
    assert "Answer these first" in ex.refused(400, "POST", f"/leads/{lead}/qualification", {"answers": {"budget": "o1"}, "decision": "qualified"})
    ex.ok("POST", f"/leads/{lead}/qualification", {"answers": GOOD, "decision": "qualified"})
    ex.ok("PUT", f"/leads/{lead}/requirements", NEED)

    # Site visit by the engineer, who can open the lead only after getting the visit
    engineer.refused(404, "GET", f"/leads/{lead}")
    visit = ex.ok("POST", f"/leads/{lead}/visits", {"scheduled_at": moment(hours=2), "assigned_to": engineer.id})["visit_id"]
    assert engineer.ok("GET", f"/leads/{lead}")["name"] == "Documents Flow"
    ex.refused(403, "PUT", f"/visits/{visit}/report", {"visited_at": moment(minutes=-5), "findings": "Not my visit"})
    added = engineer.call("POST", f"/visits/{visit}/photos?caption=Front", files={"file": ("a.jpg", photo(), "image/jpeg")})
    assert added.status_code == 200, added.text
    shown = engineer.call("GET", f"/files/{added.json()['file_id']}")
    assert shown.headers["content-type"] == "image/jpeg" and shown.content[:2] == b"\xff\xd8"
    engineer.ok("PUT", f"/visits/{visit}/report", {"visited_at": moment(minutes=-5), "soil": "red", "water": "yes", "findings": "Flat plot, good road."})

    # BOQ and estimate
    manager.ok("POST", f"/leads/{lead}/assign", {"estimator_id": engineer.id})
    est = engineer.ok("POST", f"/leads/{lead}/estimates", {"mode": "smart"})["estimate_id"]
    data = engineer.ok("GET", f"/estimates/{est}")
    assert len(data["sections"]) > 8 and 1500 < data["totals"]["per_sqft"] < 3000
    engineer.refused(403, "POST", f"/estimates/{est}/decision", {"approve": True})
    ex.refused(409, "POST", f"/leads/{lead}/proposals", {})  # no approved estimate yet
    engineer.ok("POST", f"/estimates/{est}/submit")
    manager.refused(400, "POST", f"/estimates/{est}/decision", {"approve": False})  # needs a reason
    manager.ok("POST", f"/estimates/{est}/decision", {"approve": False, "note": "Add a compound wall"})
    assert engineer.ok("GET", f"/estimates/{est}")["review_note"] == "Add a compound wall"
    engineer.ok("POST", f"/estimates/{est}/submit")
    manager.ok("POST", f"/estimates/{est}/decision", {"approve": True})

    # Proposal
    pro = ex.ok("POST", f"/leads/{lead}/proposals", {})["proposal_id"]
    text = ex.ok("GET", f"/proposals/{pro}")
    assert "1,800 sqft over 2 floors at Chennai" in text["understanding"] and "Pooja room" in text["understanding"]
    assert text["price"]["total"] == data["totals"]["total"]
    ex.ok("POST", f"/proposals/{pro}/submit")
    ex.refused(403, "POST", f"/proposals/{pro}/decision", {"approve": True})
    ex.refused(409, "POST", f"/proposals/{pro}/sent", {"channel": "email"})  # not approved yet
    manager.ok("POST", f"/proposals/{pro}/decision", {"approve": True})
    ex.ok("POST", f"/proposals/{pro}/sent", {"channel": "whatsapp"})

    # Quotation with a discount inside the limit, in Sale
    ex.ok("POST", f"/leads/{lead}/to-sale", {"owner_id": sales.id})
    quo = sales.ok("POST", f"/leads/{lead}/quotations", {})["quotation_id"]
    q = sales.ok("GET", f"/quotations/{quo}")
    keys = ("revision", "title", "detail", "extras", "gst_pct", "valid_until", "payment_schedule", "terms")
    saved = sales.ok("PUT", f"/quotations/{quo}", {**{k: q[k] for k in keys}, "discount_type": "percent", "discount_value": 4})
    t = saved["totals"]
    assert t["discount"] == round(t["subtotal"] * 0.04, 2) and t["total"] == round(t["taxable"] + t["gst"])
    sales.ok("POST", f"/quotations/{quo}/submit")
    sales.ok("POST", f"/quotations/{quo}/decision", {"approve": True})
    sales.ok("POST", f"/quotations/{quo}/sent", {"channel": "email"})
    assert sales.ok("GET", f"/leads/{lead}")["value"] == t["total"]

    # Follow-ups
    f = sales.ok("POST", f"/leads/{lead}/followups", {"kind": "call", "due_at": moment(hours=-1)})["followup_id"]
    assert any(r["followup_id"] == f and r["state"] == "overdue" for r in sales.ok("GET", "/reminders")["followups"])
    sales.ok("POST", f"/followups/{f}/done", {"outcome": "Customer agrees", "next": {"kind": "meeting", "due_at": moment(days=2)}})
    sales.refused(409, "POST", f"/followups/{f}/done", {"outcome": "Again"})


def test_lost_deal_needs_a_listed_reason(acme, flow):
    lead = flow.lead()
    acme.executive.refused(400, "POST", f"/leads/{lead}/lost", {"reason": "Because"})
    acme.executive.ok("POST", f"/leads/{lead}/lost", {"reason": "Price too high", "competitor": "Other Builder"})
    assert acme.executive.ok("GET", f"/leads/{lead}")["lost"]["competitor"] == "Other Builder"
    # In Sale only a person who may close deals can mark it lost
    other = flow.to_sale(flow.lead(), acme.seller)
    acme.sales.ok("POST", f"/leads/{other}/lost", {"reason": "No budget"})
    acme.sales.ok("POST", f"/leads/{other}/reopen", {"reason": "Called back"})
    assert acme.sales.ok("GET", f"/leads/{other}")["stage"] == "new_appointment"

def test_old_stages_are_not_accepted(acme, flow):
    lead = flow.lead()
    for old in ("enquiry", "qualified", "estimation", "quotation", "lost"):
        acme.executive.refused(400, "POST", f"/leads/{lead}/stage", {"stage": old})

def test_disqualified_lead_keeps_its_stage(acme, flow):
    lead = flow.lead()
    acme.executive.ok("POST", f"/leads/{lead}/qualification", {"answers": GOOD, "decision": "qualified"})
    acme.executive.ok("POST", f"/leads/{lead}/stage", {"stage": "follow_up"})
    r = acme.executive.ok("POST", f"/leads/{lead}/qualification", {"answers": {"budget": "o4"}, "decision": "disqualified"})
    assert r["rating"] == "cold" and stage(acme.executive, lead) == "follow_up"

def test_duplicate_phone(acme, flow):
    body = lead_body(phone="+91 98765 43210")
    acme.executive.ok("POST", "/leads", body)
    assert "already on LD-" in acme.manager.refused(409, "POST", "/leads", {**body, "phone": "9876543210"})
    hidden = acme.sales.refused(409, "POST", "/leads", {**body, "phone": "98765 43210"})  # Sale cannot open Pre-sale leads
    assert "another person" in hidden and "Ravi" not in hidden
    acme.sales.ok("POST", "/leads", {**body, "allow_duplicate": True})

def test_estimate_versions_and_two_people_saving(acme, flow):
    lead, est = flow.estimated(approve=False)
    e = acme.engineer.ok("GET", f"/estimates/{est}")
    keys = ("title", "quality", "area_sqft", "overhead_pct", "contingency_pct", "profit_pct", "gst_pct")
    body = {**{k: e[k] for k in keys}, "revision": 1, "sections": [{"name": "Work", "items": [
        {"description": "Wall", "unit": "cum", "nos": 2, "length": 10, "breadth": 0.23, "height": 3, "material_rate": 4000, "labour_rate": 1000}]}]}
    saved = acme.engineer.ok("PUT", f"/estimates/{est}", body)
    assert saved["sections"][0]["items"][0]["quantity"] == 13.8 and saved["revision"] == 2
    assert "Somebody else changed" in acme.engineer.refused(409, "PUT", f"/estimates/{est}", body)
    acme.engineer.ok("POST", f"/estimates/{est}/submit")
    acme.manager.ok("POST", f"/estimates/{est}/decision", {"approve": True})
    assert "new version" in acme.engineer.refused(409, "PUT", f"/estimates/{est}", {**body, "revision": 2})
    second = acme.engineer.ok("POST", f"/estimates/{est}/version")["estimate_id"]
    acme.engineer.refused(409, "POST", f"/estimates/{est}/version")  # version 2 is still open
    acme.engineer.ok("POST", f"/estimates/{second}/submit")
    acme.manager.ok("POST", f"/estimates/{second}/decision", {"approve": True})
    versions = acme.manager.ok("GET", f"/estimates/{second}")["versions"]
    assert [(v["version"], v["status"]) for v in versions] == [(2, "approved"), (1, "superseded")]


def test_proposal_versions_compare(acme, flow):
    lead, _ = flow.estimated()
    ex = acme.executive
    one = ex.ok("POST", f"/leads/{lead}/proposals", {})["proposal_id"]
    ex.ok("POST", f"/proposals/{one}/submit")
    acme.manager.ok("POST", f"/proposals/{one}/decision", {"approve": True})
    ex.ok("POST", f"/proposals/{one}/sent", {"channel": "email"})
    two = ex.ok("POST", f"/proposals/{one}/version")["proposal_id"]
    p = ex.ok("GET", f"/proposals/{two}")
    keys = ("revision", "intro", "understanding", "inclusions", "exclusions", "deliverables", "timeline", "terms", "price_mode", "valid_until")
    ex.ok("PUT", f"/proposals/{two}", {**{k: p[k] for k in keys}, "title": "Better proposal", "scope": [*p["scope"][1:], "Solar panels"]})
    changes = {c["part"]: c for c in ex.ok("GET", f"/proposals/compare?a={one}&b={two}")["changes"]}
    assert changes["Title"]["new"] == "Better proposal"
    assert changes["Scope of work"]["added"] == ["Solar panels"] and len(changes["Scope of work"]["removed"]) == 1
    # The first one stays with the customer until the second is sent
    assert ex.ok("GET", f"/proposals/{one}")["status"] == "sent"
    ex.ok("POST", f"/proposals/{two}/submit")
    acme.manager.ok("POST", f"/proposals/{two}/decision", {"approve": True})
    ex.ok("POST", f"/proposals/{two}/sent", {"channel": "email"})
    assert ex.ok("GET", f"/proposals/{one}")["status"] == "superseded"


def test_quotation_discount_limit_and_comparison(acme, flow):
    lead, est = flow.estimated()
    small = flow.quotation(lead, est, send=False, option="Basic", discount_value=12)
    acme.sales.ok("POST", f"/quotations/{small}/submit")
    assert "Only the Business Owner" in acme.sales.refused(403, "POST", f"/quotations/{small}/decision", {"approve": True})
    acme.owner.ok("POST", f"/quotations/{small}/decision", {"approve": True})
    full = flow.quotation(lead, est, send=False, option="With lift", extras=[{"description": "Home lift", "amount": 900000}])
    table = acme.sales.ok("GET", f"/quotations/compare?ids={small},{full}")
    assert [q["lowest"] for q in table["quotations"]] == [True, False]
    assert {s["name"]: s["amounts"] for s in table["sections"]}["Extra: Home lift"] == [None, 900000]
    other, est2 = flow.estimated()
    third = flow.quotation(other, est2, send=False)
    acme.sales.refused(400, "GET", f"/quotations/compare?ids={small},{third}")


def test_expired_quotation_gets_a_new_date(acme, flow):
    lead, est = flow.estimated()
    quo = flow.quotation(lead, est)
    acme.db.quotations.update_one({"quotation_id": quo}, {"$set": {"valid_until": "2020-01-01"}})
    newer = acme.sales.ok("POST", f"/quotations/{quo}/version")["quotation_id"]
    assert acme.sales.ok("GET", f"/quotations/{newer}")["valid_until"] > "2026"

def test_site_visit_can_be_made_a_must(world):
    company = world.company()
    from tests_presale.conftest import Flow
    settings = company.owner.ok("GET", "/settings")
    body = {k: settings[k] for k in ("company", "sources", "lost_reasons", "scoring", "estimate", "quotation", "proposal")}
    company.owner.ok("PUT", "/settings", {**body, "require_site_visit": True})
    lead = Flow(company).qualified()
    assert "site visit" in company.engineer.refused(409, "POST", f"/leads/{lead}/estimates", {"mode": "smart"})


def test_numbers_do_not_repeat(acme):
    numbers = [d["number"] for d in acme.db.leads.find({}, {"number": 1})]
    assert len(numbers) == len(set(numbers)) and all(re.fullmatch(r"LD-\d{4}", n) for n in numbers)


def test_dashboard_and_reports(world):
    company = world.company()
    flow = Flow(company)
    won = flow.onboarded(flow.lead(source="Referral"), amount=4000000)
    lost = flow.lead(source="Website")
    company.executive.ok("POST", f"/leads/{lost}/lost", {"reason": "No budget"})
    flow.lead(company.manager, budget_max=5000000)
    board = company.owner.ok("GET", "/dashboard")
    assert board["kpis"]["open_leads"] == 1 and board["kpis"]["pipeline_value"] == 5000000
    assert board["kpis"]["conversion_pct"] == 50 and board["kpis"]["won_this_month"] == 1
    assert board["months"][-1]["enquiries"] == 3 and len(board["months"]) == 6
    deal = company.owner.ok("GET", f"/leads/{won}")["value"]
    assert deal == 4000000 and board["months"][-1]["won"] == 1 and board["months"][-1]["won_value"] == deal and board["won_value_before"] == 0
    assert board["weeks"][-1]["value"] == 5000000 and board["weeks"][0]["value"] == 0 and len(board["weeks"]) == 13
    assert sum(board["ratings"].values()) == 1 and board["kpis"]["won"] == 1 and board["kpis"]["lost"] == 1
    assert {s["stage"]: s["count"] for s in board["pipelines"]["presale"]}["new_lead"] == 1
    # Older leads land in their own month and week, also after they are closed.
    company.db.leads.update_one({"lead_id": won}, {"$set": {"created_at": moment(days=-200), "closed_at": moment(days=-10)}})
    year = company.owner.ok("GET", "/dashboard?months=12")
    assert len(year["months"]) == 12 and sum(m["enquiries"] for m in year["months"]) == 3 and sum(m["won_value"] for m in year["months"]) == deal
    assert year["weeks"][0]["value"] == deal and year["weeks"][-1]["value"] == 5000000
    company.owner.refused(422, "GET", "/dashboard?months=13")
    assert company.executive.ok("GET", "/dashboard")["kpis"]["open_leads"] == 0  # the open one is the manager's
    report = company.owner.ok("GET", "/reports")
    assert report["summary"]["leads"] == 3 and report["summary"]["won"] == 1
    funnel = {f["stage"]: f["count"] for f in report["funnel"]}
    assert funnel == {"new_lead": 3, "appointment": 1, "new_appointment": 1, "deal_close": 1, "won": 1}
    assert {s["name"]: s["won"] for s in report["sources"]}["Referral"] == 1
    assert report["lost_reasons"][0]["name"] == "No budget"
    assert company.owner.ok("GET", "/reports?start=2020-01-01&end=2020-02-01")["summary"]["leads"] == 0
    sheet = company.owner.call("GET", "/reports/export")
    assert sheet.status_code == 200 and "Referral" in sheet.text
    board = {c["stage"]: c["count"] for c in company.owner.ok("GET", "/leads/board")}
    assert board["won"] == 1 and board["lost"] == 1 and board["new_lead"] == 1

def test_list_search_filter_pages(acme, flow):
    for i in range(3):
        flow.lead(acme.manager, name=f"Pagetest (a+b) {i}", source="Exhibition")
    found = acme.manager.ok("GET", "/leads", params={"search": "(a+b)", "size": 2})
    assert found["total"] == 3 and len(found["rows"]) == 2
    assert len(acme.manager.ok("GET", "/leads", params={"search": "(a+b)", "size": 2, "page": 2})["rows"]) == 1
    assert acme.manager.ok("GET", "/leads", params={"source": "Exhibition", "search": "Pagetest"})["total"] == 3
    assert acme.manager.ok("GET", "/leads", params={"search": ".*"})["total"] == 0  # text, not a pattern


def test_sample_data_for_a_demo_company(world):
    import pytest
    from presale import store
    from presale.demo_data import CALLS, LEADS, NotPossible, fill

    company = world.company(manual=True)  # demo companies are opened by hand, with an email
    email = company.owner.user["email"]
    fill_now = world.client.portal.call
    with pytest.raises(NotPossible, match="not a demo company"):
        fill_now(fill, email)
    world.pdb.companies.update_one({"company_id": company.record["company_id"]}, {"$set": {"name": "Demo Builders"}})

    # When a step fails, nothing is left behind and the clock is right again.
    import presale.demo_data as demo
    good, demo.CALLS = demo.CALLS, [("Nobody", "call", 1, "")]
    with pytest.raises(KeyError):
        fill_now(fill, email)
    demo.CALLS = good
    assert company.db.leads.count_documents({}) == 0 and world.pdb.users.count_documents({"company_id": company.record["company_id"]}) == 7
    assert abs((store.now() - datetime.now(timezone.utc)).total_seconds()) < 5

    assert fill_now(fill, email)["leads"] == len(LEADS)
    with pytest.raises(NotPossible, match="already has leads"):
        fill_now(fill, email)

    owner = company.owner
    board = owner.ok("GET", "/dashboard?months=12")
    wanted = [row[9] for row in LEADS]
    assert board["kpis"]["won"] == wanted.count("won") and board["kpis"]["lost"] == sum(w.startswith("lost") for w in wanted)
    used = {s["stage"] for part in board["pipelines"].values() for s in part if s["count"]}
    assert used == {w for w in wanted if w != "won" and not w.startswith("lost")} and all(board["ratings"].values())
    assert sorted(a["name"] for a in board["approvals"]) == ["Naveen Raj", "Revathi Mohan"]
    assert board["kpis"]["overdue"] == 2
    assert company.db.followups.count_documents({"status": "pending"}) == len(CALLS)
    # Real history: in order, in the past, and the totals are the ones the app works out.
    for lead in company.db.leads.find({}):
        times = [h["at"] for h in lead["stage_history"]]
        assert times == sorted(times) and times[-1] <= store.now_iso() and lead["created_at"] <= times[0]
    won = company.db.leads.find_one({"name": "Suresh Kumar"})
    assert won["stage"] == "won" and won["track"] == "sale" and won["value"] == 5390000  # 55 lakh less 2%
    texts = [a["text"] for a in owner.ok("GET", f"/leads/{won['lead_id']}/timeline", params={"size": 100})["rows"]]
    assert texts[0] == "Project onboarded: Rs. 53,90,000"
    assert texts.index("Finished a follow-up (call)") < texts.index("Planned a follow-up for Divya Nair")  # newest first
    # The sample people can sign in, each with their own role.
    assert world.login(f"engineer.{email}").user["role"] == "estimation_engineer"
