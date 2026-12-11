from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Literal

from detect import is_valid_game_root, resolve_startup_game_root, write_game_root
from paths import GamePaths, local_appdata_dir
from processes import BlockingProcess, list_blocking_processes, request_stop
from profiles import ProfileMeta, ProfileStore
from snapshot import SignatureUnavailable, SnapshotService


class ProcessesRunning(Exception):
    def __init__(self, processes: list[BlockingProcess]) -> None:
        self.processes = processes
        names = ", ".join(f"{p.name}({p.pid})" for p in processes)
        super().__init__(f"启动器或游戏仍在运行: {names}")


@dataclass
class CurrentStatus:
    matched_profiles: list[ProfileMeta]
    match_state: Literal["unique", "multiple", "unmatched", "unavailable"] = "unmatched"
    unavailable_profile_ids: tuple[str, ...] = ()

    @property
    def unique_profile(self) -> ProfileMeta | None:
        if len(self.matched_profiles) == 1:
            return self.matched_profiles[0]
        return None


class SwitcherController:
    def __init__(
        self,
        paths: GamePaths,
        store: ProfileStore,
        snapshot: SnapshotService,
        list_blocking: Callable[[], list[BlockingProcess]] | None = None,
        stop_blocking: Callable[[], list[BlockingProcess]] | None = None,
        launch_fn: Callable[[Path], None] | None = None,
    ) -> None:
        self.paths = paths
        self.store = store
        self.snapshot = snapshot
        self._list_blocking = list_blocking or list_blocking_processes
        self._stop_blocking = stop_blocking or request_stop
        self._launch_fn = launch_fn or _launch_exe

    def current_status(self) -> CurrentStatus:
        matched: list[ProfileMeta] = []
        unavailable: list[str] = []
        try:
            live = self.snapshot.content_signature()
            for meta in self.store.list_profiles():
                try:
                    if self.snapshot.content_signature(meta.id) == live:
                        matched.append(meta)
                except SignatureUnavailable:
                    unavailable.append(meta.id)
            # Do not report a match against a live set that changed during the scan.
            if live != self.snapshot.content_signature():
                raise SignatureUnavailable("登录文件正在变化")
        except SignatureUnavailable:
            return CurrentStatus([], "unavailable", tuple(unavailable))
        state = "unique" if len(matched) == 1 else "multiple" if matched else "unmatched"
        if not matched and unavailable:
            state = "unavailable"
        return CurrentStatus(matched, state, tuple(unavailable))

    def other_profile_with_same_content(self, new_name: str) -> ProfileMeta | None:
        wanted = new_name.strip()
        return next((meta for meta in self.current_status().matched_profiles if meta.name != wanted), None)

    def list_profiles(self) -> list[ProfileMeta]:
        return self.store.list_profiles()

    def save_current(self, name: str, *, expected_profile_id: str | None = None) -> ProfileMeta:
        """Save by name. An empty expected ID requires the name to still be unused."""
        with self.store.operation_lock():
            if expected_profile_id is not None:
                existing = self.store.find_by_name(name.strip())
                if (existing.id if existing else "") != expected_profile_id:
                    raise ValueError("档案已在其他窗口更改，请刷新后重试。")
            meta = self.snapshot.save_profile(name)
            self.store.write_last_profile_id(meta.id)
            return meta

    def stop_game(self) -> list[BlockingProcess]:
        with self.store.operation_lock():
            return self._stop_blocking()

    def switch_to(
        self,
        profile_id: str,
        stop_if_running: bool = False,
        launch: bool = False,
    ) -> ProfileMeta:
        with self.store.operation_lock():
            running = self._list_blocking()
            if running and not stop_if_running:
                raise ProcessesRunning(running)
            if running:
                remaining = self._stop_blocking()
                if remaining:
                    raise ProcessesRunning(remaining)
            meta = self.snapshot.restore_profile(profile_id)
            self.store.write_last_profile_id(meta.id)
            if launch:
                self._launch_fn(self.paths.launcher_exe)
            return meta

    def game_root_valid(self) -> bool:
        return is_valid_game_root(self.paths.game_root)

    def set_game_root(self, root: Path) -> None:
        root = Path(root)
        if not is_valid_game_root(root):
            raise ValueError(f"未找到启动器: {root / 'CalabiYau.exe'}")
        with self.store.operation_lock():
            write_game_root(self.store.vault, root)
            self.paths = GamePaths(root, local_appdata=self.paths.local_appdata)
            self.snapshot = SnapshotService(
                self.paths,
                self.store,
                copy_file=self.snapshot.copy_file,
            )

    def delete_profile(self, profile_id: str) -> None:
        with self.store.operation_lock():
            self.store.delete(profile_id)

    def rename_profile(self, profile_id: str, name: str) -> ProfileMeta:
        with self.store.operation_lock():
            return self.store.rename(profile_id, name)


def _launch_exe(exe: Path) -> None:
    if not exe.is_file():
        raise FileNotFoundError(f"找不到启动器: {exe}")
    subprocess.Popen(
        [str(exe)],
        cwd=str(exe.parent),
        close_fds=True,
    )


def default_vault() -> Path:
    return local_appdata_dir() / "CalabiYauSwitcher"


def build_controller(
    game_root: Path | None = None,
    vault: Path | None = None,
) -> SwitcherController:
    store = ProfileStore(Path(vault or default_vault()))
    explicit = Path(game_root) if game_root is not None else None
    root = resolve_startup_game_root(store.vault, explicit=explicit)
    paths = GamePaths(root)
    return SwitcherController(
        paths=paths,
        store=store,
        snapshot=SnapshotService(paths, store),
    )
