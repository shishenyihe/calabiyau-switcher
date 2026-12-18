from __future__ import annotations

import json
from pathlib import Path
from typing import Iterable

from paths import GamePaths, checked_path

LAUNCHER_NAME = "CalabiYau.exe"
NAME_MARKERS = ("卡拉比丘", "calabiyau")


def is_valid_game_root(root: Path) -> bool:
    try:
        paths = GamePaths(root)
        return (checked_path(paths.launcher_exe).is_file()
                and (checked_path(paths.game_root / "storage").is_dir()
                     or checked_path(paths.game_exe).is_file()))
    except (OSError, ValueError):
        return False


def _name_matches(name: str) -> bool:
    lowered = name.lower()
    return any(marker in name or marker in lowered for marker in NAME_MARKERS)


def _normalize_root(path: Path) -> Path:
    path = Path(path)
    if path.suffix.lower() == ".exe":
        path = path.parent
    return path


def _unique_valid(paths: Iterable[Path]) -> list[Path]:
    seen: set[str] = set()
    result: list[Path] = []
    for raw in paths:
        root = _normalize_root(Path(raw))
        key = str(root).casefold()
        if key in seen:
            continue
        if is_valid_game_root(root):
            seen.add(key)
            result.append(root)
    return result


def list_uninstall_entries() -> list[tuple[str, str]]:
    try:
        import winreg
    except ImportError:
        return []
    hives = (
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
    )
    found: list[tuple[str, str]] = []
    access = winreg.KEY_READ
    if hasattr(winreg, "KEY_WOW64_64KEY"):
        access |= winreg.KEY_WOW64_64KEY
    for hive, subkey in hives:
        try:
            with winreg.OpenKey(hive, subkey, 0, access) as key:
                count = winreg.QueryInfoKey(key)[0]
                for index in range(count):
                    try:
                        name = winreg.EnumKey(key, index)
                        with winreg.OpenKey(key, name, 0, access) as item:
                            display = str(winreg.QueryValueEx(item, "DisplayName")[0])
                            location = str(winreg.QueryValueEx(item, "InstallLocation")[0])
                    except OSError:
                        continue
                    if display and location:
                        found.append((display, location))
        except OSError:
            continue
    return found


def find_candidates(
    drive_roots: Iterable[Path] | None = None,
    uninstall_locations: Iterable[tuple[str, str]] | None = None,
) -> list[Path]:
    paths: list[Path] = []
    if drive_roots is None:
        drive_roots = [Path(f"{letter}:/CalabiYau") for letter in "EDC"]
    paths.extend(Path(item) for item in drive_roots)
    if uninstall_locations is None:
        uninstall_locations = list_uninstall_entries()
    for name, location in uninstall_locations:
        if location and _name_matches(str(name)):
            paths.append(Path(location))
    return _unique_valid(paths)


def config_path(vault: Path) -> Path:
    return Path(vault) / "config.json"


def read_configured_game_root(vault: Path) -> Path | None:
    path = config_path(vault)
    try:
        if not checked_path(path).is_file():
            return None
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return None
    stored = data.get("game_root") if isinstance(data, dict) else None
    if not isinstance(stored, str) or not stored:
        return None
    root = Path(stored)
    return root if is_valid_game_root(root) else None


def write_game_root(vault: Path, root: Path) -> None:
    vault_dir = checked_path(Path(vault))
    vault_dir.mkdir(parents=True, exist_ok=True)
    root = Path(root)
    payload = {
        "game_root": str(root),
        "launcher_exe": str(root / LAUNCHER_NAME),
    }
    checked_path(config_path(vault_dir)).write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


UNCONFIGURED_ROOT = Path("__unconfigured__")


def resolve_startup_game_root(
    vault: Path,
    explicit: Path | None = None,
) -> Path:
    if explicit is not None:
        return Path(explicit)
    return read_configured_game_root(vault) or UNCONFIGURED_ROOT
