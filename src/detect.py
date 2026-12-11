from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import Iterable

LAUNCHER_NAME = "CalabiYau.exe"
NAME_MARKERS = ("卡拉比丘", "calabiyau")


def is_valid_game_root(root: Path) -> bool:
    try:
        return (Path(root) / LAUNCHER_NAME).is_file()
    except OSError:
        return False


def _name_matches(name: str) -> bool:
    lowered = name.lower()
    return any(marker in name or marker in lowered for marker in NAME_MARKERS)


def _normalize_root(path: Path) -> Path:
    path = Path(path)
    if path.suffix.lower() == ".exe":
        path = path.parent
    try:
        return path.resolve()
    except OSError:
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


def _resolve_lnk(lnk: Path) -> Path | None:
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    script = (
        "$s = (New-Object -ComObject WScript.Shell).CreateShortcut($args[0]); "
        "$s.TargetPath"
    )
    try:
        completed = subprocess.run(
            ["powershell", "-NoProfile", "-Command", script, str(lnk)],
            capture_output=True,
            text=True,
            check=False,
            creationflags=creationflags,
        )
    except OSError:
        return None
    target = (completed.stdout or "").strip()
    return Path(target) if target else None


def list_shortcut_targets() -> list[Path]:
    folders = [
        Path.home() / "Desktop",
        Path.home() / "AppData" / "Roaming" / "Microsoft" / "Windows" / "Start Menu",
        Path(os.environ.get("PUBLIC", r"C:\Users\Public")) / "Desktop",
        Path(r"C:\ProgramData\Microsoft\Windows\Start Menu"),
    ]
    results: list[Path] = []
    for folder in folders:
        if not folder.is_dir():
            continue
        try:
            links = folder.rglob("*.lnk")
        except OSError:
            continue
        for lnk in links:
            if not _name_matches(lnk.stem):
                continue
            target = _resolve_lnk(lnk)
            if target:
                results.append(target)
    return results


def find_candidates(
    drive_roots: Iterable[Path] | None = None,
    shortcut_targets: Iterable[Path] | None = None,
    uninstall_locations: Iterable[tuple[str, str]] | None = None,
) -> list[Path]:
    paths: list[Path] = []
    if drive_roots is None:
        drive_roots = [Path(f"{letter}:/CalabiYau") for letter in "EDC"]
    paths.extend(Path(item) for item in drive_roots)
    if shortcut_targets is None:
        shortcut_targets = list_shortcut_targets()
    paths.extend(Path(item) for item in shortcut_targets)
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
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    stored = data.get("game_root")
    if not stored:
        return None
    root = Path(stored)
    return root if is_valid_game_root(root) else None


def write_game_root(vault: Path, root: Path) -> None:
    vault_dir = Path(vault)
    vault_dir.mkdir(parents=True, exist_ok=True)
    root = Path(root)
    payload = {
        "game_root": str(root),
        "launcher_exe": str(root / LAUNCHER_NAME),
    }
    config_path(vault_dir).write_text(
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
