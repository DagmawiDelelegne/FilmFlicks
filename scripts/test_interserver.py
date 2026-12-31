import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import interserver as jobs

OLD, NEW = "a" * 40, "b" * 40


class MaintenanceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        for var in ("APP", "CONFIG", "STATE", "BACKUPS"):
            path = root / var
            path.mkdir()
            self.enterContext(patch.object(jobs, var, path))
        if os.name == "nt":
            self.enterContext(patch.object(os, "chown", create=True))
            self.enterContext(patch.object(os, "link", side_effect=shutil.copyfile))
        self.env = jobs.APP / ".env.production"
        self.env.write_bytes(f"IMAGE_TAG={OLD}\r\nFOO=keep\r\n".encode())
        for folder in (jobs.APP, jobs.CONFIG):
            for name in ("Caddyfile", jobs.COMPOSE):
                (folder / name).write_text("config\n")
        self.compose = self.enterContext(patch.object(jobs, "compose"))
        self.fetch = self.enterContext(patch.object(jobs, "fetch", return_value=b"config"))
        self.start = self.enterContext(patch.object(jobs, "start"))

    def test_current_main_requires_own_success_marker(self):
        for context, state, result in [("other", "success", None),
                                       ("interserver/images-ready", "pending", None),
                                       ("interserver/images-ready", "success", NEW)]:
            self.fetch.return_value = json.dumps({
                "sha": NEW, "statuses": [{"context": context, "state": state}]
            })
            self.assertEqual(jobs.ready_release(), result)
        self.fetch.return_value = '{"sha":"invalid","statuses":[]}'
        with self.assertRaises(ValueError):
            jobs.ready_release()

    @staticmethod
    def dump(*args, **io):
        if "stdout" in io:
            io["stdout"].write(b"test archive")

    def test_unpublished_and_current_release_do_nothing(self):
        with patch.object(jobs, "ready_release", side_effect=[None, OLD]):
            jobs.deploy()
            jobs.deploy()
        self.compose.assert_not_called()

    def test_failed_validation_preserves_last_good_backup_and_blocks_migration(self):
        self.compose.side_effect = self.dump
        jobs.backup("daily")

        def reject(*args, **io):
            if "stdin" in io:
                raise RuntimeError("unreadable")
            self.dump(*args, **io)

        self.compose.side_effect = reject
        with patch.object(jobs, "ready_release", return_value=NEW):
            with self.assertRaisesRegex(RuntimeError, "unreadable"):
                jobs.deploy()
        self.start.assert_not_called()
        self.assertFalse(list(jobs.BACKUPS.glob("predeploy-*")))
        self.assertFalse(any(c.args[0] == "run" for c in self.compose.call_args_list))
        self.assertEqual((jobs.BACKUPS / "latest.dump").read_bytes(), b"test archive")
        self.assertEqual((jobs.BACKUPS / "latest.sha256").read_text().strip(),
                         hashlib.sha256(b"test archive").hexdigest())

    def test_rotation_keeps_separate_histories(self):
        self.compose.side_effect = self.dump
        with patch.dict(jobs.KEEP, daily=2, predeploy=1):
            for kind in ("daily", "predeploy", "daily", "predeploy", "daily"):
                jobs.backup(kind)
        self.assertEqual(len(list(jobs.BACKUPS.glob("daily-*"))), 2)
        self.assertEqual(len(list(jobs.BACKUPS.glob("predeploy-*"))), 1)

    def test_bad_daily_dump_never_replaces_a_verified_copy(self):
        self.compose.side_effect = self.dump
        jobs.backup("daily")
        self.compose.side_effect = None
        with self.assertRaisesRegex(RuntimeError, "Empty backup"):
            jobs.backup("daily")
        self.assertEqual((jobs.BACKUPS / "latest.dump").read_bytes(), b"test archive")
        self.assertEqual(len(list(jobs.BACKUPS.glob("daily-*"))), 1)

    def test_postgres_archive_with_ci_database(self):
        container = os.environ.get("TEST_POSTGRES_CONTAINER")
        if not container:
            self.skipTest("Requires the PostgreSQL 16 service in CI")

        def execute(*args, **io):
            self.assertEqual(args[:3], ("exec", "-T", "postgres"))
            subprocess.run(["docker", "exec", "-i", container, *args[3:]], check=True, **io)

        self.compose.side_effect = execute
        jobs.backup("daily")
        with (jobs.BACKUPS / "latest.dump").open("rb") as dump:
            self.assertEqual(dump.read(5), b"PGDMP")

    def test_stale_release_stops_before_migration(self):
        self.compose.side_effect = self.dump
        with patch.object(jobs, "ready_release", side_effect=[NEW, None]):
            jobs.deploy()
        self.start.assert_not_called()
        self.assertFalse(any(c.args[0] == "run" for c in self.compose.call_args_list))

    def test_app_rolls_back_and_does_not_loop_on_failure(self):
        self.compose.side_effect = self.dump
        self.start.side_effect = [RuntimeError("health"), None]
        with patch.object(jobs, "ready_release", return_value=NEW):
            with self.assertRaisesRegex(RuntimeError, "health"):
                jobs.deploy()
            with self.assertRaisesRegex(RuntimeError, "interrupted"):
                jobs.deploy()
        self.assertEqual([c.args[0] for c in self.start.call_args_list], [NEW, OLD])
        self.assertIn(OLD, self.env.read_text())

    def test_success_preserves_private_env_and_stops_on_config_drift(self):
        self.compose.side_effect = self.dump
        with patch.object(jobs, "ready_release", return_value=NEW):
            self.fetch.return_value = b"changed"
            with self.assertRaisesRegex(RuntimeError, "Review"):
                jobs.deploy()
            self.compose.assert_not_called()
            self.fetch.return_value = b"config"
            jobs.deploy()
        self.assertEqual(self.env.read_bytes(), f"IMAGE_TAG={NEW}\r\nFOO=keep\r\n".encode())
        self.assertEqual((jobs.STATE / "previous").read_text(), OLD)
        self.assertEqual([c.args[0] for c in self.compose.call_args_list],
                         ["config", "pull", "exec", "exec", "run"])


if __name__ == "__main__":
    unittest.main()
