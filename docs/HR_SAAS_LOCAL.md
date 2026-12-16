# HR SaaS local setup

The SaaS product is Drawlead HR. It has a separate React entry point in
`frontend/src/saas`, while sharing the FastAPI backend with the construction ERP.
The original `npm run build` still builds the ERP.

## Run on Windows

Prerequisites: frontend dependencies in `frontend/node_modules`, backend dependencies
in `backend/venv`, and a local MongoDB running on port 27018.

From the repository root:

```powershell
cd frontend
npm.cmd run build:saas
cd ../backend
.\venv\Scripts\python.exe scripts_saas/run_local.py --check
.\venv\Scripts\python.exe scripts_saas/run_local.py --port 8015
```

Open **http://localhost:8015**. Keep the terminal running; Ctrl+C stops the server.
Choose another `--port` if it is in use. Use `--mongo-port` if MongoDB uses a
different local port. Rebuild and restart after frontend changes; restart after
backend changes.

The launcher overrides the deployment environment for its process, without
editing `backend/.env`. It uses `hr_local_platform` plus separate company databases,
local email files, and simulated payments. Its signing key, uploads and mail live
in the ignored `backend/.saas-local` directory. Keep the key to preserve sessions
across restarts. This launcher binds only to this computer and is for local use.

## Try the product

1. Select **Start free**, enter a company name, owner name, email and password.
2. Open the latest HTML email in `backend/.saas-local/mail`, follow its verification
   link, and press **Open my company**.
3. Sign in at `http://<company-address>.localhost:8015` with the password you chose.
4. Add an employee under **Employees**, fill in salary and work details, and give
   them a login when needed.
5. Review attendance, leave, salary runs, payslips and company settings from the
   company navigation. Billing uses simulated payments in this local setup.

Each company address has separate login cookies and a separate database. Use the
company hostname when signing in; the base localhost address is the signup site.

## Verification

Run from `backend`:

```powershell
.\venv\Scripts\python.exe -m pytest tests_saas -q
```

The suite uses new temporary databases on local MongoDB port 27018, blocks remote
connections, and removes its test databases afterwards. It covers company
isolation, signup, permissions, billing, attendance, leave, salary and web serving.
For a quick calculation and web-server check:

```powershell
.\venv\Scripts\python.exe -m pytest tests_saas/test_salary_math.py tests_saas/test_web_pages.py -q
```

The SaaS production build currently includes existing React hook warnings in the
shared construction ERP components. Deployment configuration for a public domain,
real email delivery and live payments still needs to be prepared and verified
before publishing the product.

## Continuation notes (16 December 2026)

The existing work includes company signup and verification, tenant isolation,
employee management, attendance, leave, payroll runs and exports, employee
self-service, subscriptions and a platform admin panel.

This continuation adds the local launcher and static-file regression check, fixes
missing asset responses and mobile table overflow, and updates a stale payroll
warning assertion. The initial full backend run passed 112 tests; its one stale
assertion passed on rerun. The 43 calculation and web-serving checks also passed.
Browser checks exercised signup, verification, company login and employee creation.

No production deployment or live payment was performed during local verification.
The production release configuration and cutover steps are now in
[`deploy/saas/README.md`](../deploy/saas/README.md). Actual server access, wildcard
DNS/TLS, mail delivery and the payment provider still need deployment validation.
