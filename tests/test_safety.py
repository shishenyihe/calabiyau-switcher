import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from detect import is_valid_game_root
from paths import GamePaths
from processes import list_blocking_processes
from profiles import ProfileStore
from snapshot import SnapshotService, RestoreError


class SafetyTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.paths = GamePaths(root / "game", root / "local")
        self.store = ProfileStore(root / "vault")
        self.service = SnapshotService(self.paths, self.store)
        self.db = self.paths.game_root / "storage" / "mssdk.db"
        self.db.parent.mkdir(parents=True)
        self.db.write_bytes(b"A")
        self.paths.game_ini.parent.mkdir(parents=True)
        self.paths.game_ini.write_bytes(b"settings")
        self.meta = self.service.save_profile("A")
        self.db.write_bytes(b"B")
        self.folder = self.store.profile_dir(self.meta.id)

    def test_reject_invalid_ids(self):
        for value in ("../outside", "C:/temp", "abc", "", "f"*13, "g"*12):
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.store.profile_dir(value)

    def test_corrupt_or_mismatched_metadata_is_isolated(self):
        other = self.service.save_profile("B")
        for data in ("{", "[]", '{"id":"../bad","name":"A","saved_at":"t"}'):
            (self.folder / "meta.json").write_text(data)
            self.assertEqual(self.store.list_profiles(), [other])
            self.assertEqual(self.store.skipped_count, 1)

    def test_missing_optional_file_cannot_erase_live_settings(self):
        (self.folder / "files/appdata/Game.ini").unlink()
        self.assert_rejected()

    def test_changed_snapshot_rejected(self):
        (self.folder / "files/storage/mssdk.db").write_bytes(b"changed")
        self.assert_rejected()

    def test_missing_manifest_rejected(self):
        (self.folder / "manifest.json").unlink()
        self.assert_rejected()

    def assert_rejected(self):
        with self.assertRaises(RestoreError):
            self.service.restore_profile(self.meta.id)
        self.assertFalse(self.store.rollback_dir.exists())
        self.assertEqual(self.db.read_bytes(), b"B")
        self.assertEqual(self.paths.game_ini.read_bytes(), b"settings")

    def test_legacy_manifest_without_hashes(self):
        path = self.folder / "manifest.json"
        data = json.loads(path.read_text())
        for item in data:
            item.pop("sha256", None)
        path.write_text(json.dumps(data))
        self.service.restore_profile(self.meta.id)
        self.assertEqual(self.db.read_bytes(), b"A")

    def test_clear_only_backup(self):
        self.service.restore_profile(self.meta.id)
        self.store.clear_rollback()
        self.assertFalse(self.store.rollback_dir.exists())
        self.assertTrue(self.folder.exists())
        self.assertEqual(self.db.read_bytes(), b"A")

    def test_tasklist_errors(self):
        for code, stdout in ((1, "error"), (0, ""), (0, "invalid")):
            with self.subTest(code=code, stdout=stdout), patch(
                "processes._run_hidden", return_value=subprocess.CompletedProcess([], code, stdout)
            ), self.assertRaises(OSError):
                list_blocking_processes()

    def test_lone_exe_is_not_an_install(self):
        exe = self.paths.local_appdata / "CalabiYau.exe"
        exe.write_bytes(b"stub")
        self.assertFalse(is_valid_game_root(exe.parent))

    def test_hardlinked_live_file_rejected(self):
        other = self.paths.local_appdata / "other"
        other.hardlink_to(self.db)
        with self.assertRaises(OSError):
            self.service.restore_profile(self.meta.id)
        self.assertEqual(other.read_bytes(), b"B")
