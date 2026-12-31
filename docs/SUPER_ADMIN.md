# Drawlead Super Admin (`/saas-admin`)

Drawlead's own page for all its customers: the companies that signed up for the ERP ([COMPANIES.md](COMPANIES.md)),
Pre-Sales ([PRE_SALE.md](PRE_SALE.md)) and Client Relations, and the people in them. Customers cannot open it.

| Page | What you can do |
|---|---|
| Dashboard | See companies, active users, trials and cash, and who to call: trials that end, late payments |
| Companies | Search all companies, filter by product or status, and add a company (it gets the ERP and a 30-day trial) |
| One company | **Users**: add, edit name, phone and role, make a new password, sign out everywhere, switch off or on. **Trial and payment**: change the plan, lengthen the trial, record a payment. **Notes and history**: notes for your own team, and every change. Switch the whole company off or on. |
| Users | Find a person in any company by name, email or phone |
| Payments | All payments; record one, or void one that was entered by mistake |
| Activity log | What every admin changed |

## Rules

- A new password is shown once and is not saved anywhere. Setting one signs the person out everywhere.
- A company always keeps one active owner (Super Admin in the ERP, Business Owner in the other products).
- The rules of each product hold here too: one login per email, and the number of active logins of a plan.
- Users are switched off, not deleted, so their work keeps its name. An email cannot be changed.
- The company sees changes to its users in its own audit log, made by "Drawlead".
- It never shows a company's leads, projects or documents, only how many there are.
- The ERP's first database (`DB_NAME`) is not in the list: its users are managed in its own HR Portal.

## Logins

It has its own logins and cookie, in the database `drawlead_saas_admin` (`SAAS_ADMIN_DB_NAME`), with the payments, notes
and activity log. The ERP's Super Admin login does not open it. Make a login, or a new password for one:

    venv/bin/python -m saas_admin.create_admin admin@drawlead.com "Your name"

Or in GitHub, under Actions: "Make a Drawlead Super Admin login", with the password in the secret `SAAS_ADMIN_PASSWORD`.

## Code and tests

`backend/saas_admin/` (API `/api/saas-admin`) and `frontend/src/saasadmin/`.

    cd backend
    venv/Scripts/python -m pytest tests_presale/test_saas_admin.py tests_presale/test_saas_billing.py tests_companies -q
