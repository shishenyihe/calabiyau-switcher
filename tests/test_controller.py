import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from controller import LaunchError, _launch_exe, ProcessesRunning, SwitcherController, default_vault
from paths import GamePaths
from processes import BlockingProcess
from profiles import ProfileStore
from snapshot import SnapshotService


class SwitcherControllerTests(unittest.TestCase):
    def setUp(self):
        self._ctx = tempfile.TemporaryDirectory()
        self.root = Path(self._ctx.name)
        self.game_root = self.root / "game"
        self.appdata = self.root / "appdata"
        (self.game_root / "storage").mkdir(parents=True)
        (self.game_root / "storage" / "mssdk.db").write_bytes(b"db")
        (self.game_root / "CalabiYau.exe").write_bytes(b"exe")
        ini = (
            self.appdata
            / "Calabiyau"
            / "Saved"
            / "Config"
            / "WindowsNoEditor"
            / "Game.ini"
        )
        ini.parent.mkdir(parents=True)
        ini.write_text(
            "[/Script/PMGame.PMLoginDataCenter]\nLoginAccount=111\n",
            encoding="utf-8",
        )
        self.paths = GamePaths(self.game_root, local_appdata=self.appdata)
        self.store = ProfileStore(self.root / "vault")
        self.snapshot = SnapshotService(self.paths, self.store)
        self.blocking: list[BlockingProcess] = []
        self.stopped: list[int] = []
        self.launched: list[Path] = []
        self.ctrl = SwitcherController(
            paths=self.paths,
            store=self.store,
            snapshot=self.snapshot,
            list_blocking=lambda: list(self.blocking),
            stop_blocking=self._stop,
            launch_fn=lambda exe: self.launched.append(exe),
        )

    def _stop(self) -> list[BlockingProcess]:
        remaining = list(self.blocking)
        self.stopped.extend(p.pid for p in remaining)
        self.blocking.clear()
        return []

    def tearDown(self):
        self._ctx.cleanup()

    def _write_login(self, account: str | None, open_id: str | None = None) -> None:
        ini = self.paths.game_ini
        ini.parent.mkdir(parents=True, exist_ok=True)
        lines = ["[/Script/PMGame.PMLoginDataCenter]"]
        if account is not None:
            lines.append(f"LoginAccount={account}")
        if open_id is not None:
            lines.append(f"OpenId={open_id}")
        ini.write_text("\n".join(lines) + "\n", encoding="utf-8")

    def test_default_vault_uses_windows_local_appdata(self):
        with patch.dict("os.environ", {"LOCALAPPDATA": str(self.appdata)}):
            self.assertEqual(default_vault(), self.appdata / "CalabiYauSwitcher")

    def test_save_and_list(self):
        meta = self.ctrl.save_current("大号")
        listed = self.ctrl.list_profiles()
        self.assertEqual(listed[0].id, meta.id)
        self.assertEqual(listed[0].name, "大号")

    def test_switch_refuses_when_game_running_without_stop(self):
        self.ctrl.save_current("大号")
        self.blocking = [BlockingProcess(name="CalabiYau.exe", pid=9)]
        with self.assertRaises(ProcessesRunning) as ctx:
            self.ctrl.switch_to(self.store.list_profiles()[0].id, stop_if_running=False)
        self.assertEqual(ctx.exception.processes[0].pid, 9)
        self.assertEqual(self.stopped, [])

    def test_switch_stops_then_restores(self):
        a = self.ctrl.save_current("A")
        (self.game_root / "storage" / "mssdk.db").write_bytes(b"other")
        self.blocking = [BlockingProcess(name="Calabiyau.exe", pid=8)]
        self.ctrl.switch_to(a.id, stop_if_running=True, launch=False)
        self.assertEqual(self.stopped, [8])
        self.assertEqual((self.game_root / "storage" / "mssdk.db").read_bytes(), b"db")
        self.assertEqual(self.launched, [])

    def test_switch_and_launch(self):
        a = self.ctrl.save_current("A")
        self.ctrl.switch_to(a.id, stop_if_running=True, launch=True)
        self.assertEqual(self.launched, [self.paths.launcher_exe])

    def test_current_status_distinguishes_content_with_same_identity(self):
        first = self.ctrl.save_current("测试档案 A")
        (self.game_root / "storage" / "mssdk.db").write_bytes(b"db2")
        self.ctrl.save_current("测试档案 B")
        self.ctrl.switch_to(first.id, launch=False)
        status = self.ctrl.current_status()
        names = [meta.name for meta in status.matched_profiles]
        self.assertEqual(names, ["测试档案 A"])
        self.assertEqual(status.unique_profile.id, first.id)

    def test_current_status_detects_changes_to_optional_ini(self):
        self._write_login("111", "openid-a")
        first = self.ctrl.save_current("A")
        self._write_login("111", "openid-b")
        second = self.ctrl.save_current("B")
        status = self.ctrl.current_status()
        self.assertEqual([meta.id for meta in status.matched_profiles], [second.id])
        self._write_login("111", "openid-a")
        status = self.ctrl.current_status()
        self.assertEqual([meta.id for meta in status.matched_profiles], [first.id])

    def test_changed_live_files_do_not_fall_back_to_legacy_account(self):
        self._write_login("111", None)
        self.ctrl.save_current("旧一")
        self.ctrl.save_current("旧二")
        self._write_login("111", "openid-new")
        status = self.ctrl.current_status()
        self.assertEqual(status.matched_profiles, [])
        self.assertEqual(status.match_state, "unmatched")

    def test_current_status_matches_by_optional_file_presence(self):
        self.paths.game_ini.unlink()
        status = self.ctrl.current_status()
        self.assertEqual(status.matched_profiles, [])

    def test_other_profile_with_same_content(self):
        self.ctrl.save_current("测试档案 A")
        other = self.ctrl.other_profile_with_same_content("测试档案 B")
        self.assertIsNotNone(other)
        self.assertEqual(other.name, "测试档案 A")
        self.assertIsNone(self.ctrl.other_profile_with_same_content("测试档案 A"))

    def test_other_profile_compares_bytes_instead_of_meta(self):
        self._write_login("111", "openid-a")
        self.ctrl.save_current("A")
        self._write_login("111", "openid-b")
        self.assertIsNone(self.ctrl.other_profile_with_same_content("B"))
        self._write_login("111", "openid-a")
        other = self.ctrl.other_profile_with_same_content("B")
        self.assertIsNotNone(other)
        self.assertEqual(other.name, "A")

    def test_delete_profile_clears_current(self):
        meta = self.ctrl.save_current("大号")
        self.ctrl.delete_profile(meta.id)
        self.assertEqual(self.ctrl.list_profiles(), [])
        self.assertEqual(self.ctrl.current_status().matched_profiles, [])

    def test_rename_profile(self):
        meta = self.ctrl.save_current("大号")
        renamed = self.ctrl.rename_profile(meta.id, "小号")
        self.assertEqual(renamed.name, "小号")
        self.assertEqual(self.ctrl.current_status().matched_profiles[0].name, "小号")

    def test_launcher_requests_elevation_only_on_740(self):
        exe = self.paths.launcher_exe
        error = OSError("elevation required")
        error.winerror = 740
        with patch("controller.subprocess.Popen", side_effect=error), patch("os.startfile") as start:
            _launch_exe(exe)
            start.assert_called_once_with(str(exe), "runas", cwd=str(exe.parent))

    def test_no_elevation_for_normal_launch_or_access_error(self):
        with patch("controller.subprocess.Popen") as launch, patch("os.startfile") as start:
            _launch_exe(self.paths.launcher_exe)
            launch.assert_called_once()
            launch.side_effect = PermissionError("denied")
            with self.assertRaises(PermissionError):
                _launch_exe(self.paths.launcher_exe)
            start.assert_not_called()

    def test_cancel_elevation_preserves_switch(self):
        profile = self.ctrl.save_current("A")
        db = self.game_root / "storage" / "mssdk.db"
        db.write_bytes(b"changed")
        error = OSError("cancelled")
        error.winerror = 1223
        with patch.object(self.ctrl, "_launch_fn", side_effect=error):
            with self.assertRaisesRegex(LaunchError, "取消"):
                self.ctrl.switch_to(profile.id, launch=True)
        self.assertEqual(db.read_bytes(), b"db")

    def test_set_game_root_requires_launcher(self):
        with self.assertRaises(ValueError):
            self.ctrl.set_game_root(self.root / "missing")
        self.ctrl.set_game_root(self.game_root)
        self.assertTrue(self.ctrl.game_root_valid())
        self.assertEqual(self.ctrl.paths.game_root, self.game_root)


if __name__ == "__main__":
    unittest.main()
