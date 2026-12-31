"""FilmFlicks maintenance jobs. systemd serializes both commands via flock."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from urllib.request import Request, urlopen

APP = Path("/home/ubuntu/filmflicks")
CONFIG = Path("/etc/filmflicks")
STATE = Path("/var/lib/filmflicks")
BACKUPS = Path("/var/backups/filmflicks")
COMPOSE = "docker-compose.production.yml"
REPO = "DagmawiDelelegne/FilmFlicks"
SHA = re.compile(r"[0-9a-f]{40}")
TAG = re.compile(rb"^IMAGE_TAG=([0-9a-f]{40})(?=\r?$)", re.M)
KEEP = {"daily": 7, "predeploy": 3}
SERVICES = ("backend", "frontend")


def fetch(url):
    with urlopen(Request(url, headers={"User-Agent": "FilmFlicks-deploy"}), timeout=25) as response:
        return response.read()


def ready_release():
    status = json.loads(fetch(f"https://api.github.com/repos/{REPO}/commits/main/status"))
    sha = status["sha"]
    if not SHA.fullmatch(sha):
        raise ValueError("Invalid GitHub commit")
    for item in status["statuses"]:
        if item["context"] == "interserver/images-ready":
            return sha if item["state"] == "success" else None
    return None


def compose(*args, tag=None, **io):
    env = os.environ.copy()
    env.pop("IMAGE_TAG", None)
    if tag:
        env["IMAGE_TAG"] = tag
    subprocess.run(
        ["docker", "compose", "--project-name", "filmflicks-production",
         "--project-directory", str(APP), "--env-file", str(APP / ".env.production"),
         "-f", str(CONFIG / COMPOSE), *args], check=True, env=env, **io
    )


def backup(kind):
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    final = BACKUPS / f"{kind}-{stamp}"
    with tempfile.TemporaryDirectory(dir=BACKUPS) as work:
        folder = Path(work)
        dump = folder / "database.dump"
        with dump.open("xb") as output:
            compose("exec", "-T", "postgres", "sh", "-ec",
                    'exec pg_dump -Fc -U "$POSTGRES_USER" -d "$POSTGRES_DB"', stdout=output)
        if not dump.stat().st_size:
            raise RuntimeError("Empty backup")
        with dump.open("rb") as source:
            compose("exec", "-T", "postgres", "pg_restore", "--file=/dev/null", stdin=source)
        if kind == "predeploy":
            for file in (APP / ".env.production", CONFIG / COMPOSE, CONFIG / "Caddyfile"):
                shutil.copyfile(file, folder / file.name)
        # The operator can download dumps over SSH. Config copies stay root-only.
        gid = BACKUPS.stat().st_gid
        os.chown(folder, -1, gid)
        os.chown(dump, -1, gid)
        folder.chmod(0o750)
        dump.chmod(0o640)
        folder.rename(final)

    if kind == "daily":
        with (final / "database.dump").open("rb") as archive:
            checksum = hashlib.file_digest(archive, "sha256").hexdigest()
        digest = BACKUPS / ".sha256"
        digest.write_text(checksum + "\n", encoding="ascii")
        os.chown(digest, -1, gid)
        digest.chmod(0o640)
        link = BACKUPS / ".latest"
        link.unlink(missing_ok=True)
        link.hardlink_to(final / "database.dump")
        link.replace(BACKUPS / "latest.dump")
        digest.replace(BACKUPS / "latest.sha256")
    print(f"Archive read successfully: {final}/database.dump", flush=True)
    saved = sorted(p for p in BACKUPS.iterdir() if re.fullmatch(
        rf"{kind}-[0-9]{{8}}T[0-9]{{12}}Z", p.name) and p.is_dir() and not p.is_symlink())
    for old in saved[:-KEEP[kind]]:
        if old != final:
            shutil.rmtree(old)


def start(tag):
    compose("up", "-d", "--no-deps", "--wait", "--wait-timeout", "180", *SERVICES, tag=tag)
    subprocess.run([
        "curl", "--fail", "--silent", "--show-error", "--retry", "4", "--retry-all-errors",
        "--max-time", "10", "--output", "/dev/null",
        "--resolve", "filmflicks.dagmawidelelegne.com:443:127.0.0.1",
        "https://filmflicks.dagmawidelelegne.com/api/auth/session"
    ], check=True)


def persist(env_file, contents, tag):
    if env_file.read_bytes() != contents:
        raise RuntimeError("Configuration changed during deployment")
    owner = env_file.stat()
    with tempfile.NamedTemporaryFile(dir=APP, delete=False) as tmp:
        tmp.write(TAG.sub(b"IMAGE_TAG=" + tag.encode(), contents))
    path = Path(tmp.name)
    try:
        os.chown(path, owner.st_uid, owner.st_gid)
        path.replace(env_file)
    finally:
        path.unlink(missing_ok=True)


def deploy():
    tag = ready_release()
    if not tag:
        print("Waiting for CI to publish both images on main.")
        return
    env_file = APP / ".env.production"
    contents = env_file.read_bytes()
    (current,) = TAG.findall(contents)
    previous = current.decode()
    if tag == previous:
        print(f"Already running {tag}")
        return

    blocked = STATE / "blocked"
    if blocked.exists() and blocked.read_text().strip() == tag:
        raise RuntimeError("This release failed or was interrupted. Inspect the deployment log.")
    for name in (COMPOSE, "Caddyfile"):
        expected = fetch(f"https://raw.githubusercontent.com/{REPO}/{tag}/{name}").decode().strip()
        if any((base / name).read_text().strip() != expected for base in (APP, CONFIG)):
            raise RuntimeError(f"Review and install the changed {name} before deploying.")
    compose("config", "--quiet", tag=tag)
    compose("pull", *SERVICES, tag=tag)
    backup("predeploy")
    if ready_release() != tag:
        print("Main moved during preparation. Skipping stale release.")
        return

    # A broken release must not repeatedly run migrations or restart the app.
    blocked.write_text(tag)
    compose("run", "--rm", "--no-deps", "backend", "python", "create_tables.py", tag=tag)
    try:
        start(tag)
        persist(env_file, contents, tag)
    except Exception:
        print(f"Startup or configuration failed. Rolling the app back to {previous}.", flush=True)
        start(previous)
        raise
    print(f"Deployed {tag}", flush=True)
    blocked.unlink()
    # Only remove the superseded pair from our own previous successful deploy.
    history = STATE / "previous"
    old = history.read_text().strip() if history.exists() else ""
    history.write_text(previous)
    if SHA.fullmatch(old) and old not in (previous, tag):
        for service in SERVICES:
            subprocess.run(["docker", "image", "rm",
                            f"ghcr.io/dagmawidelelegne/filmflicks-{service}:{old}"], check=False)


if __name__ == "__main__":
    os.umask(0o077)
    if sys.argv[1:] == ["backup"]:
        backup("daily")
    elif sys.argv[1:] == ["deploy"]:
        deploy()
    elif sys.argv[1:] == ["check"]:
        compose("config", "--quiet")
        ready_release()
        print("Compose and public GitHub access verified.")
    else:
        sys.exit("Use check, deploy, or backup.")
