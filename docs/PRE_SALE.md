# Pre-Sales (`/pre-sale`)

A separate product inside this repository: enquiry → qualification → requirements → site visit → BOQ and
estimate → proposal → quotation → follow-up → won or lost.

- Pages: `frontend/src/presale/`, opened by `frontend/src/index.js` for addresses that start with `/pre-sale`
- API: `backend/presale/`, under `/api/pre-sale`, added by three lines in `backend/server.py`
- It has its own logins, roles and cookie. An ERP login, Super Admin included, does not work here, and the reverse.
- It never reads or writes the ERP database. Accounts are in `drawlead_presale`; each customer company has its own
  database, `ps_<16 letters and numbers>`.

## Settings on the server (`backend/.env`, all optional)

| Name | Use |
|---|---|
| `RESEND_API_KEY`, `SENDER_EMAIL` | Sends the sign-up and password emails. Without the key, sign-up is closed. |
| `PRESALE_PUBLIC_URL` | Address in emails. Standard: `https://construction.drawlead.com/pre-sale` |
| `PRESALE_DB_NAME` | Accounts database. Standard: `drawlead_presale` |

The MongoDB user must be allowed to create databases. The backup must include `drawlead_presale` and all `ps_*` databases.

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

Open http://localhost:8765/pre-sale. Emails are saved in `backend/.presale-local/mail`.

## Tests

    cd backend
    venv/Scripts/python -m pytest tests_presale -q

They use a local MongoDB (`TEST_MONGO_URL`, standard port 27018) and delete their own databases.
