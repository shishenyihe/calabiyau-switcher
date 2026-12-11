"""Launch the built payload against disposable files with ordinary user rights.

No real account paths, no elevation, and no game launch. Close the test window
normally to verify onefile shutdown and temporary-directory cleanup.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from detect import write_game_root
from paths import GamePaths
from profiles import ProfileStore
from snapshot import SnapshotService


def main():
    executable = ROOT / "dist" / "CalabiYauSwitcher.exe"
    if not executable.is_file():
        raise SystemExit("Build dist/CalabiYauSwitcher.exe first")
    with tempfile.TemporaryDirectory(prefix="switcher-packaged-") as temp:
        base = Path(temp)
        test_home = base / "home"
        local = test_home / "AppData" / "Local"
        paths = GamePaths(base / "game", local)
        db = paths.game_root / "storage" / "mssdk.db"
        db.parent.mkdir(parents=True)
        # The fake executable is intentionally unlaunchable. This check only
        # exercises startup, resources, file comparison, dialogs and shutdown.
        paths.launcher_exe.write_bytes(b"not-a-game-executable")
        store = ProfileStore(local / "CalabiYauSwitcher")
        write_game_root(store.vault, paths.game_root)
        service = SnapshotService(paths, store)
        with store.operation_lock():
            for index, name in enumerate(("打包验证 A", "打包验证 B")):
                db.write_bytes(f"fake-credential-{index}".encode())
                meta = service.save_profile(name)
            store.write_last_profile_id(meta.id)
        before = {p.relative_to(base).as_posix(): p.read_bytes() for p in base.rglob("*") if p.is_file()}
        temporary = base / "temp"
        temporary.mkdir()
        env = dict(os.environ, USERPROFILE=str(test_home), LOCALAPPDATA=str(local),
                   APPDATA=str(test_home / "AppData" / "Roaming"), TEMP=str(temporary), TMP=str(temporary),
                   __COMPAT_LAYER="RunAsInvoker")
        # RunAsInvoker limits this child to existing user rights; it grants no
        # privileges and changes no Windows setting or the delivered manifest.
        process = subprocess.Popen([str(executable)], env=env, cwd=base,
                                   creationflags=subprocess.CREATE_NO_WINDOW)
        print(json.dumps({"pid": process.pid, "mode": "ordinary-user-startup-only"}), flush=True)
        try:
            code = process.wait(timeout=300)
        except subprocess.TimeoutExpired:
            process.kill()
            raise SystemExit("Timed out: close the smoke-test window")
        after = {p.relative_to(base).as_posix(): p.read_bytes() for p in base.rglob("*")
                 if p.is_file() and not p.is_relative_to(temporary)}
        result = {"exit_code": code, "fixture_unchanged": before == after,
                  "onefile_temp_cleaned": not any(temporary.iterdir())}
        print(json.dumps(result), flush=True)
        return 0 if code == 0 and result["fixture_unchanged"] and result["onefile_temp_cleaned"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
