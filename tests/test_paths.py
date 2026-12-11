import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from unittest.mock import patch

from paths import GamePaths


class GamePathsTests(unittest.TestCase):
    def setUp(self):
        self.game_root = Path("E:/CalabiYau")
        self.appdata = Path("C:/Users/tester/AppData/Local")
        self.paths = GamePaths(self.game_root, local_appdata=self.appdata)

    def test_default_game_data_uses_windows_local_appdata(self):
        with patch.dict("os.environ", {"LOCALAPPDATA": str(self.appdata)}):
            self.assertEqual(GamePaths(self.game_root).local_appdata, self.appdata)

    def test_launcher_and_game_exe(self):
        self.assertEqual(self.paths.launcher_exe, self.game_root / "CalabiYau.exe")
        self.assertEqual(
            self.paths.game_exe,
            self.game_root / "Calabiyau" / "CalabiyauGame" / "Calabiyau.exe",
        )

    def test_required_launcher_db_is_listed(self):
        required = [item for item in self.paths.base_files() if item.required]
        self.assertEqual(len(required), 1)
        self.assertEqual(required[0].source, self.game_root / "storage" / "mssdk.db")
        self.assertEqual(required[0].relative, Path("storage") / "mssdk.db")

    def test_optional_game_root_files(self):
        sources = {item.source for item in self.paths.base_files()}
        self.assertIn(self.game_root / "userconfig.ini", sources)
        self.assertIn(self.game_root / "ADS.dat", sources)

    def test_appdata_files(self):
        sources = {item.source for item in self.paths.base_files()}
        saved = self.appdata / "Calabiyau" / "Saved"
        self.assertIn(
            saved / "Config" / "WindowsNoEditor" / "Game.ini",
            sources,
        )
        self.assertIn(saved / "SdkCache" / "mssdk.db", sources)

    def test_live_files_includes_existing_sqlite_sidecars(self):
        import tempfile

        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            storage = root / "storage"
            storage.mkdir()
            db = storage / "mssdk.db"
            wal = storage / "mssdk.db-wal"
            shm = storage / "mssdk.db-shm"
            db.write_bytes(b"db")
            wal.write_bytes(b"wal")
            shm.write_bytes(b"shm")
            appdata = root / "appdata"
            appdata.mkdir()
            paths = GamePaths(root, local_appdata=appdata)
            live = {item.source for item in paths.live_files()}
            self.assertIn(wal, live)
            self.assertIn(shm, live)

    def test_live_files_skips_missing_optional_files(self):
        import tempfile

        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            storage = root / "storage"
            storage.mkdir()
            (storage / "mssdk.db").write_bytes(b"db")
            paths = GamePaths(root, local_appdata=root / "appdata")
            live_rel = {item.relative.as_posix() for item in paths.live_files()}
            self.assertIn("storage/mssdk.db", live_rel)
            self.assertNotIn("userconfig.ini", live_rel)
            self.assertNotIn("ADS.dat", live_rel)

    def test_tracked_files_include_missing_sidecars(self):
        import tempfile

        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            (root / "storage").mkdir()
            paths = GamePaths(root, local_appdata=root / "appdata")
            relatives = {item.relative.as_posix() for item in paths.tracked_files()}
            self.assertIn("storage/mssdk.db", relatives)
            self.assertIn("storage/mssdk.db-wal", relatives)
            self.assertIn("storage/mssdk.db-shm", relatives)
            self.assertIn("appdata/SdkCache/mssdk.db-wal", relatives)
            self.assertEqual(paths.live_files(), [])


if __name__ == "__main__":
    unittest.main()
