"""The lead form of the old Pre-Sales: address, city, state, and the company's custom fields."""
from tests_presale.conftest import lead_body


def fields_of(person):
    return {f["label"]: f for f in person.ok("GET", "/lead-fields")}


def test_default_fields_and_values(acme):
    ex = acme.executive
    fields = fields_of(ex)
    assert list(fields) == ["Budget Range", "Project Type", "Square Feet", "Expected Timeline", "Requirements"]
    assert ex.ok("GET", "/options")["lead_fields"][0]["label"] == "Budget Range"
    budget, timeline, need = fields["Budget Range"]["field_id"], fields["Expected Timeline"]["field_id"], fields["Requirements"]["field_id"]

    body = lead_body(name="Form Lead", address="12 Gandhi Street", city="Chennai", state="Tamil Nadu", project_type="", area_sqft=1500,
                     location="", custom_fields={budget: "50L - 1Cr", timeline: "3-6 months", need: "  Two floors  ", "unknown": "x"})
    lead = ex.ok("POST", "/leads", body)["lead_id"]
    saved = ex.ok("GET", f"/leads/{lead}")
    assert (saved["address"], saved["city"], saved["state"], saved["location"]) == ("12 Gandhi Street", "Chennai", "Tamil Nadu", "Chennai, Tamil Nadu")
    assert saved["custom_fields"] == {budget: "50L - 1Cr", timeline: "3-6 months", need: "Two floors"}
    assert saved["project_type"] == "" and saved["area_sqft"] == 1500

    # A choice that is not in the list is refused, a number field needs a number.
    assert "choose from the list" in ex.refused(400, "POST", "/leads", lead_body(custom_fields={budget: "Lots"}))

    # Changing keeps what is not on the form, and an old lead without the new fields saves.
    old = ex.ok("POST", "/leads", lead_body(name="Old Lead"))["lead_id"]
    before = ex.ok("GET", f"/leads/{old}")
    keep = {k: before[k] for k in ("name", "phone", "source", "project_type", "location", "area_sqft", "budget_min", "budget_max")}
    ex.ok("PUT", f"/leads/{old}", keep)
    assert ex.ok("GET", f"/leads/{old}")["location"] == "Chennai"


def test_manage_fields(acme):
    owner, ex = acme.owner, acme.executive
    ex.refused(403, "POST", "/lead-fields", {"label": "Plot size", "field_type": "number"})
    assert "at least one choice" in owner.refused(400, "POST", "/lead-fields", {"label": "Floors", "field_type": "dropdown", "options": []})
    plot = owner.ok("POST", "/lead-fields", {"label": "Plot size", "field_type": "number"})
    assert "already a field" in owner.refused(400, "POST", "/lead-fields", {"label": "plot size", "field_type": "text"})

    lead = ex.ok("POST", "/leads", lead_body(custom_fields={plot["field_id"]: "2400"}))["lead_id"]
    assert ex.ok("GET", f"/leads/{lead}")["custom_fields"] == {plot["field_id"]: 2400}
    assert "enter a number" in ex.refused(400, "POST", "/leads", lead_body(custom_fields={plot["field_id"]: "big"}))

    built_in = fields_of(owner)["Project Type"]["field_id"]
    assert "stays" in owner.refused(400, "DELETE", f"/lead-fields/{built_in}")
    owner.ok("DELETE", f"/lead-fields/{plot['field_id']}")
    assert "Plot size" not in fields_of(ex)
    assert "Project Type" in fields_of(ex)
