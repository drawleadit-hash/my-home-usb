"""Sign-up with a phone number, the three plans, the 30-day trial, and each company's address."""
import re
from datetime import timedelta
from pathlib import Path

from tests_presale.conftest import PASSWORD, Person, lead_body, reset_limits

from presale.plans import RESERVED, TRIAL_DAYS
from presale.store import now


def body(**changes):
    return {"name": "Ravi Owner", "phone": "9876500001", "business_name": "Ram Builders", "password": PASSWORD, **changes}


def test_sign_up_opens_a_company_with_its_own_database(world):
    owner, business, phone = world.signup("Sri Lakshmi Constructions", plan=None)
    company = world.pdb.companies.find_one({"name": business})
    assert re.fullmatch(r"ps_[0-9a-f]{16}", company["db_name"]) and company["db_name"] in world.mongo.list_database_names()
    assert world.mongo[company["db_name"]].rates.count_documents({}) > 0  # ready to work, with the standard rates
    assert company["slug"] == "sri-lakshmi-constructions" and company["source"] == "signup"

    me = owner.ok("GET", "/auth/me")
    assert me["company"]["name"] == business and me["user"]["role"] == "business_owner" and me["user"]["phone"] == phone
    assert me["company"]["plan"]["status"] == "choose"
    # No work before a plan is chosen
    assert owner.call("GET", "/leads").json()["detail"]["code"] == "choose_plan"
    # The business name is the company name on its documents
    owner.ok("POST", "/plan", {"plan": "starter"})
    assert owner.ok("GET", "/settings")["company"]["name"] == business


def test_three_plans_and_a_30_day_trial(world):
    shown = world.nobody.ok("GET", "/plans")
    assert [p["key"] for p in shown["plans"]] == ["starter", "growth", "business"] and shown["trial_days"] == 30
    owner, _, _ = world.signup(plan=None)
    owner.refused(422, "POST", "/plan", {"plan": "gold"})
    chosen = owner.ok("POST", "/plan", {"plan": "growth"})
    me = owner.ok("GET", "/auth/me")["company"]
    assert chosen["slug"] == me["slug"] and me["plan"]["key"] == "growth" and me["plan"]["status"] == "trial"
    assert me["plan"]["days_left"] == TRIAL_DAYS
    owner.ok("GET", "/leads")
    # Chosen once: choosing again would start a new trial
    assert "already chosen" in owner.refused(409, "POST", "/plan", {"plan": "business"})


def test_only_the_owner_chooses_the_plan(acme):
    assert "Business Owner" in acme.manager.refused(403, "POST", "/plan", {"plan": "starter"})


def test_sign_in_with_the_phone_number_in_any_form(world):
    _, business, phone = world.signup()
    for given in (phone, f"+91 {phone[:5]} {phone[5:]}", f"0{phone}"):
        assert world.login(given).ok("GET", "/auth/me")["company"]["name"] == business
    reset_limits()
    world.nobody.refused(401, "POST", "/auth/login", {"login": phone, "password": "wrong-pass-1"})
    world.nobody.refused(401, "POST", "/auth/login", {"login": "12", "password": PASSWORD})


def test_sign_up_input_is_checked(world):
    for bad in ({"phone": ""}, {"phone": "12345"}, {"phone": "abc"}, {"business_name": "R"}, {"name": ""},
                {"password": "short"}, {"password": "onlyletters"}):
        reset_limits()
        r = world.nobody.call("POST", "/signup", body(**bad))
        assert r.status_code in (400, 422), (bad, r.text)
    reset_limits()
    assert world.nobody.call("POST", "/signup", body(email="x@example.com")).status_code == 422  # unknown fields


def test_trial_over_stops_work_but_keeps_the_data(world):
    owner, business, phone = world.signup()
    lead = owner.ok("POST", "/leads", lead_body())["lead_id"]
    company = world.pdb.companies.find_one({"name": business})
    world.pdb.companies.update_one({"_id": company["_id"]}, {"$set": {"trial_ends_at": (now() - timedelta(minutes=1)).isoformat()}})
    assert owner.call("GET", "/leads").json()["detail"]["code"] == "trial_over"
    assert owner.ok("GET", "/auth/me")["company"]["plan"]["status"] == "trial_over"
    world.login(phone)  # can still sign in, to see the page that says so
    world.pdb.companies.update_one({"_id": company["_id"]}, {"$set": {"plan_status": "paid"}})
    assert owner.ok("GET", f"/leads/{lead}")["lead_id"] == lead


def test_plan_limits_the_number_of_logins(world):
    owner, business, _ = world.signup(plan="starter")
    people = [owner.ok("POST", "/users", {"name": f"Person {n}", "email": f"p{n}@{business.split()[1]}.example.com",
                                          "role": "presales_executive"})["user"] for n in (1, 2)]
    assert "allows 3 active logins" in owner.refused(403, "POST", "/users", {
        "name": "Person 3", "email": f"p3@{business.split()[1]}.example.com", "role": "presales_executive"})
    owner.ok("PATCH", f"/users/{people[0]['user_id']}", {"is_active": False})
    owner.ok("POST", "/users", {"name": "Person 3", "email": f"p3@{business.split()[1]}.example.com", "role": "presales_executive"})
    owner.refused(403, "PATCH", f"/users/{people[0]['user_id']}", {"is_active": True})


def test_company_addresses(world):
    first, _, _ = world.signup("Ram Builders & Co.")
    second, _, _ = world.signup("Ram Builders & Co.")
    reserved, _, _ = world.signup("Leads")
    slugs = [p.ok("GET", "/auth/me")["company"]["slug"] for p in (first, second, reserved)]
    assert slugs == ["ram-builders-co", "ram-builders-co-2", "leads-co"]
    assert world.nobody.ok("GET", "/company/ram-builders-co") == {"name": "Ram Builders & Co.", "slug": "ram-builders-co"}
    world.nobody.refused(404, "GET", "/company/nobody-here")
    world.nobody.refused(404, "GET", "/company/..%2Fx")


def test_older_companies_get_an_address_and_keep_working(world):
    company = world.company(manual=True)
    assert company.record["slug"] and company.record["source"] == "manual"
    me = company.owner.ok("GET", "/auth/me")["company"]
    assert me["plan"]["status"] == "none"  # opened by hand: no plan, no trial, no limit
    company.owner.ok("GET", "/leads")
    world.pdb.companies.update_one({"_id": company.record["_id"]}, {"$unset": {"slug": ""}})
    from presale.plans import give_addresses
    world.client.portal.call(give_addresses)
    assert world.pdb.companies.find_one({"_id": company.record["_id"]})["slug"]


def test_web_app_knows_the_same_reserved_words():
    lib = (Path(__file__).resolve().parents[2] / "frontend" / "src" / "presale" / "lib.js").read_text(encoding="utf-8")
    words = set(re.findall(r"'([a-z-]+)'", re.search(r"RESERVED = new Set\(\[(.*?)\]\)", lib, re.S).group(1)))
    assert words == set(RESERVED)
    app = (Path(__file__).resolve().parents[2] / "frontend" / "src" / "presale" / "PreSaleApp.jsx").read_text(encoding="utf-8")
    firsts = {p.split("/")[1] for p in re.findall(r"path=\"(/[a-z-]+)", app)} | set(re.findall(r"'/([a-z-]+)'", app))
    assert firsts <= set(RESERVED), firsts - set(RESERVED)


def test_signed_up_owner_has_no_email_and_others_still_do(world, acme):
    assert "email" not in world.pdb.users.find_one({"user_id": acme.owner.id})
    assert acme.manager.user["email"].endswith(".example.com")
    assert Person(world.client).call("POST", "/auth/login", {"email": acme.manager.user["email"], "password": PASSWORD}).status_code == 200
