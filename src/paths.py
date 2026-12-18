from __future__ import annotations

import os
import stat
from dataclasses import dataclass
from pathlib import Path


def local_appdata_dir() -> Path:
    configured = os.environ.get("LOCALAPPDATA")
    return Path(configured) if configured else Path.home() / "AppData" / "Local"


@dataclass(frozen=True)
class TrackedFile:
    source: Path
    relative: Path
    required: bool = False


class GamePaths:
    def __init__(self, game_root: Path, local_appdata: Path | None = None) -> None:
        self.game_root = Path(game_root)
        if local_appdata is None:
            local_appdata = local_appdata_dir()
        self.local_appdata = Path(local_appdata)

    @property
    def launcher_exe(self) -> Path:
        return self.game_root / "CalabiYau.exe"

    @property
    def game_exe(self) -> Path:
        return self.game_root / "Calabiyau" / "CalabiyauGame" / "Calabiyau.exe"

    @property
    def game_ini(self) -> Path:
        return (
            self.local_appdata
            / "Calabiyau"
            / "Saved"
            / "Config"
            / "WindowsNoEditor"
            / "Game.ini"
        )

    def base_files(self) -> list[TrackedFile]:
        saved = self.local_appdata / "Calabiyau" / "Saved"
        return [
            TrackedFile(
                source=self.game_root / "storage" / "mssdk.db",
                relative=Path("storage") / "mssdk.db",
                required=True,
            ),
            TrackedFile(
                source=self.game_root / "userconfig.ini",
                relative=Path("userconfig.ini"),
            ),
            TrackedFile(
                source=self.game_root / "ADS.dat",
                relative=Path("ADS.dat"),
            ),
            TrackedFile(
                source=self.game_ini,
                relative=Path("appdata") / "Game.ini",
            ),
            TrackedFile(
                source=saved / "SdkCache" / "mssdk.db",
                relative=Path("appdata") / "SdkCache" / "mssdk.db",
            ),
        ]

    def live_files(self) -> list[TrackedFile]:
        return [item for item in self.tracked_files() if item.source.is_file()]

    def tracked_files(self) -> list[TrackedFile]:
        result: list[TrackedFile] = []
        seen: set[Path] = set()
        for item in self.base_files():
            if item.source not in seen:
                result.append(item)
                seen.add(item.source)
            for sidecar in _sqlite_sidecars(item.source):
                if sidecar not in seen:
                    result.append(
                        TrackedFile(
                            source=sidecar,
                            relative=item.relative.parent / sidecar.name,
                            required=False,
                        )
                    )
                    seen.add(sidecar)
        return result


def _sqlite_sidecars(db_path: Path) -> list[Path]:
    if db_path.suffix.lower() != ".db":
        return []
    return [Path(str(db_path) + "-wal"), Path(str(db_path) + "-shm")]


def checked_path(path: Path) -> Path:
    """Reject redirected components before reading, overwriting or removing files."""
    if not path.is_absolute() or ".." in path.parts or path.drive.startswith("\\\\"):
        raise OSError("请使用本机绝对路径")
    if os.name == "nt":
        import ctypes
        if ctypes.windll.kernel32.GetDriveTypeW(path.anchor) == 4:  # DRIVE_REMOTE
            raise OSError("不支持网络驱动器")
    for part in (*reversed(path.parents), path):
        try:
            info = part.lstat()
        except FileNotFoundError:
            continue
        if (stat.S_ISLNK(info.st_mode)
                or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
                or (stat.S_ISREG(info.st_mode) and info.st_nlink > 1)):
            raise OSError("为保护登录文件，不支持链接或重解析点")
    return path


def check_tree(root: Path) -> None:
    checked_path(root)
    if not root.exists():
        return
    for child in root.iterdir():
        checked_path(child)
        if child.is_dir():
            check_tree(child)
