"""Creation: a company designs its workspace, applies it, and can go back to an earlier version."""
import pytest

from tests_presale.conftest import lead_body


@pytest.fixture(scope="module")
def co(world):
    return world.company()  # its own company: the designs here must not change the others


def design_of(owner):
    data = owner.ok("GET", "/workspace")
    return data["draft"] or data["applied"], data


def apply(owner, design, note=""):
    return owner.ok("POST", "/workspace/apply", {**design, "note": note})


def section(design, key):
    return next(s for s in design["sections"] if s["key"] == key)


def test_only_the_designer_may_open_creation(co):
    co.executive.refused(403, "GET", "/workspace")
    co.sales.refused(403, "POST", "/workspace/apply", {})
    design, data = design_of(co.owner)
    assert data["version"] == 0 and {c["key"] for c in data["catalog"]} >= {"presale", "sale", "followups", "visits", "creation"}
    # Before any design, the menu is as it always was: the document pages are off, the rest on.
    menu = {s["key"]: s["enabled"] for s in co.executive.ok("GET", "/options")["workspace"]["sections"]}
    assert menu["presale"] and menu["followups"] and not menu["quotations"]


def test_rename_reorder_and_stages(co):
    owner, ex = co.owner, co.executive
    design, _ = design_of(owner)
    section(design, "presale")["label"] = "Enquiries"
    design["sections"].insert(1, design["sections"].pop([s["key"] for s in design["sections"]].index("visits")))
    stages = design["stages"]["presale"]
    stages[1]["label"], stages[1]["color"] = "Not picking up", "#123abc"
    stages.insert(2, {"key": "cs_plotcheck", "label": "Plot check", "color": "#0f766e", "enabled": True})
    done = apply(owner, design, "First design")
    assert done["version"] == 1

    ws = ex.ok("GET", "/options")["workspace"]
    assert [s["key"] for s in ws["sections"]][:2] == ["dashboard", "visits"]
    assert section(ws, "presale")["label"] == "Enquiries"
    keys = [s["key"] for s in ws["stages"]["presale"]]
    assert keys[:3] == ["new_lead", "rnr", "cs_plotcheck"]

    # The own stage is a real stage: a lead can be moved there, and lists and the board show it.
    lead = ex.ok("POST", "/leads", lead_body(name="Stage Lead"))["lead_id"]
    ex.ok("POST", f"/leads/{lead}/stage", {"stage": "cs_plotcheck"})
    assert ex.ok("GET", f"/leads/{lead}")["stage"] == "cs_plotcheck"
    board = ex.ok("GET", "/leads/board", params={"track": "presale"})
    column = next(c for c in board if c["stage"] == "cs_plotcheck")
    assert column["name"] == "Plot check" and column["count"] == 1
    assert any(r["lead_id"] == lead for r in ex.ok("GET", "/leads", params={"stage": "open", "track": "presale"})["rows"])

    # It cannot be switched off while a lead is in it; once the lead moves on, it can.
    design, _ = design_of(owner)
    next(s for s in design["stages"]["presale"] if s["key"] == "cs_plotcheck")["enabled"] = False
    assert "Move them" in owner.refused(409, "POST", "/workspace/apply", design)
    ex.ok("POST", f"/leads/{lead}/stage", {"stage": "follow_up"})
    assert apply(owner, design)["version"] == 2
    ex.refused(400, "POST", f"/leads/{lead}/stage", {"stage": "cs_plotcheck"})

    # Locked stages keep their rules.
    design, _ = design_of(owner)
    next(s for s in design["stages"]["sale"] if s["key"] == "deal_close")["enabled"] = False
    assert "own rules" in owner.refused(400, "POST", "/workspace/apply", design)


def test_section_off_keeps_the_data(co):
    owner, ex = co.owner, co.executive
    lead = ex.ok("POST", "/leads", lead_body(name="Visit Lead"))["lead_id"]
    ex.ok("POST", f"/leads/{lead}/followups", {"due_at": "2030-01-01T10:00:00+05:30", "kind": "call", "notes": "Call back"})
    design, _ = design_of(owner)
    section(design, "followups")["enabled"] = False
    apply(owner, design)
    r = ex.call("GET", "/followups")
    assert r.status_code == 403 and r.json()["detail"]["code"] == "section_off"
    ex.refused(403, "POST", f"/leads/{lead}/followups", {"due_at": "2030-01-02T10:00:00+05:30", "kind": "call"})
    assert "followups.manage" not in ex.ok("GET", "/auth/me")["permissions"]
    assert co.db.followups.count_documents({"lead_id": lead}) == 1  # nothing deleted

    section(design, "followups")["enabled"] = True
    apply(owner, design)
    assert any(f["lead_id"] == lead for f in ex.ok("GET", "/followups", params={"state": "all"})["rows"])

    # Leads need one of the two pipelines; the fixed sections stay on.
    section(design, "presale")["enabled"] = section(design, "sale")["enabled"] = False
    assert "Pre-sale or Sale" in owner.refused(400, "POST", "/workspace/apply", design)
    section(design, "presale")["enabled"] = section(design, "sale")["enabled"] = True
    section(design, "settings")["enabled"] = False
    owner.refused(400, "POST", "/workspace/apply", design)


def test_lead_fields_required_and_versions(co):
    owner, ex = co.owner, co.executive
    design, _ = design_of(owner)
    design["lead_fields"].append({"label": "Plot facing", "field_type": "dropdown", "options": ["East", "North"], "required": True})
    first = apply(owner, design)["version"]
    facing = next(f for f in ex.ok("GET", "/lead-fields") if f["label"] == "Plot facing")
    assert facing["required"]
    assert "Fill in Plot facing" in ex.refused(400, "POST", "/leads", lead_body(name="No Facing"))
    lead = ex.ok("POST", "/leads", lead_body(name="East Lead", custom_fields={facing["field_id"]: "East"}))["lead_id"]

    # The field goes; the lead keeps its value; restoring the version brings the field back with it.
    design, _ = design_of(owner)
    design["lead_fields"] = [f for f in design["lead_fields"] if f["label"] != "Plot facing"]
    apply(owner, design)
    assert all(f["label"] != "Plot facing" for f in ex.ok("GET", "/lead-fields"))
    restored = owner.ok("POST", f"/workspace/versions/{first}/restore")
    assert restored["version"] == first + 2
    back = next(f for f in ex.ok("GET", "/lead-fields") if f["label"] == "Plot facing")
    assert back["field_id"] == facing["field_id"]
    assert ex.ok("GET", f"/leads/{lead}")["custom_fields"][facing["field_id"]] == "East"

    history = owner.ok("GET", "/workspace/versions")
    assert history["current"] == restored["version"] and history["versions"][0]["restored_from"] == first
    assert any(a["action"] == "workspace.applied" for a in owner.ok("GET", "/audit")["rows"])


def test_draft_is_kept_until_applied(co):
    owner = co.owner
    design, data = design_of(owner)
    section(design, "reports")["label"] = "Numbers"
    owner.ok("PUT", "/workspace/draft", design)
    again = owner.ok("GET", "/workspace")
    assert section(again["draft"], "reports")["label"] == "Numbers"
    assert section(co.executive.ok("GET", "/options")["workspace"], "reports")["label"] == "Reports"
    owner.ok("DELETE", "/workspace/draft")
    assert owner.ok("GET", "/workspace")["draft"] is None


def test_other_companies_are_not_touched(co, zeta):
    design, _ = design_of(co.owner)
    section(design, "sale")["label"] = "Closing"
    apply(co.owner, design)
    assert section(zeta.owner.ok("GET", "/options")["workspace"], "sale")["label"] == "Sale"


# ==================== The first setup of a new company ====================

def test_new_company_sets_itself_up(world):
    owner, business, _ = world.signup()
    assert owner.ok("GET", "/workspace/setup") == {"open": True}
    design, _ = design_of(owner)
    section(design, "sale")["enabled"] = False
    section(design, "audit")["enabled"] = section(design, "estimates")["enabled"] = True
    section(design, "reports")["enabled"] = False
    next(s for s in design["stages"]["presale"] if s["key"] == "new_rnr")["enabled"] = False
    design["lead_fields"].append({"label": "Plot facing", "field_type": "text"})

    # The important sections are not a choice.
    section(design, "people")["enabled"] = False
    owner.refused(400, "POST", "/workspace/setup", design)
    assert owner.ok("GET", "/workspace/setup") == {"open": True}
    section(design, "people")["enabled"] = True

    assert owner.ok("POST", "/workspace/setup", design)["version"] == 1
    ws = owner.ok("GET", "/options")["workspace"]
    assert ws["full_menu"] and section(ws, "audit")["enabled"] and section(ws, "estimates")["enabled"]
    assert not section(ws, "sale")["enabled"] and not section(ws, "reports")["enabled"]
    assert any(f["label"] == "Plot facing" for f in owner.ok("GET", "/lead-fields"))

    # Only once. After that Creation changes it, and the menu stays complete.
    assert owner.ok("GET", "/workspace/setup") == {"open": False}
    assert "already done" in owner.refused(409, "POST", "/workspace/setup", design)
    design, _ = design_of(owner)
    apply(owner, design)
    assert owner.ok("GET", "/options")["workspace"]["full_menu"]

    # Without Sale, a lead cannot be sent where nobody would see it.
    lead = owner.ok("POST", "/leads", lead_body())["lead_id"]
    assert "switched off" in owner.refused(409, "POST", f"/leads/{lead}/to-sale", {})


def test_setup_can_be_skipped(world):
    owner, _, _ = world.signup()
    design, _ = design_of(owner)
    owner.ok("PUT", "/workspace/draft", design)
    owner.ok("POST", "/workspace/setup/skip")
    assert owner.ok("GET", "/workspace/setup") == {"open": False}
    data = owner.ok("GET", "/workspace")
    assert data["version"] == 0 and data["draft"] is None


def test_setup_is_only_for_new_companies_and_their_owner(world):
    old = world.company()
    old.manager.refused(403, "GET", "/workspace/setup")
    # A company from before this setup existed has no mark, so it is never asked.
    world.pdb.companies.update_one({"company_id": old.record["company_id"]}, {"$unset": {"setup_open": ""}})
    assert old.owner.ok("GET", "/workspace/setup") == {"open": False}
    old.owner.refused(409, "POST", "/workspace/setup", design_of(old.owner)[0])
    assert old.owner.ok("GET", "/options")["workspace"]["full_menu"] is False
