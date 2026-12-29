"""The client portal (routes/projects.py, /client-portal/...) against the company's own
project page (/projects/{id}/full-details): both must show the same figures, the client
sees only what was sent to them, and what they decide reaches the company side."""
import uuid

import pytest

from tests_presale.conftest import ERP_DB
from tests_presale.test_erp_client_logins import _call, _client_session, _session, _user


@pytest.fixture(scope="module")
def staff(world):
    admin = _user(world, "super_admin", "Asha Admin")
    return _session(world, admin["email"])


class Site:
    """A project with a signed-in client, and a little of everything on it."""

    def __init__(self, world, staff, fe_status="approved"):
        self.world, self.staff, self.db = world, staff, world.mongo[ERP_DB]
        self.id = f"p_{uuid.uuid4().hex[:8]}"
        self.client_user = _user(world, "client", "Ravi Client")
        self.token = _client_session(world, self.client_user["email"])
        self.db.projects.insert_one({
            "project_id": self.id, "name": "Green Villa", "client_name": "Ravi Client", "client_phone": "9840011111",
            "location": "Thiruporur", "status": "active", "total_value": 1, "client_user_id": self.client_user["user_id"],
            "current_stage": "ground_floor", "team": {"cre": "u_x"}, "internal_remark": "margin 22%",
            "created_at": "2026-12-02T00:00:00+00:00",
            "fe": {"status": fe_status, "revision": 1, "history": [{"action": "gm_reject", "reason": "margin too low"}]},
        })
        # Lines of the estimate stay "draft": the Final Estimate chain never changes that.
        self.many("scope_items", "scope_id", [{"item_name": "Civil work", "quantity": 1, "unit_rate": 6_000_000, "total_amount": 6_000_000, "workflow_status": "draft"},
                                              {"item_name": "Finishing", "quantity": 1, "unit_rate": 2_006_808, "total_amount": 2_006_808, "workflow_status": "draft"}])
        self.adds = self.many("additional_costs", "cost_id", [
            {"description": "Extra room", "estimated_amount": 758_418, "client_approval_status": "client_approved"},
            {"description": "Compound wall", "estimated_amount": 100_000, "client_approval_status": "pending_client"},
            {"description": "Lift", "estimated_amount": 900_000, "client_approval_status": "client_rejected"},
            {"description": "Not sent yet", "estimated_amount": 50_000}])
        self.deds = self.many("deductions", "deduction_id", [
            {"description": "Tiles by client", "amount": 40_000, "client_approval_status": "client_approved"},
            {"description": "Paint by client", "amount": 30_000, "client_approval_status": "pending_client"},
            {"description": "Draft deduction", "amount": 20_000, "approval_status": "gm_review"}])
        self.many("income", "income_id", [{"amount": 5_000_000, "status": "approved", "payment_date": "2026-12-03"},
                                          {"amount": 1_000_000, "payment_date": "2026-12-04"},
                                          {"amount": 400_000, "status": "cheque_bounced", "payment_date": "2026-12-05"},
                                          {"amount": 70_000, "status": "pending_approval", "payment_date": "2026-12-06"}])
        self.db.project_carry_forwards.insert_one({"project_id": self.id, "income_carry_forward": 676_204, "labour_carry_forward": 99})
        self.many("payment_stages", "stage_id", [
            {"stage_name": "Advance", "percentage": 10, "amount": 5, "amount_received": 0, "internal_notes": "chase him"},
            {"stage_name": "RAB-01 · Mason", "category": "labour", "amount": 9_999},
            {"stage_name": "Additional: Extra room", "is_addition": True, "amount": 758_418}])

    def many(self, collection, key, rows):
        rows = [{key: f"{key}_{uuid.uuid4().hex[:8]}", "project_id": self.id, "sort_order": i, **r} for i, r in enumerate(rows)]
        self.db[collection].insert_many([dict(r) for r in rows])
        return [r[key] for r in rows]

    def portal(self):
        r = _call(self.world, self.token, "GET", f"/client-portal/project/{self.id}")
        assert r.status_code == 200, r.text
        return r.json()

    def company(self):
        r = _call(self.world, self.staff, "GET", f"/projects/{self.id}/full-details")
        assert r.status_code == 200, r.text
        return r.json()

    def agrees(self):
        """The portal's figures, after checking them against the company's page."""
        mine, theirs = self.portal()["summary"], self.company()["summary"]
        for portal_key, company_key in (("scope_value", "scope_total"), ("additions_total", "additions_total"),
                                        ("deductions_total", "deductions_total"), ("total_income", "income_total")):
            assert mine[portal_key] == theirs[company_key], portal_key
        assert mine["grand_total"] == mine["scope_value"] + mine["additions_total"] - mine["deductions_total"]
        assert mine["yet_to_receive"] == max(0, mine["grand_total"] - mine["total_income"])
        return mine

    def act(self, path, json=None):
        return _call(self.world, self.token, "POST", path, json)


def test_figures_match_the_company_page(world, staff):
    site = Site(world, staff)
    s = site.agrees()
    assert (s["scope_value"], s["additions_total"], s["deductions_total"]) == (8_006_808, 758_418, 40_000)
    assert s["grand_total"] == 8_725_226 and s["total_income"] == 6_676_204 and s["yet_to_receive"] == 2_049_022
    assert s["additions_pending"] == 100_000 and s["deductions_pending"] == 30_000 and s["income_carried_forward"] == 676_204
    stages = site.portal()["payment_stages"]
    assert [(x["stage_name"], x["amount"]) for x in stages] == [("Advance", 800_681)]


def test_payment_above_the_grand_total_is_shown_as_excess(world, staff):
    site = Site(world, staff)
    assert site.agrees()["excess_received"] == 0
    site.many("income", "income_id", [{"amount": 3_000_000, "status": "approved", "payment_date": "2026-12-07"}])
    s = site.agrees()
    assert s["yet_to_receive"] == 0 and s["excess_received"] == 9_676_204 - 8_725_226
    # An advance paid before the estimate is approved is not an excess.
    assert Site(world, staff, fe_status="pending_gm_review").agrees()["excess_received"] == 0


def test_first_payment_is_on_the_schedule_until_stages_are_entered(world, staff):
    site = Site(world, staff)
    site.db.payment_stages.delete_many({"project_id": site.id, "stage_name": "Advance"})
    rows = [(x["stage_name"], x["amount"], x["amount_received"]) for x in site.portal()["payment_stages"]]
    assert rows == [("Advance payment", 5_000_000, 5_000_000)]
    # A bounced or unapproved payment was never received.
    site.db.income.delete_many({"project_id": site.id, "amount": {"$in": [5_000_000, 1_000_000]}})
    assert site.portal()["payment_stages"] == []


def test_client_sees_only_what_is_theirs(world, staff):
    site = Site(world, staff)
    data = site.portal()
    assert [d["description"] for d in data["deductions"]] == ["Tiles by client", "Paint by client"]
    assert "Not sent yet" not in [a["description"] for a in data["additional_costs"]]
    assert [i["item_name"] for i in data["scope_items"]] == ["Civil work", "Finishing"]
    listed = _call(world, site.token, "GET", "/client-portal/my-projects")
    for text in (str(data), listed.text):
        assert not any(secret in text for secret in ("margin", "expense", "chase him", "cf_expense"))
    stranger = Site(world, staff)
    assert _call(world, stranger.token, "GET", f"/client-portal/project/{site.id}").status_code == 404


def test_estimate_counts_only_after_the_client_approves(world, staff):
    internal = Site(world, staff, fe_status="pending_gm_review")
    s = internal.agrees()
    assert s["scope_value"] == 0 and s["scope_value_pending"] == 0 and internal.portal()["scope_items"] == []

    site = Site(world, staff, fe_status="pending_client_review")
    s = site.agrees()
    assert s["scope_value"] == 0 and s["scope_value_pending"] == 8_006_808
    assert len(site.portal()["scope_items"]) == 2 and site.portal()["project"]["total_value"] == 0
    r = site.act(f"/client-portal/final-estimate/{site.id}/approve")
    assert r.status_code == 200, r.text
    assert site.agrees()["scope_value"] == 8_006_808
    project = site.db.projects.find_one({"project_id": site.id})
    assert project["total_value"] == 8_006_808 and project["fe_locked_at"]


def test_decisions_reach_the_company_side(world, staff):
    site = Site(world, staff)
    _, pending, rejected, unsent = site.adds
    assert site.act(f"/additional-costs/{pending}/client-decision", {"decision": "approve"}).status_code == 200
    assert site.agrees()["additions_total"] == 858_418
    assert site.act(f"/deductions/{site.deds[1]}/client-approve").status_code == 200
    assert site.agrees()["deductions_total"] == 70_000
    # Decided already, or never sent: nothing left for the client to decide.
    for cost in (pending, rejected, unsent):
        assert site.act(f"/additional-costs/{cost}/client-decision", {"decision": "reject", "reason": "no"}).status_code == 400
    assert site.act(f"/client-portal/additional-costs/{pending}/request-review", {"note": "?"}).status_code == 400
    assert site.act(f"/client-portal/additional-costs/{pending}/reject", {"reason": "no"}).status_code == 400
    assert site.agrees()["additions_total"] == 858_418


def test_section_decision_applies_to_its_rows_once(world, staff):
    site = Site(world, staff)
    site.db.addition_sections.insert_one({"section_id": f"s_{site.id}", "project_id": site.id, "title": "Terrace", "client_approval_status": "pending_client"})
    site.many("additional_costs", "cost_id", [{"section_id": f"s_{site.id}", "estimated_amount": 10_000, "client_approval_status": "pending_client"}] * 2)
    path = f"/projects/{site.id}/addition-sections/s_{site.id}/client-decision"
    assert site.act(path, {"decision": "approve"}).status_code == 200
    assert site.agrees()["additions_total"] == 778_418
    assert site.act(path, {"decision": "reject", "reason": "no"}).status_code == 400


def test_payment_request_approval_counts_everywhere(world, staff):
    """Older rows, sent as a payment request without a "send to client" first."""
    site = Site(world, staff)
    first, second = site.many("additional_costs", "cost_id", [{"description": "Gate", "estimated_amount": 5_000, "payment_requested": True}] * 2)
    assert site.act(f"/client-portal/additional-costs/{first}/approve").status_code == 200
    assert site.act(f"/client-portal/additional-costs/{second}/reject", {"reason": "no"}).status_code == 200
    assert site.agrees()["additions_total"] == 763_418
    value = _call(world, staff, "GET", f"/projects/{site.id}/value-summary").json()
    assert value["live_additions_total"] == 763_418
