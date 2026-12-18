import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from paths import GamePaths
from profiles import ProfileStore
from snapshot import RequiredFileMissing, RestoreError, SignatureUnavailable, SnapshotError, SnapshotService


class ProfileStoreTests(unittest.TestCase):
    def setUp(self):
        self._tmp = self._make_tmp()
        self.store = ProfileStore(self._tmp / "vault")

    def _make_tmp(self):
        import tempfile

        self._ctx = tempfile.TemporaryDirectory()
        return Path(self._ctx.name)

    def tearDown(self):
        self._ctx.cleanup()

    def test_starts_empty(self):
        self.assertEqual(self.store.list_profiles(), [])

    def test_write_and_list_only_required_metadata(self):
        meta = self.store.write_meta("abcabcabcabc", "测试档案")
        self.assertEqual(self.store.list_profiles(), [meta])
        path = self.store.profile_dir(meta.id) / "meta.json"
        raw = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(raw, {"id": meta.id, "name": meta.name, "saved_at": meta.saved_at})

    def test_last_profile_id_roundtrip(self):
        self.store.write_last_profile_id("abcabcabcabc")
        self.assertEqual(self.store.read_last_profile_id(), "abcabcabcabc")

    def test_delete_profile_clears_last_id(self):
        self.store.write_meta("abcabcabcabc", "大号")
        (self.store.files_dir("abcabcabcabc")).mkdir(parents=True)
        self.store.write_last_profile_id("abcabcabcabc")
        self.store.delete("abcabcabcabc")
        self.assertEqual(self.store.list_profiles(), [])
        self.assertFalse(self.store.profile_dir("abcabcabcabc").exists())
        self.assertIsNone(self.store.read_last_profile_id())

    def test_rename_profile_keeps_id(self):
        self.store.write_meta("abcabcabcabc", "大号")
        renamed = self.store.rename("abcabcabcabc", "小号")
        self.assertEqual(renamed.id, "abcabcabcabc")
        self.assertEqual(renamed.name, "小号")
        self.assertEqual(self.store.get("abcabcabcabc").name, "小号")

    def test_rename_rejects_duplicate_name(self):
        self.store.write_meta("aaaaaaaaaaaa", "大号")
        self.store.write_meta("bbbbbbbbbbbb", "小号")
        with self.assertRaises(ValueError):
            self.store.rename("bbbbbbbbbbbb", "大号")

    def test_rename_discards_legacy_identity_fields(self):
        self.store.write_meta("abcabcabcabc", "测试档案")
        path = self.store.profile_dir("abcabcabcabc") / "meta.json"
        raw = json.loads(path.read_text(encoding="utf-8"))
        raw.update(login_account="mock-account", fingerprint="mock-fingerprint")
        path.write_text(json.dumps(raw), encoding="utf-8")

        renamed = self.store.rename("abcabcabcabc", "重命名档案")

        self.assertEqual(renamed.saved_at, raw["saved_at"])
        updated = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(set(updated), {"id", "name", "saved_at"})


class SnapshotTests(unittest.TestCase):
    def setUp(self):
        import tempfile

        self._ctx = tempfile.TemporaryDirectory()
        self.root = Path(self._ctx.name)
        self.game_root = self.root / "game"
        self.appdata = self.root / "appdata"
        self.vault = self.root / "vault"
        (self.game_root / "storage").mkdir(parents=True)
        self.paths = GamePaths(self.game_root, local_appdata=self.appdata)
        self.store = ProfileStore(self.vault)
        self.svc = SnapshotService(self.paths, self.store)

    def tearDown(self):
        self._ctx.cleanup()

    def _write_live(self, *, account: str = "111", db: bytes = b"db-a", ads: bytes | None = b"ads-a"):
        (self.game_root / "storage" / "mssdk.db").write_bytes(db)
        (self.game_root / "userconfig.ini").write_text("IdsAutoLogin=true\n", encoding="utf-8")
        if ads is not None:
            (self.game_root / "ADS.dat").write_bytes(ads)
        ini = self.paths.game_ini
        ini.parent.mkdir(parents=True, exist_ok=True)
        ini.write_text(
            "[/Script/PMGame.PMLoginDataCenter]\n"
            f"LoginAccount={account}\n"
            "OpenId=mock-openid\n"
            "AccessToken=mock-token\n",
            encoding="utf-8",
        )

    def test_save_fails_when_required_db_missing(self):
        with self.assertRaises(RequiredFileMissing):
            self.svc.save_profile("大号")

    def test_save_copies_live_files(self):
        self._write_live()
        meta = self.svc.save_profile("大号")
        self.assertEqual(meta.name, "大号")
        files_dir = self.store.files_dir(meta.id)
        self.assertTrue((files_dir / "storage" / "mssdk.db").is_file())
        self.assertTrue((files_dir / "userconfig.ini").is_file())
        self.assertTrue((files_dir / "ADS.dat").is_file())
        self.assertTrue((files_dir / "appdata" / "Game.ini").is_file())
        saved_ini = (files_dir / "appdata" / "Game.ini").read_text(encoding="utf-8")
        self.assertIn("LoginAccount=111", saved_ini)

    def test_save_succeeds_without_optional_ads(self):
        self._write_live(ads=None)
        meta = self.svc.save_profile("无广告")
        self.assertFalse((self.store.files_dir(meta.id) / "ADS.dat").exists())

    def test_restore_overwrites_live_files(self):
        self._write_live(account="111", db=b"db-a")
        a = self.svc.save_profile("A")
        self._write_live(account="222", db=b"db-b")
        b = self.svc.save_profile("B")
        self.assertEqual((self.game_root / "storage" / "mssdk.db").read_bytes(), b"db-b")
        self.svc.restore_profile(a.id)
        self.assertEqual((self.game_root / "storage" / "mssdk.db").read_bytes(), b"db-a")
        self.assertEqual(self.paths.game_ini.read_text(encoding="utf-8").split("LoginAccount=")[1].splitlines()[0], "111")
        self.assertEqual(b.name, "B")

    def test_restore_keeps_rollback_of_previous_live(self):
        self._write_live(account="111", db=b"db-a")
        a = self.svc.save_profile("A")
        self._write_live(account="222", db=b"db-b")
        self.svc.restore_profile(a.id)
        rollback_db = self.store.rollback_dir / "storage" / "mssdk.db"
        self.assertEqual(rollback_db.read_bytes(), b"db-b")

    def test_restore_removes_stale_sidecar(self):
        self._write_live(account="111", db=b"db-a")
        a = self.svc.save_profile("A")
        wal = self.game_root / "storage" / "mssdk.db-wal"
        wal.write_bytes(b"stale-wal")
        self.assertFalse((self.store.files_dir(a.id) / "storage" / "mssdk.db-wal").exists())
        self.svc.restore_profile(a.id)
        self.assertFalse(wal.exists())

    def test_restore_removes_live_only_optional_file(self):
        self._write_live(account="111", db=b"db-a", ads=None)
        a = self.svc.save_profile("A")
        ads = self.game_root / "ADS.dat"
        ads.write_bytes(b"live-only")
        self.svc.restore_profile(a.id)
        self.assertFalse(ads.exists())

    def test_restore_aligns_tracked_files_exactly(self):
        self._write_live(account="111", db=b"db-a")
        a = self.svc.save_profile("A")
        self._write_live(account="222", db=b"db-b", ads=b"ads-b")
        (self.game_root / "storage" / "mssdk.db-shm").write_bytes(b"shm")
        self.svc.restore_profile(a.id)
        live = {item.relative.as_posix() for item in self.paths.live_files()}
        saved = {
            path.relative_to(self.store.files_dir(a.id)).as_posix()
            for path in self.store.files_dir(a.id).rglob("*")
            if path.is_file()
        }
        self.assertEqual(live, saved)

    def test_restore_failure_restores_deleted_files(self):
        self._write_live(account="111", db=b"db-a", ads=None)
        a = self.svc.save_profile("A")
        self._write_live(account="222", db=b"db-b", ads=b"ads-b")
        wal = self.game_root / "storage" / "mssdk.db-wal"
        wal.write_bytes(b"wal-b")

        real_copy = self.svc.copy_file

        def flaky(src: Path, dst: Path) -> None:
            if "profiles" in src.parts:
                raise OSError("disk full")
            real_copy(src, dst)

        self.svc.copy_file = flaky
        with self.assertRaises(RestoreError):
            self.svc.restore_profile(a.id)
        self.assertEqual((self.game_root / "storage" / "mssdk.db").read_bytes(), b"db-b")
        self.assertEqual(wal.read_bytes(), b"wal-b")
        self.assertEqual((self.game_root / "ADS.dat").read_bytes(), b"ads-b")

    def test_restore_refuses_when_required_file_missing(self):
        self._write_live(account="111", db=b"live")
        self.store.write_meta("badbadbadbad", "坏档案")
        self.store.files_dir("badbadbadbad").mkdir(parents=True)
        with self.assertRaises(RestoreError):
            self.svc.restore_profile("badbadbadbad")
        self.assertEqual((self.game_root / "storage" / "mssdk.db").read_bytes(), b"live")
        self.assertFalse(self.store.rollback_dir.exists())

    def test_restore_rejects_unrecognized_snapshot_file_before_writing(self):
        self._write_live()
        saved = self.svc.save_profile("测试档案")
        self._write_live(db=b"current")
        bad_file = self.store.files_dir(saved.id) / "unexpected.txt"
        bad_file.write_bytes(b"unexpected")

        with self.assertRaises(RestoreError):
            self.svc.restore_profile(saved.id)

        self.assertEqual((self.game_root / "storage" / "mssdk.db").read_bytes(), b"current")
        self.assertFalse(self.store.rollback_dir.exists())

    def test_failed_restore_and_rollback_reports_backup_directory(self):
        self._write_live()
        saved = self.svc.save_profile("测试档案")
        self._write_live(db=b"current")
        copy = self.svc.copy_file

        def fail_restore_and_rollback(src, dst):
            if dst.is_relative_to(self.game_root):
                raise OSError("target unavailable")
            copy(src, dst)

        self.svc.copy_file = fail_restore_and_rollback
        with self.assertRaisesRegex(RestoreError, "回滚失败") as error:
            self.svc.restore_profile(saved.id)

        self.assertIn(str(self.store.rollback_dir), str(error.exception))
        self.assertEqual((self.store.rollback_dir / "storage" / "mssdk.db").read_bytes(), b"current")

    def test_rollback_without_manifest_only_copies_back(self):
        self._write_live(account="111", db=b"live")
        legacy = self.store.rollback_dir / "storage"
        legacy.mkdir(parents=True)
        (legacy / "mssdk.db").write_bytes(b"legacy-backup")
        self.svc._restore_rollback()
        self.assertEqual(
            (self.game_root / "storage" / "mssdk.db").read_bytes(), b"legacy-backup"
        )

    def test_restore_failure_rolls_back_live_files(self):
        self._write_live(account="111", db=b"db-a")
        a = self.svc.save_profile("A")
        self._write_live(account="222", db=b"db-b")

        real_copy = self.svc.copy_file
        calls = {"n": 0}

        def flaky(src: Path, dst: Path) -> None:
            calls["n"] += 1
            if calls["n"] > 3 and "profiles" in src.parts:
                raise OSError("disk full")
            real_copy(src, dst)

        self.svc.copy_file = flaky
        with self.assertRaises(RestoreError):
            self.svc.restore_profile(a.id)
        self.assertEqual((self.game_root / "storage" / "mssdk.db").read_bytes(), b"db-b")

    def test_saving_same_name_overwrites_existing_profile(self):
        self._write_live(account="111", db=b"first")
        first = self.svc.save_profile("大号")
        self._write_live(account="111", db=b"second")
        second = self.svc.save_profile("大号")
        self.assertEqual(first.id, second.id)
        self.assertEqual(len(self.store.list_profiles()), 1)
        self.assertEqual(
            (self.store.files_dir(second.id) / "storage" / "mssdk.db").read_bytes(),
            b"second",
        )

    def _profile_bytes(self, profile_id):
        root = self.store.profile_dir(profile_id)
        return {p.relative_to(root).as_posix(): p.read_bytes()
                for p in root.rglob("*") if p.is_file()}

    def test_overwrite_copy_failure_preserves_entire_old_profile(self):
        self._write_live()
        first = self.svc.save_profile("大号")
        before = self._profile_bytes(first.id)
        self._write_live(account="222", db=b"updated")
        real_copy = self.svc.copy_file

        def fail_midway(src, dst):
            real_copy(src, dst)
            if src.name == "ADS.dat":
                raise OSError("disk full")

        self.svc.copy_file = fail_midway
        with self.assertRaises(OSError):
            self.svc.save_profile("大号")
        self.assertEqual(self._profile_bytes(first.id), before)
        self.assertEqual(self.store.get(first.id), first)
        self.assertEqual({p.name for p in self.vault.iterdir()}, {"profiles"})

    def test_overwrite_rejects_corrupted_copy_without_losing_old_profile(self):
        self._write_live()
        first = self.svc.save_profile("大号")
        before = self._profile_bytes(first.id)
        self._write_live(db=b"updated")
        real_copy = self.svc.copy_file

        def corrupt_copy(src, dst):
            real_copy(src, dst)
            if src.name == "mssdk.db":
                dst.write_bytes(b"corrupt")

        self.svc.copy_file = corrupt_copy
        with self.assertRaises(SignatureUnavailable):
            self.svc.save_profile("大号")
        self.assertEqual(self._profile_bytes(first.id), before)

    def test_save_rejects_live_wal_change_during_copy(self):
        self._write_live()
        first = self.svc.save_profile("大号")
        before = self._profile_bytes(first.id)
        wal = self.game_root / "storage" / "mssdk.db-wal"
        real_copy = self.svc.copy_file

        def change_live(src, dst):
            real_copy(src, dst)
            wal.write_bytes(b"new-wal")

        self.svc.copy_file = change_live
        with self.assertRaises(SignatureUnavailable):
            self.svc.save_profile("大号")
        self.assertEqual(self._profile_bytes(first.id), before)

    def test_overwrite_metadata_failure_preserves_old_profile(self):
        self._write_live()
        first = self.svc.save_profile("大号")
        before = self._profile_bytes(first.id)
        self._write_live(db=b"updated")
        with patch.object(ProfileStore, "write_meta", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                self.svc.save_profile("大号")
        self.assertEqual(self._profile_bytes(first.id), before)

    def test_overwrite_commit_failure_restores_old_profile(self):
        self._write_live()
        first = self.svc.save_profile("大号")
        before = self._profile_bytes(first.id)
        self._write_live(db=b"updated")
        target = self.store.profile_dir(first.id)
        real_rename = Path.rename
        calls = []

        def fail_commit(path, destination):
            calls.append((path, destination))
            if Path(destination) == target and path.name == first.id:
                raise OSError("commit blocked")
            return real_rename(path, destination)

        with patch.object(Path, "rename", fail_commit):
            with self.assertRaisesRegex(SnapshotError, "旧档案"):
                self.svc.save_profile("大号")
        self.assertTrue(calls)
        self.assertEqual(self._profile_bytes(first.id), before)
        self.assertEqual(self.store.list_profiles(), [first])

    def test_new_profile_failure_does_not_publish_partial_profile(self):
        self._write_live()

        def fail_copy(src, dst):
            raise OSError("disk full")

        self.svc.copy_file = fail_copy
        with self.assertRaises(OSError):
            self.svc.save_profile("新号")
        self.assertEqual(self.store.list_profiles(), [])
        self.assertFalse(any(self.vault.rglob("meta.json")))

    def test_failed_rollback_keeps_complete_backup_and_reports_location(self):
        self._write_live()
        first = self.svc.save_profile("大号")
        before = self._profile_bytes(first.id)
        self._write_live(db=b"updated")
        target = self.store.profile_dir(first.id)
        real_rename = Path.rename

        def fail_commit_and_rollback(path, destination):
            if Path(destination) == target:
                raise OSError("destination blocked")
            return real_rename(path, destination)

        with patch.object(Path, "rename", fail_commit_and_rollback):
            with self.assertRaisesRegex(SnapshotError, "完整备份保留在") as error:
                self.svc.save_profile("大号")
        backups = list(self.vault.glob(".save-*/previous"))
        self.assertEqual(len(backups), 1)
        backup = backups[0]
        self.assertIn(str(backup), str(error.exception))
        self.assertEqual({p.relative_to(backup).as_posix(): p.read_bytes()
                          for p in backup.rglob("*") if p.is_file()}, before)

    def test_save_ignores_volatile_shm_changes(self):
        self._write_live()
        shm = self.game_root / "storage" / "mssdk.db-shm"
        shm.write_bytes(b"old-index")
        real_copy = self.svc.copy_file

        def change_index(src, dst):
            real_copy(src, dst)
            shm.write_bytes(b"new-index")

        self.svc.copy_file = change_index
        meta = self.svc.save_profile("大号")
        self.assertEqual(self.svc.content_signature(meta.id), self.svc.content_signature())
        self.assertTrue((self.store.files_dir(meta.id) / "storage" / shm.name).is_file())

    def test_overwrite_aligns_optional_files_and_sidecars(self):
        self._write_live()
        wal = self.game_root / "storage" / "mssdk.db-wal"
        shm = self.game_root / "storage" / "mssdk.db-shm"
        wal.write_bytes(b"old-wal")
        first = self.svc.save_profile("大号")
        (self.game_root / "ADS.dat").unlink()
        wal.unlink()
        shm.write_bytes(b"new-shm")
        self.svc.save_profile("大号")
        saved = self.store.files_dir(first.id)
        self.assertFalse((saved / "ADS.dat").exists())
        self.assertFalse((saved / "storage" / wal.name).exists())
        self.assertEqual((saved / "storage" / shm.name).read_bytes(), b"new-shm")
        wal.write_bytes(b"new-wal")
        (self.game_root / "ADS.dat").write_bytes(b"new-ads")
        self.svc.save_profile("大号")
        self.assertEqual((saved / "storage" / wal.name).read_bytes(), b"new-wal")
        self.assertEqual((saved / "ADS.dat").read_bytes(), b"new-ads")


if __name__ == "__main__":
    unittest.main()
