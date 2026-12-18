"""SaaS Super Admin: payments, the paid period, and the numbers of the dashboard, Sales and Marketing."""
from datetime import date, timedelta

from tests_presale.test_saas_admin import admin, find  # noqa: F401  (the admin fixture)


def _today():
    from saas_admin.business import _today as today
    return today()


def test_add_months_keeps_the_day_or_the_last_day():
    from saas_admin.business import add_months, paid_until
    assert add_months(date(2026, 1, 31), 1) == date(2026, 2, 28)
    assert add_months(date(2026, 11, 15), 3) == date(2027, 2, 15)
    pays = [{"paid_on": "2026-01-10", "at": "1", "months": 1}, {"paid_on": "2026-01-20", "at": "2", "months": 2},
            {"paid_on": "2026-06-01", "at": "3", "months": 1}, {"paid_on": "2026-01-01", "at": "0", "months": 12, "voided": True}]
    # The second payment starts when the first period ends; the third after a gap starts on its own date
    assert paid_until(pays) == "2026-07-01"
    assert paid_until([]) is None


def test_payments_make_a_company_paid_and_count_as_sales(world, admin):
    before = admin.ok("GET", "/overview")
    _, business, _ = world.signup(plan="growth")
    row = find(admin, business)
    url = f"/products/pre-sale/companies/{row['company_id']}/payments"
    today = _today()

    first = admin.ok("POST", url, {"amount": 2499, "months": 1, "method": "upi", "reference": "UTR123"})
    assert first["kind"] == "new" and first["paid_on"] == today.isoformat()
    row = find(admin, business)
    assert row["state"] == "paid" and row["paid_at"] and row["paid_until"] == first["paid_until"]

    second = admin.ok("POST", url, {"amount": 7497, "months": 3, "method": "bank"})
    assert second["kind"] == "renewal" and second["paid_until"] > first["paid_until"]

    after = admin.ok("GET", "/overview")
    assert after["cash"]["all_time"] - before["cash"]["all_time"] == 2499 + 7497
    assert after["cash"]["this_month"] - before["cash"]["this_month"] == 2499 + 7497
    assert after["sales"]["this_month"] == before["sales"]["this_month"] + 1
    assert after["sales"]["renewals_this_month"] == before["sales"]["renewals_this_month"] + 1
    assert after["signups"]["this_month"] == before["signups"]["this_month"] + 1
    assert after["mrr"] == before["mrr"] + 2499 and after["states"]["paid"] == before["states"]["paid"] + 1
    assert after["funnel"]["paid"] == before["funnel"]["paid"] + 1
    assert after["months"][-1]["cash"] == after["cash"]["this_month"] and len(after["months"]) == 12

    listed = admin.ok("GET", "/payments", params={"search": business})
    assert [p["amount"] for p in listed["rows"]] == [7497, 2499] or {p["amount"] for p in listed["rows"]} == {7497, 2499}
    assert listed["total"] == 2499 + 7497
    assert [p["kind"] for p in admin.ok("GET", "/payments", params={"search": business, "kind": "new"})["rows"]] == ["new"]

    # A payment entered by mistake is voided: kept, not counted, and the paid period shrinks
    voided = admin.ok("POST", f"/payments/{second['payment_id']}/void", {"reason": "Entered twice"})
    assert voided["voided"] and voided["paid_until"] == first["paid_until"]
    assert admin.call("POST", f"/payments/{second['payment_id']}/void", {"reason": "Again"}).status_code == 409
    assert admin.ok("GET", "/overview")["cash"]["all_time"] == after["cash"]["all_time"] - 7497
    assert admin.ok("GET", "/payments", params={"search": business})["total"] == 2499
    assert any("voided the payment" in a["text"] for a in admin.ok("GET", "/audit"))


def test_payment_needs_a_plan_and_sane_values(world, admin):
    _, business, _ = world.signup(plan=None)
    url = f"/products/pre-sale/companies/{find(admin, business)['company_id']}/payments"
    assert admin.call("POST", url, {"amount": 999}).status_code == 400  # no plan yet
    admin.ok("PATCH", url.rsplit("/", 1)[0], {"plan": "starter"})
    assert admin.call("POST", url, {"amount": 0}).status_code == 422
    assert admin.call("POST", url, {"amount": 999, "months": 0}).status_code == 422
    assert admin.call("POST", url, {"amount": 999, "method": "gold"}).status_code == 422
    tomorrow = (_today() + timedelta(days=1)).isoformat()
    assert admin.call("POST", url, {"amount": 999, "paid_on": tomorrow}).status_code == 400
    assert admin.call("POST", "/products/pre-sale/companies/cmp_nothere/payments", {"amount": 999}).status_code == 404
    assert admin.call("POST", "/payments/pay_nothere/void", {"reason": "Nothing"}).status_code == 404


def test_overview_lists_what_needs_attention(world, admin):
    _, ending, _ = world.signup(plan="starter")
    _, over, _ = world.signup(plan="starter")
    _, marked, _ = world.signup(plan="business")
    _, due, _ = world.signup(plan="growth")
    soon = (_today() + timedelta(days=3)).isoformat()
    admin.ok("PATCH", f"/products/pre-sale/companies/{find(admin, ending)['company_id']}", {"trial_ends_on": soon})
    admin.ok("PATCH", f"/products/pre-sale/companies/{find(admin, over)['company_id']}", {"trial_ends_on": "2020-01-01"})
    admin.ok("PATCH", f"/products/pre-sale/companies/{find(admin, marked)['company_id']}", {"paid": True})
    long_ago = (_today() - timedelta(days=40)).isoformat()
    admin.ok("POST", f"/products/pre-sale/companies/{find(admin, due)['company_id']}/payments",
             {"amount": 2499, "months": 1, "paid_on": long_ago})

    a = admin.ok("GET", "/overview")["attention"]
    names = lambda key: [r["name"] for r in a[key]]  # noqa: E731
    assert ending in names("trials_ending") and over in names("trials_over")
    assert marked in names("unpaid_records")
    late = next(r for r in a["renewals_due"] if r["name"] == due)
    assert late["late"] and late["price"] == 2499
