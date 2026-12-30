# Pre-Sales (`/pre-sale`)

A separate product inside this repository: enquiry → qualification → requirements → site visit → BOQ and
estimate → proposal → quotation → follow-up → won or lost.

- Pages: `frontend/src/presale/`, opened by `frontend/src/index.js` for addresses that start with `/pre-sale`
- API: `backend/presale/`, under `/api/pre-sale`, added by three lines in `backend/server.py`
- It has its own logins, roles and cookie. An ERP login, Super Admin included, does not work here, and the reverse.
- It never reads or writes the ERP database. Accounts are in `drawlead_presale`; each customer company has its own
  database, `ps_<16 letters and numbers>`.

## Sign-up, plans and trial

Pre-Sales takes no new companies: `/pre-sale/signup` opens `/login/signup`, where a company gets the whole ERP
([COMPANIES.md](COMPANIES.md)). Companies that already have Pre-Sales keep it. `PRESALE_SIGNUP_OPEN=true` in
`backend/.env` lets the API open Pre-Sales companies again. For the companies that signed up before:

1. They signed up with name, phone number, business name and password, and sign in at `/pre-sale/login` with that phone
   number (any form: `+91 98765 43210` works).
2. `/pre-sale/plans`: Starter, Growth or Business, each with "Try 30 days free". Choosing starts the trial.
3. The company's own address opens: `/pre-sale/<business-name>`, for example `/pre-sale/sri-ram-builders`. The sign-in
   page there shows the business name. A second company with the same name gets `-2`.
4. When the 30 days are over, its people see only "Your free trial has ended" until Drawlead marks it as paid. Nothing
   is deleted.

Plans, prices, login limits and the trial length are in `backend/presale/plans.py`. A login limit counts active
logins: Starter 3, Growth 10, Business no limit. Companies opened by hand (below) have no plan and no limit.
An owner who signed up by phone has no email, so "forgot password" cannot reach them: give them a new password in
SaaS Super Admin.

## SaaS Super Admin (`/saas-admin`)

Drawlead's page for all its SaaS products: the ERP companies ([COMPANIES.md](COMPANIES.md)) and Pre-Sales. It shows every Pre-Sales company with its owner, phone number,
plan, trial days left, logins and number of leads. There you can change the plan, add days to a trial or set its end
date, mark a company as paid, switch it off or on, and make a new password for its owner. Every change is listed
under "Recent changes".

The catalog also lists these planned products, which do not accept sign-ups yet: Sale, HR, Project Delivery,
Procurement, Finance, Inventory, Vendor Management, Customer Portal and Site Operations. Their entries are
roadmap placeholders; each will need its own live account, company list and plan handling before launch.

- Code: `backend/saas_admin/` (API `/api/saas-admin`) and `frontend/src/saasadmin/`
- Its own logins and cookie, in its own database `drawlead_saas_admin` (`SAAS_ADMIN_DB_NAME`). The ERP Super Admin
  login does not open it, and the ERP Super Admin is unchanged.
- Make a login, or a new password for one (prints the password when `SAAS_ADMIN_PASSWORD` is not set):

      venv/bin/python -m saas_admin.create_admin admin@drawlead.com "Your name"

  Or in GitHub, under Actions: "Make a SaaS Super Admin login", with the password in the secret `SAAS_ADMIN_PASSWORD`.

## Settings on the server (`backend/.env`, all optional)

| Name | Use |
|---|---|
| `RESEND_API_KEY`, `SENDER_EMAIL` | Sends the "forgot password" emails. Sign-up does not need email. |
| `PRESALE_PUBLIC_URL` | Address in emails. Standard: `https://construction.drawlead.com/pre-sale` |
| `PRESALE_DB_NAME` | Accounts database. Standard: `drawlead_presale` |
| `SAAS_ADMIN_DB_NAME` | SaaS Super Admin logins. Standard: `drawlead_saas_admin` |

The MongoDB user must be allowed to create databases. The backup must include `drawlead_presale`,
`drawlead_saas_admin` and all `ps_*` databases.

## Open a company without email

Run in `backend` on the server. It prints the first password once.

    venv/bin/python -m presale.create_company "Company name" "Owner name" owner@company.com

Both can also be done in GitHub, under Actions: "Open a Pre-Sales company" and "Fill a Pre-Sales demo company".

## Sample data for a demo company

Adds about 30 sample leads with their history, and one login for each other role. It only works for a company with
"Demo" in its name that has no leads yet. The four people use the same password as the Business Owner.

    venv/bin/python -m presale.fill_demo demo@company.com

## Run on your computer

Needs a local MongoDB. It does not use `backend/.env`, so it cannot reach the live database.

    cd frontend
    npm run build
    cd ../backend
    venv/Scripts/python -m presale.run_local --mongo-port 27018

Open http://localhost:8765/pre-sale, and http://localhost:8765/saas-admin. Emails are saved in `backend/.presale-local/mail`.

## Tests

    cd backend
    venv/Scripts/python -m pytest tests_presale -q

They use a local MongoDB (`TEST_MONGO_URL`, standard port 27018) and delete their own databases.
