import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from detect import (
    UNCONFIGURED_ROOT,
    find_candidates,
    is_valid_game_root,
    read_configured_game_root,
    resolve_startup_game_root,
    write_game_root,
)


class DetectTests(unittest.TestCase):
    def setUp(self):
        self._ctx = tempfile.TemporaryDirectory()
        self.root = Path(self._ctx.name)

    def tearDown(self):
        self._ctx.cleanup()

    def _make_install(self, folder: Path) -> Path:
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "CalabiYau.exe").write_bytes(b"exe")
        return folder

    def test_valid_root_requires_launcher(self):
        missing = self.root / "empty"
        missing.mkdir()
        self.assertFalse(is_valid_game_root(missing))
        install = self._make_install(self.root / "CalabiYau")
        self.assertTrue(is_valid_game_root(install))

    def test_find_candidates_from_injected_locations(self):
        a = self._make_install(self.root / "E" / "CalabiYau")
        b = self._make_install(self.root / "other" / "CalabiYau")
        empty = self.root / "D" / "CalabiYau"
        empty.mkdir(parents=True)
        found = find_candidates(
            drive_roots=[a, empty],
            shortcut_targets=[b / "CalabiYau.exe"],
            uninstall_locations=[( "卡拉比丘", str(b) )],
        )
        self.assertEqual(found, [a, b])

    def test_uninstall_ignores_unrelated_names(self):
        install = self._make_install(self.root / "Game")
        found = find_candidates(
            drive_roots=[],
            shortcut_targets=[],
            uninstall_locations=[("Some Other Game", str(install))],
        )
        self.assertEqual(found, [])

    def test_config_roundtrip_and_reject_invalid(self):
        vault = self.root / "vault"
        install = self._make_install(self.root / "CalabiYau")
        self.assertIsNone(read_configured_game_root(vault))
        write_game_root(vault, install)
        self.assertEqual(read_configured_game_root(vault), install)
        write_game_root(vault, self.root / "missing")
        self.assertIsNone(read_configured_game_root(vault))

    def test_startup_does_not_persist_missing_default(self):
        vault = self.root / "vault2"
        root = resolve_startup_game_root(vault)
        self.assertFalse(is_valid_game_root(root))
        self.assertEqual(root, UNCONFIGURED_ROOT)
        self.assertIsNone(read_configured_game_root(vault))


    def test_startup_uses_configured_directory(self):
        vault = self.root / "vault"
        install = self._make_install(self.root / "CalabiYau")
        write_game_root(vault, install)
        self.assertEqual(resolve_startup_game_root(vault), install)


if __name__ == "__main__":
    unittest.main()
