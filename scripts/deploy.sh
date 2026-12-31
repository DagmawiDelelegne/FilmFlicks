#!/usr/bin/env bash
# One-time installation on the existing InterServer Docker host.
set -euo pipefail
umask 077

if [[ $EUID -ne 0 ]]; then
  echo 'Use sudo bash scripts/deploy.sh on the VPS.' >&2
  exit 1
fi
src=$(cd "$(dirname "$0")" && pwd)
app=/home/ubuntu/filmflicks
program=/usr/local/lib/filmflicks/interserver.py
units=/etc/systemd/system
for tool in python3 docker flock systemctl curl; do command -v "$tool" >/dev/null; done
docker compose version
test -f "$app/.env.production"
test -f "$app/docker-compose.production.yml"
test -f "$app/Caddyfile"
grep -Eq '^IMAGE_TAG=[0-9a-f]{40}[[:space:]]*$' "$app/.env.production"

install -d -m 0700 /etc/filmflicks /var/lib/filmflicks /usr/local/lib/filmflicks
install -d -m 0750 -o root -g "$(id -gn ubuntu)" /var/backups/filmflicks
install -m 0600 "$app/docker-compose.production.yml" "$app/Caddyfile" /etc/filmflicks/
install -m 0600 "$src/interserver.py" "$program"

for job in backup deploy; do
  cat > "$units/filmflicks-$job.service" <<EOF
[Unit]
Description=FilmFlicks $job
After=docker.service network-online.target
Wants=network-online.target
Requires=docker.service

[Service]
Type=oneshot
UMask=0077
TimeoutStartSec=35min
ExecStart=/usr/bin/flock -w 900 /var/lib/filmflicks/jobs.lock /usr/bin/python3 -I -u $program $job
EOF
done

cat > "$units/filmflicks-backup.timer" <<'EOF'
[Unit]
Description=Nightly FilmFlicks PostgreSQL backup
[Timer]
OnCalendar=*-*-* 03:00:00 UTC
Persistent=true
[Install]
WantedBy=timers.target
EOF

cat > "$units/filmflicks-deploy.timer" <<'EOF'
[Unit]
Description=Check for published FilmFlicks releases
[Timer]
OnBootSec=2min
OnUnitActiveSec=5min
[Install]
WantedBy=timers.target
EOF

chmod 0644 "$units"/filmflicks-{backup,deploy}.{service,timer}
systemctl daemon-reload
systemctl start filmflicks-backup.service
test -s /var/backups/filmflicks/latest.dump
echo 'First PostgreSQL archive created and read successfully.'
systemctl enable --now filmflicks-backup.timer
python3 -I "$program" check
systemctl enable --now filmflicks-deploy.timer
systemctl list-timers 'filmflicks-*' --no-pager
echo 'Timers enabled. See sudo journalctl -u filmflicks-deploy -n 30 --no-pager for release status.'
