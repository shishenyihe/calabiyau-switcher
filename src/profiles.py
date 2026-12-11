from __future__ import annotations

import errno
import json
import os
import shutil
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

if os.name == "nt":
    import msvcrt
else:
    import fcntl


class VaultBusyError(RuntimeError):
    """Another process is accessing the same profile directory."""


@dataclass(frozen=True)
class ProfileMeta:
    id: str
    name: str
    saved_at: str


class ProfileStore:
    def __init__(self, vault: Path) -> None:
        self.vault = Path(vault)
        self.profiles_root = self.vault / "profiles"
        self.rollback_dir = self.vault / "rollback"

    @contextmanager
    def operation_lock(self) -> Iterator[None]:
        """Keep cooperating processes out of the vault until this operation ends."""
        self.vault.mkdir(parents=True, exist_ok=True)
        # Keep the empty file so every process locks the same file on disk.
        with (self.vault / "vault.lock").open("a+b", buffering=0) as handle:
            handle.seek(0)
            try:
                if os.name == "nt":
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as exc:
                if exc.errno not in (errno.EACCES, errno.EAGAIN):
                    raise
                raise VaultBusyError("另一个窗口正在处理档案，请稍后重试。") from exc
            try:
                yield
            finally:
                if os.name == "nt":
                    msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)

    def profile_dir(self, profile_id: str) -> Path:
        return self.profiles_root / profile_id

    def files_dir(self, profile_id: str) -> Path:
        return self.profile_dir(profile_id) / "files"

    def new_id(self) -> str:
        return uuid.uuid4().hex[:12]

    def write_meta(
        self,
        profile_id: str,
        name: str,
        *,
        saved_at: str | None = None,
    ) -> ProfileMeta:
        if saved_at is None:
            saved_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        meta = ProfileMeta(
            id=profile_id,
            name=name,
            saved_at=saved_at,
        )
        directory = self.profile_dir(profile_id)
        directory.mkdir(parents=True, exist_ok=True)
        payload = {
            "id": meta.id,
            "name": meta.name,
            "saved_at": meta.saved_at,
        }
        (directory / "meta.json").write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return meta

    def get(self, profile_id: str) -> ProfileMeta:
        path = self.profile_dir(profile_id) / "meta.json"
        if not path.is_file():
            raise FileNotFoundError(f"profile not found: {profile_id}")
        raw = json.loads(path.read_text(encoding="utf-8"))
        return ProfileMeta(
            id=str(raw["id"]),
            name=str(raw["name"]),
            saved_at=str(raw["saved_at"]),
        )

    def find_by_name(self, name: str) -> ProfileMeta | None:
        for meta in self.list_profiles():
            if meta.name == name:
                return meta
        return None

    def list_profiles(self) -> list[ProfileMeta]:
        if not self.profiles_root.is_dir():
            return []
        result: list[ProfileMeta] = []
        for child in sorted(self.profiles_root.iterdir(), key=lambda p: p.name):
            meta_path = child / "meta.json"
            if not meta_path.is_file():
                continue
            result.append(self.get(child.name))
        result.sort(key=lambda m: m.saved_at, reverse=True)
        return result

    def state_path(self) -> Path:
        return self.vault / "state.json"

    def read_last_profile_id(self) -> str | None:
        path = self.state_path()
        if not path.is_file():
            return None
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return None
        value = raw.get("last_profile_id")
        return str(value) if value else None

    def write_last_profile_id(self, profile_id: str) -> None:
        self.vault.mkdir(parents=True, exist_ok=True)
        payload = {"last_profile_id": profile_id}
        self.state_path().write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def delete(self, profile_id: str) -> None:
        directory = self.profile_dir(profile_id)
        if not directory.exists():
            raise FileNotFoundError(f"profile not found: {profile_id}")
        shutil.rmtree(directory)
        if self.read_last_profile_id() == profile_id:
            self.write_last_profile_id("")

    def rename(self, profile_id: str, name: str) -> ProfileMeta:
        name = name.strip()
        if not name:
            raise ValueError("档案名不能为空")
        meta = self.get(profile_id)
        existing = self.find_by_name(name)
        if existing is not None and existing.id != profile_id:
            raise ValueError(f"档案名已存在: {name}")
        return self.write_meta(
            profile_id=profile_id,
            name=name,
            saved_at=meta.saved_at,
        )
