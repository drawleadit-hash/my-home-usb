"""
One company can never reach another company's data.
"""
import re

import pytest
from fastapi.routing import APIRoute

from tests_saas.conftest import BACKEND, PLATFORM_DB, WATCH, Site

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 200
SECRET = "ZETA-PRIVATE-9137"


def all_routes():
    from server import app
    result = []
    for route in app.routes:
        if isinstance(route, APIRoute) and route.path.startswith("/api/"):
            for method in sorted(route.methods - {"HEAD", "OPTIONS"}):
                result.append((method, route.path[4:]))
    return result


def fill(path):
    """Put harmless values into /x/{id}."""
    def value(m):
        name = m.group(1).split(":")[0]
        return {"year": "2026", "month": "11", "kind": "register", "slot": "logo"}.get(name, "nothing_1")
    return re.sub(r"\{([^}]+)\}", value, path)


# ---------- every endpoint, watched at the database ----------

@pytest.mark.parametrize("side", [0, 1])
def test_every_endpoint_uses_only_its_own_company_database(world, full_pair, side):
    """Run from both sides: a mistake that always picks the first company would look
    correct to the first company."""
    mine, other = full_pair[side], full_pair[1 - side]
    secret = f"{SECRET}-{side}"
    # Put a marked record in every collection the code knows, in the OTHER company.
    names = set()
    for folder in (".", "routes", "core", "hr_engine"):
        for file in (BACKEND / folder).glob("*.py"):
            names.update(re.findall(r"\bdb\.([a-z][a-z0-9_]+)\.", file.read_text(encoding="utf-8")))
    my_id = mine.owner.ok("GET", "/auth/me")["user_id"]
    for name in names - {"users", "user_sessions", "hr_settings", "branding_settings", "app_settings", "settings"}:
        other.db[name].insert_one({"name": secret, "client_name": secret, "title": secret, "message": secret,
                                   "status": "active", "user_id": my_id, f"{name}_test_id": f"{secret}-{name}"})
    assert len(names) > 100

    mine_db = mine.record["db_name"]
    allowed = {mine_db, PLATFORM_DB, "admin"}
    wrong, leaks, reached = [], [], 0
    for method, path in all_routes():
        if path == "/auth/logout" or path.startswith("/platform/"):
            continue
        WATCH.names.clear()
        kw = {} if method == "GET" else {"json": {}}
        try:
            r = mine.owner.request(method, fill(path), **kw)
        except Exception:
            r = None  # an old endpoint crashed on empty input; its database use still counts
        if WATCH.names - allowed:
            wrong.append((method, path, sorted(WATCH.names - allowed)))
        reached += mine_db in WATCH.names
        if r is not None and secret.encode() in r.content:
            leaks.append((method, path))
    assert not wrong
    assert not leaks
    assert reached > 900  # the watch really saw this company's database being used


def test_code_without_a_company_is_refused(world):
    from core.database import db
    from core.tenancy import NoCompanyError
    with pytest.raises(NoCompanyError):
        db.users
    with pytest.raises(NoCompanyError):
        db["users"]


def test_no_file_opens_its_own_database_connection():
    """A route with its own MongoClient would skip the company switch."""
    allowed = {"database.py"}
    for folder in ("routes", "core", "hr_engine"):
        for file in (BACKEND / folder).glob("*.py"):
            text = file.read_text(encoding="utf-8")
            if file.name not in allowed:
                assert "MongoClient(" not in text, file
                # The pure production validator checks the configured URL format;
                # it must still never create a database client of its own.
                if file.name != "runtime_config.py":
                    assert "MONGO_URL" not in text, file


# ---------- login ----------

def test_a_login_works_only_at_its_own_company(world, acme, zeta):
    stolen = Site(world.client, zeta.host, acme.owner.token)
    assert stolen.get("/hr/staff").status_code == 401
    assert stolen.get("/auth/me").status_code == 401
    r = zeta.site.post("/auth/login", {"email": acme.record["owner_email"], "password": "Test-pass-123"})
    assert r.status_code == 401


def test_password_reset_link_works_only_at_its_own_company(world, acme, zeta):
    acme.site.ok("POST", "/auth/forgot-password", {"email": acme.record["owner_email"]})
    mail = world.mail_to(acme.record["owner_email"])
    link = re.search(r'href="(http://[^"]+reset-password\?token=([^"]+))"', mail)
    assert link.group(1).startswith(f"http://{acme.host}/")
    r = zeta.site.post("/auth/reset-password", {"token": link.group(2), "new_password": "Another-pass-1"})
    assert r.status_code == 400


def test_unknown_and_tricky_addresses(world, acme):
    for host in ("nobody.hr.test", "evil.com", f"{acme.slug}.hr.test.evil.com", f"x.{acme.slug}.hr.test", ".hr.test"):
        assert Site(world.client, host, acme.owner.token).get("/hr/staff").status_code == 404, host
    # A faked forwarding header does not choose the company
    r = Site(world.client, "nobody.hr.test").get("/branding", headers={"x-forwarded-host": acme.host})
    assert r.status_code == 404


def test_requests_from_another_website_are_refused(acme, zeta):
    body = {"name": "X"}
    for origin in (f"http://{zeta.host}", "https://evil.com", "http://hr.test", "null"):
        assert acme.owner.post("/hr/staff", body, headers={"origin": origin}).status_code == 403
    assert acme.owner.post("/hr/staff", {}, headers={"origin": f"http://{acme.host}"}).status_code == 400


# ---------- HR records ----------

def test_hr_records(acme, zeta):
    staff, login = acme.employee("Asha", role="employee", basic_salary=30000)
    sid = staff["staff_id"]
    for method, path, body in (
            ("GET", f"/hr/staff/{sid}", None), ("PATCH", f"/hr/staff/{sid}", {"name": "Hacked"}),
            ("DELETE", f"/hr/staff/{sid}", None), ("GET", f"/hr/leave/balance/{sid}", None),
            ("GET", f"/hr/payslip/{sid}?month=11&year=2026", None),
            ("POST", "/hr/attendance/mark", {"staff_id": sid, "date": "2026-11-03", "status": "P"}),
            ("POST", f"/hr/users/{staff['linked_user_id'] or 'x'}/reset-password", {"new_password": "Hacked-pass-1"})):
        kw = {"json": body} if body is not None else {}
        assert zeta.owner.request(method, path, **kw).status_code == 404, path
    assert sid not in zeta.owner.get("/hr/staff").text
    assert login.ok("GET", "/hr/me")["staff"]["name"] == "Asha"


# ---------- files ----------

def test_hr_documents(acme, zeta):
    staff, login = acme.employee("Bala", role="employee")
    _, colleague = acme.employee("Chitra", role="employee")
    r = acme.owner.ok("POST", f"/hr/staff/{staff['staff_id']}/upload-document",
                      files={"file": ("id.png", PNG, "image/png")}, data={"doc_type": "aadhar"})
    path = f"/hr/documents/{r['file_id']}"
    assert acme.owner.get(path).content == PNG
    assert login.get(path).content == PNG
    assert colleague.get(path).status_code == 404
    assert zeta.owner.get(path).status_code == 404
    assert acme.site.get(path).status_code == 401


def test_logo(acme, zeta):
    acme.owner.ok("POST", "/admin/branding/upload?slot=logo", files={"file": ("l.png", PNG, "image/png")})
    assert acme.site.get("/branding/asset/logo").content == PNG
    assert zeta.site.get("/branding/asset/logo").status_code == 404
    assert zeta.site.ok("GET", "/branding")["has_custom_logo"] is False


def test_public_uploads_and_project_files(full_pair):
    """/uploads/file/... needs no login, so only the company address protects it."""
    mine, other = full_pair
    url = mine.owner.ok("POST", "/uploads/image", files={"file": ("p.png", PNG, "image/png")})["url"][4:]
    assert mine.site.get(url).content == PNG
    assert other.site.get(url).status_code == 404 and other.owner.get(url).status_code == 404

    file = mine.owner.ok("POST", "/files/upload", files={"file": ("d.png", PNG, "image/png")}, data={"category": "general"})
    path = f"/files/{file['file_id']}/download"
    assert mine.owner.get(f"{path}?auth={mine.owner.token}").content == PNG
    assert other.owner.get(f"{path}?auth={other.owner.token}").status_code == 404
    assert other.owner.get(f"{path}?auth={mine.owner.token}").status_code == 401


def test_uploads_cannot_leave_the_company_folder(full_pair):
    mine, _ = full_pair
    for category in ("../../../escape", "..\\..\\..\\escape"):
        r = mine.owner.post("/files/upload", files={"file": ("d.png", PNG, "image/png")}, data={"category": category})
        assert r.status_code == 500
    for name in ("..%2f..%2fserver.py", "..%5c..%5cserver.py", "%2e%2e"):
        assert mine.site.get(f"/uploads/file/{name}").status_code in (400, 404)


# ---------- public links ----------

def test_public_package_and_quote_links(full_pair):
    mine, other = full_pair
    token = mine.owner.ok("GET", "/home-packages/generic-link")["token"]
    assert mine.site.get(f"/public/package/{token}").status_code == 200
    assert other.site.get(f"/public/package/{token}").status_code == 404

    from core.platform import tenant_for
    from core.tenancy import tenant_context
    from routes.home_packages import _verify_token as verify_package
    from routes.quote_links import _make_token, _verify_token
    with tenant_context(tenant_for(mine.record)):
        quote = _make_token("q_test")
        assert _verify_token(quote) == "q_test" and verify_package(token)
    with tenant_context(tenant_for(other.record)):
        # Even a copied record in the other database would not make the link valid.
        assert _verify_token(quote) is None and verify_package(token) is None


# ---------- fingerprint machine key ----------

def test_machine_key(acme, zeta):
    staff, _ = acme.employee("Divya")
    other_staff, _ = zeta.employee("Elan")
    key = acme.owner.ok("POST", "/hr/attendance/generate-sync-key")["sync_key"]
    row = {"records": [{"employee_code": staff["employee_code"], "date": "2026-11-03", "check_in": "2026-11-03T09:30:00", "check_out": "2026-11-03T18:30:00"}]}
    send = {"headers": {"X-Sync-Key": key}}

    assert zeta.site.post("/hr/attendance/essl-sync-key", row, **send).status_code == 403
    zeta.owner.ok("POST", "/hr/attendance/generate-sync-key")
    assert zeta.site.post("/hr/attendance/essl-sync-key", row, **send).status_code == 403
    assert zeta.db.attendance.count_documents({"staff_id": other_staff["staff_id"]}) == 0

    assert acme.site.ok("POST", "/hr/attendance/essl-sync-key", row, **send)["synced"] == 1
    assert acme.db.attendance.find_one({"staff_id": staff["staff_id"]})["source"] == "essl"
    acme.owner.ok("DELETE", "/hr/attendance/revoke-sync-key")
    assert acme.site.post("/hr/attendance/essl-sync-key", row, **send).status_code == 403


def test_machine_program_has_the_company_address(acme):
    text = acme.owner.get("/hr/attendance/sync-script").text
    assert f"http://{acme.host}/api" in text and "construction.drawlead.com" not in text
    compile(text, "essl_sync.py", "exec")


# ---------- billing ----------

def test_invoices(acme, zeta):
    invoice = acme.owner.ok("POST", "/company/billing/checkout", {"cycle": "monthly"})["invoice_id"]
    assert zeta.owner.post("/company/billing/confirm", {"invoice_id": invoice, "payload": {}}).status_code == 404
