# Companies that sign up (`/login/signup`)

Every company that signs up gets the whole ERP for itself: an empty database of its own, its own Super Admin, files,
name, logo and public links. No company can see another one, or the ERP's first database (`DB_NAME`).

1. `/login/signup`: name, phone number, email, business name and password. The company opens at once and the person who
   signed up is its Super Admin. They add their team under Users.
2. Everyone signs in at `/login`, with their email or phone number. An email or phone number belongs to one company only.
3. The free trial is 30 days. After that nobody can work until Drawlead records a payment or marks the company as paid
   in `/saas-admin` ([SUPER_ADMIN.md](SUPER_ADMIN.md)). Nothing is deleted.
4. Drawlead can also open a company for someone in `/saas-admin`, and manage the users of every company there.

## How it works

- `backend/core/companies.py`: the list of companies and logins, opening a company, and `CompanyMiddleware`, which picks
  the database of each request. `db` and `fs` in `core/database.py` always mean the company of the request.
- The company is part of the session token and of every public link (`c<12 letters and numbers>-...`). The token must
  also exist in that company's database, so changing the address opens nothing.
- New code must use `db` from `core/database.py` and never open its own MongoDB connection. Work outside a request (a
  loop, a script) runs once for each company, inside `company_scope(company)`. See `companies_loop` in `server.py`.
- Do not keep a company's data in a module variable: it would be shared by all companies.

## Settings on the server (`backend/.env`, all optional)

| Name | Use |
|---|---|
| `COMPANY_SIGNUP_OPEN` | `true` or `false`. When it is not set, sign-up is open where `DEMO_MODE` is `true`. |
| `ERP_COMPANIES_DB_NAME` | The list of companies and logins. Standard: `drawlead_erp_companies` |

The MongoDB user must be allowed to create databases. **The backup must include `drawlead_erp_companies` and all
`erp_*` databases**, and the uploaded files under `companies/`.

## Tests

    cd backend
    venv/Scripts/python -m pytest tests_companies -q

One test opens every page address of the ERP as three companies and checks that nothing crosses over.
