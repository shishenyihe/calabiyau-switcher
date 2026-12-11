"""Regression coverage for file comparison; fixtures never use real credentials."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from controller import SwitcherController
from paths import GamePaths
from profiles import ProfileStore
from snapshot import SignatureUnavailable, SnapshotService


class ContentMatchingTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.paths = GamePaths(self.base / "game", self.base / "appdata")
        self.db = self.paths.game_root / "storage" / "mssdk.db"
        self.db.parent.mkdir(parents=True)
        self.db.write_bytes(b"credential-a")
        self.paths.launcher_exe.write_bytes(b"exe")
        self.paths.game_ini.parent.mkdir(parents=True)
        self.paths.game_ini.write_text(
            "[/Script/PMGame.PMLoginDataCenter]\nLoginAccount=111\nOpenId=same\n",
            encoding="utf-8",
        )
        self.store = ProfileStore(self.base / "vault")
        self.snapshot = SnapshotService(self.paths, self.store)
        self.ctrl = SwitcherController(
            self.paths, self.store, self.snapshot,
            list_blocking=lambda: [], stop_blocking=lambda: [], launch_fn=lambda exe: None,
        )

    def test_same_identity_different_credentials_only_matches_correct_snapshot(self):
        first = self.ctrl.save_current("A")
        self.db.write_bytes(b"credential-b")
        second = self.ctrl.save_current("B")
        status = self.ctrl.current_status()
        self.assertEqual(status.match_state, "unique")
        self.assertEqual([p.id for p in status.matched_profiles], [second.id])
        self.ctrl.switch_to(first.id)
        self.assertEqual(self.ctrl.current_status().unique_profile.id, first.id)

    def test_wal_content_is_part_of_comparison(self):
        wal = self.db.with_name("mssdk.db-wal")
        wal.write_bytes(b"wal-a")
        first = self.ctrl.save_current("A")
        wal.write_bytes(b"wal-b")
        second = self.ctrl.save_current("B")
        self.assertNotEqual(self.snapshot.content_signature(first.id), self.snapshot.content_signature(second.id))
        self.assertEqual(self.ctrl.current_status().unique_profile.id, second.id)

    def test_optional_empty_file_differs_from_absence(self):
        first = self.ctrl.save_current("absent")
        self.db.with_name("mssdk.db-wal").write_bytes(b"")
        second = self.ctrl.save_current("empty")
        self.assertNotEqual(self.snapshot.content_signature(first.id), self.snapshot.content_signature(second.id))

    def test_shm_content_and_presence_do_not_affect_comparison(self):
        first = self.ctrl.save_current("A")
        shm = self.db.with_name("mssdk.db-shm")
        shm.write_bytes(b"transient-index")
        second = self.ctrl.save_current("B")
        shm.write_bytes(b"updated-index")
        self.assertEqual(self.snapshot.content_signature(first.id), self.snapshot.content_signature(second.id))
        self.assertEqual(self.ctrl.current_status().match_state, "multiple")

    def test_identical_snapshots_are_ambiguous_even_with_last_id(self):
        first = self.ctrl.save_current("A")
        second = self.ctrl.save_current("B")
        self.store.write_last_profile_id(first.id)
        status = self.ctrl.current_status()
        self.assertEqual(status.match_state, "multiple")
        self.assertEqual({p.id for p in status.matched_profiles}, {first.id, second.id})
        self.assertIsNone(status.unique_profile)

    def test_legacy_identity_fields_are_ignored_without_rewriting_metadata(self):
        meta = self.ctrl.save_current("legacy")
        path = self.store.profile_dir(meta.id) / "meta.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        data.update(login_account="mock-account", fingerprint="mock-fingerprint")
        path.write_text(json.dumps(data), encoding="utf-8")
        before = path.read_bytes()
        self.assertEqual(self.ctrl.current_status().unique_profile.id, meta.id)
        self.assertEqual(self.store.get(meta.id), meta)
        self.assertEqual(path.read_bytes(), before)

    def test_external_file_update_does_not_use_last_selection(self):
        self.ctrl.save_current("A")
        self.db.write_bytes(b"official-launcher-update")
        status = self.ctrl.current_status()
        self.assertEqual(status.match_state, "unmatched")
        self.assertEqual(status.matched_profiles, [])

    def test_missing_live_required_file_is_unavailable(self):
        self.ctrl.save_current("A")
        self.db.unlink()
        self.assertEqual(self.ctrl.current_status().match_state, "unavailable")

    def test_broken_profile_does_not_prevent_matching_other_profile(self):
        broken = self.ctrl.save_current("broken")
        good = self.ctrl.save_current("good")
        (self.store.files_dir(broken.id) / "storage" / "mssdk.db").unlink()
        status = self.ctrl.current_status()
        self.assertEqual(status.unique_profile.id, good.id)
        self.assertIn(broken.id, status.unavailable_profile_ids)

    def test_read_error_returns_unavailable(self):
        self.ctrl.save_current("A")
        with patch("snapshot._sha256", side_effect=PermissionError("busy")):
            self.assertEqual(self.ctrl.current_status().match_state, "unavailable")

    def test_mutation_during_read_is_rejected(self):
        import snapshot
        real_hash = snapshot._sha256

        def changing_hash(path):
            result = real_hash(path)
            if path == self.db:
                self.db.write_bytes(b"changed-during-read")
            return result

        with patch("snapshot._sha256", side_effect=changing_hash):
            with self.assertRaises(SignatureUnavailable):
                self.snapshot.content_signature()

    def test_live_change_while_comparing_profiles_is_rejected(self):
        self.ctrl.save_current("A")
        original = self.snapshot.content_signature

        def changing_signature(profile_id=None):
            result = original(profile_id)
            if profile_id is not None:
                self.db.write_bytes(b"changed-after-live-hash")
            return result

        with patch.object(self.snapshot, "content_signature", side_effect=changing_signature):
            self.assertEqual(self.ctrl.current_status().match_state, "unavailable")

    def test_duplicate_check_uses_content_and_ignores_same_name(self):
        first = self.ctrl.save_current("A")
        self.assertEqual(self.ctrl.other_profile_with_same_content("B").id, first.id)
        self.assertIsNone(self.ctrl.other_profile_with_same_content(" A "))
        self.db.write_bytes(b"different")
        self.assertIsNone(self.ctrl.other_profile_with_same_content("B"))


if __name__ == "__main__":
    unittest.main()
