# Production release: construction.drawlead.com

The user selected replacement of the construction site with Drawlead HR SaaS.
The platform will be at `https://construction.drawlead.com`; each company will use
`https://<slug>.construction.drawlead.com`.

## Required infrastructure

- The current A record resolves to `76.13.189.72` (checked 16 December 2026).
  Older repository notes point to a different VPS. Confirm SSH access to the
  current server before changing anything.
- Add an A record for `*.construction.drawlead.com` to the same server.
- Obtain a certificate for `construction.drawlead.com` and
  `*.construction.drawlead.com`, using the DNS provider's DNS-01 integration.
  A certificate for `*.drawlead.com` does not cover company hostnames.
- Configure Resend and a verified sender. Signup and password recovery require it.
- Online renewal can remain disabled (`PAYMENT_PROVIDER=`); for Razorpay configure
  the three keys and the webhook endpoint
  `https://construction.drawlead.com/api/platform/webhooks/razorpay`.
  Enable live payments only with the intended live account.

## First server setup

Use Ubuntu with Python 3.12, python3-venv, nginx, MongoDB and curl installed.
Builds run on GitHub, not on the VPS. Before cutover, back up the current MongoDB
databases, uploads, nginx vhost and service configuration. Confirm that the backup
can be read. Keep the old ERP directory and PM2 service for rollback; do not reset
or delete its database.

From a checkout containing this directory, as root:

```bash
id drawlead-saas || useradd --system --home /var/lib/drawlead-saas --shell /usr/sbin/nologin drawlead-saas
install -d -o drawlead-saas -g drawlead-saas -m 0750 /var/lib/drawlead-saas/uploads
install -d -m 0755 /var/www/drawlead-saas/releases
install -m 0644 deploy/saas/drawlead-saas.service /etc/systemd/system/drawlead-saas.service
# First setup only; do not overwrite an existing environment on later releases.
test -f /etc/drawlead-saas.env || install -m 0600 deploy/saas/production.env.example /etc/drawlead-saas.env
```

Edit `/etc/drawlead-saas.env` with real values. Generate a random signing secret,
use a new platform database name, and retain the persistent upload path. The
release validator refuses placeholder secrets, local mail, fake payments and HTTP
company URLs in production. Keep secrets out of Git and build artifacts.

## GitHub release

`deploy-saas.yml` tests and builds on pushes to `saas-platform` and `main`. Only
`main` deploys. The old ERP workflow is manual-only, so both jobs cannot publish
different frontends on the same push.

Configure the `production` environment and repository secrets:

| Secret | Value |
| --- | --- |
| `VPS_HOST` | Confirmed current server |
| `VPS_USER` | SSH account with noninteractive sudo for deployment |
| `VPS_SSH_KEY` | Deployment private key |
| `VPS_PORT` | SSH port, normally 22 |
| `VPS_HOST_FINGERPRINT` | Verified server SSH SHA256 fingerprint |

The release archive excludes local environments, uploads, mail and virtualenvs.
`release.sh` installs into `/var/www/drawlead-saas/releases/<commit>`, validates
configuration and MongoDB, changes the `current` symlink and restarts only the new
`drawlead-saas` service on port 8016. A failed readiness check restores the previous
service target. It never alters the construction database or nginx configuration.

For the first cutover, inspect `nginx -T`, identify the vhost containing the exact
construction hostname, and preserve it outside nginx's enabled configuration.
Install `nginx.conf` as the replacement only after the new service passes its local
checks and wildcard DNS/TLS are ready. Avoid duplicate vhosts for this hostname.
Run `nginx -t` before reloading. Revert the saved vhost if public checks fail.
The public GitHub check intentionally fails until this one-time cutover is done.

## Admin access

After installation, load the production environment and create the platform admin
using the included script. The script prompts for the password; do not put it in
the command or commit it. For example, in a root shell:

```bash
set -a
. /etc/drawlead-saas.env
set +a
cd /var/www/drawlead-saas/current/backend
venv/bin/python scripts_saas/create_platform_admin.py owner@example.com 'Platform Owner'
```

Use the actual owner's email. Sign in at `/admin` on the base domain. Company owners
and platform administrators have separate accounts. Existing ERP records are
preserved in their original database; no automatic company migration is performed.

## Verify and roll back

- `/api/health` must return HTTP 200 with `status=ok` and the deployed commit in
  `release`. MongoDB failures return 503.
- `/api/company/context` on the base domain must report `platform=true`.
- Verify real signup email delivery, company hostname HTTPS, owner login, employee
  creation, attendance, leave and payroll before inviting customers.
- Confirm an unknown company hostname cannot access another company's API.

For an application rollback, point `/var/www/drawlead-saas/current` at the previously
recorded release and restart `drawlead-saas`. For the initial ERP-to-SaaS cutover,
restore the saved nginx vhost and reload nginx after a successful configuration
test. Keep database and upload backups; rolling back code does not roll back data.

Nginx forwarding follows the official
[proxy header documentation](https://nginx.org/en/docs/http/ngx_http_proxy_module.html#proxy_set_header).
