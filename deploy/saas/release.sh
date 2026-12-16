#!/usr/bin/env bash
# Usage: sudo bash release.sh /absolute/path/release.tgz <40-character-commit>
# Provision the service account, environment and unit before the first release.
set -Eeuo pipefail
umask 027
archive=${1:?Release archive required}
revision=${2:?Commit required}
[[ "$revision" =~ ^[a-f0-9]{40}$ ]] || { echo 'Invalid release revision'; exit 1; }
[[ "$archive" = /* && -f "$archive" ]] || { echo 'Archive must be an absolute file path'; exit 1; }
[[ $EUID -eq 0 ]] || { echo 'Run as root (sudo)'; exit 1; }
root=/var/www/drawlead-saas
release="$root/releases/$revision"
test -f /etc/drawlead-saas.env
test -f /etc/systemd/system/drawlead-saas.service
id drawlead-saas >/dev/null
mkdir -p "$root/releases"
exec 9>"$root/deploy.lock"
flock -n 9 || { echo 'Another deployment is running'; exit 1; }
# A failed release is retained for inspection; never overwrite a running release.
[[ ! -e "$release" ]] || { echo 'Release already exists; use rollback or a new commit'; exit 1; }
mkdir "$release"
tar -xzf "$archive" -C "$release" --no-same-owner
test -f "$release/frontend/build-saas/index.html"
test -f "$release/backend/server.py"
python3 -m venv "$release/backend/venv"
"$release/backend/venv/bin/pip" install --disable-pip-version-check -r "$release/backend/requirements.txt"
printf 'APP_RELEASE=%s\nWEB_BUILD_DIR=%s/frontend/build-saas\n' "$revision" "$release" > "$release/release.env"
chown -R drawlead-saas:drawlead-saas "$release"
# Validate secrets and check MongoDB before replacing the current release.
"$release/backend/venv/bin/python" "$release/backend/scripts_saas/check_production.py" --env-file /etc/drawlead-saas.env
previous=$(readlink -f "$root/current" || true)
rollback() {
    echo 'Release failed; restoring previous service target.'
    if [[ -n "$previous" && -d "$previous" ]]; then
        ln -sfn "$previous" "$root/current.next"
        mv -Tf "$root/current.next" "$root/current"
        systemctl restart drawlead-saas || true
    else
        systemctl stop drawlead-saas || true
    fi
}
trap rollback ERR
ln -sfn "$release" "$root/current.next"
mv -Tf "$root/current.next" "$root/current"
systemctl daemon-reload
systemctl restart drawlead-saas
healthy=false
for attempt in $(seq 1 60); do
    if curl --fail --silent --max-time 4 http://127.0.0.1:8016/api/health | \
        "$release/backend/venv/bin/python" -c 'import json,sys; d=json.load(sys.stdin); sys.exit(not(d.get("status")=="ok" and d.get("release")==sys.argv[1]))' "$revision" 2>/dev/null; then
        healthy=true
        break
    fi
    sleep 2
done
[[ "$healthy" == true ]]
curl --fail --silent --max-time 10 -H 'Host: construction.drawlead.com' http://127.0.0.1:8016/api/company/context | \
    "$release/backend/venv/bin/python" -c 'import json,sys; d=json.load(sys.stdin); sys.exit(not(d.get("saas") and d.get("platform")))'
systemctl enable drawlead-saas
trap - ERR
printf 'Release ready: %s\nPrevious release: %s\n' "$revision" "$previous"
# Nginx cutover is a separate one-time step after DNS/TLS and backups are verified.
