# FilmFlicks on InterServer

The VPS runs the existing Compose project in `/home/ubuntu/filmflicks`. GitHub Actions publishes commit-tagged images to GHCR, then writes the `interserver/images-ready` status to that commit. The VPS polls the status of the current `main` every five minutes. A green GitHub job confirms publication. Check the VPS log for the deployment result.

## Install once on the VPS

Use the existing Ubuntu operator with sudo, Docker Compose v2, systemd, Python 3.11+, curl and flock. PostgreSQL 16 and Caddy must already be up. The repository and both GHCR packages must be public for anonymous reads. No GitHub deploy key, cloud credentials or additional firewall rules are needed.

From a reviewed checkout of this release on the VPS, run the installer. Keep the checkout separate from the live Compose directory.

```bash
sudo bash scripts/deploy.sh
sudo systemctl list-timers 'filmflicks-*' --no-pager
sudo journalctl -u filmflicks-backup -u filmflicks-deploy -n 40 --no-pager
```

The installer copies the helper and the existing production Compose and Caddy configuration into root-owned locations. It creates a backup immediately, enables the nightly timer, checks GitHub access and enables deployments. Installing before merging is safe if the current main commit has no ready status. To check immediately after the GitHub publish job finishes, run `sudo systemctl start filmflicks-deploy.service`.

## Release behavior

- The helper requires an exact 40-character commit tag and checks for changes to Compose and Caddy before pulling. If either changes, review and apply it on the server first. Reinstall after reviewing changes to infrastructure or the maintenance scripts. The poller never executes scripts downloaded from GitHub.
- The deploy and backup services share a lock. A deployment first pulls both images, saves the database and configuration, and checks the ready commit again before running `create_tables.py`. Keep migrations backward compatible.
- Only the app containers are recreated. Compose checks their health and curl checks HTTPS through local Caddy. After success, the helper updates only `IMAGE_TAG` in the live env file. It keeps the previous release images for rollback.
- If startup fails, the helper tries to restart the old images. A database rollback is always manual. A failed or interrupted migration or rollout blocks another attempt at that SHA. Inspect the logs and database before retrying. Push a fix, or after resolving the cause remove only `/var/lib/filmflicks/blocked` with sudo and start the deployment service again.
- To pause automatic releases, use `sudo systemctl disable --now filmflicks-deploy.timer`. Check for an in-progress service before manual maintenance. The backup timer runs independently. To resume, run `sudo systemctl enable --now filmflicks-deploy.timer`.

## Backups and recovery

The VPS keeps seven successful daily archives (03:00 UTC) and three separate pre-deployment backups under `/var/backups/filmflicks`. Each is written privately, read through `pg_restore`, then published. Pre-deployment directories also contain root-only config copies. The original migration dump is left alone. Monitor `systemctl --failed`, the latest backup timestamp and free disk space.

To take an extra daily backup and view its timestamp, run these commands on the VPS.

```bash
sudo systemctl start filmflicks-backup.service
ls -lh /var/backups/filmflicks/latest.dump
```

A VPS failure can destroy every local copy. Regularly copy the latest archive to a separate private device or use an encrypted remote backup service. In Windows PowerShell, replace HOST with the server address.

```powershell
$dir = Join-Path $env:LOCALAPPDATA 'FilmFlicks\Backups'
New-Item -ItemType Directory -Path $dir -Force | Out-Null
$file = Join-Path $dir "interserver-$(Get-Date -Format yyyyMMdd-HHmmss).dump"
scp.exe -i "$HOME\.ssh\filmflicks_interserver" ubuntu@HOST:/var/backups/filmflicks/latest.dump $file
```

Keep the production environment file separately in private storage. Never commit a dump or credentials. Archive validation checks readability. Periodically test a restore to an isolated PostgreSQL 16 database with `pg_restore --exit-on-error --no-owner --no-acl`, compare expected table counts and keys, then test login and saved data. Before a live recovery, pause deployments and writes and take a fresh backup. Restore to a new database, validate it, and switch over only after verification.
