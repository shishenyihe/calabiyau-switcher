from __future__ import annotations

import os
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
