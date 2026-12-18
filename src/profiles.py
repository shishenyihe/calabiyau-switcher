from __future__ import annotations

import errno
import json
import os
import re
import shutil
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

from paths import checked_path, check_tree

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
        self.skipped_count = 0
        self.profiles_root = self.vault / "profiles"
        self.rollback_dir = self.vault / "rollback"

    @contextmanager
    def operation_lock(self) -> Iterator[None]:
        """Keep cooperating processes out of the vault until this operation ends."""
        checked_path(self.vault).mkdir(parents=True, exist_ok=True)
        # Keep the empty file so every process locks the same file on disk.
        with checked_path(self.vault / "vault.lock").open("a+b", buffering=0) as handle:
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
        if not re.fullmatch(r"[0-9a-f]{12}", profile_id):
            raise ValueError("档案 ID 无效")
        return checked_path(self.profiles_root / profile_id)

    def files_dir(self, profile_id: str) -> Path:
        return checked_path(self.profile_dir(profile_id) / "files")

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
        checked_path(directory / "meta.json").write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return meta

    def get(self, profile_id: str) -> ProfileMeta:
        path = checked_path(self.profile_dir(profile_id) / "meta.json")
        if not path.is_file():
            raise FileNotFoundError(f"profile not found: {profile_id}")
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            if (not isinstance(raw, dict) or raw.get("id") != profile_id
                    or not isinstance(raw.get("name"), str) or not raw["name"].strip()
                    or not isinstance(raw.get("saved_at"), str)):
                raise ValueError
        except (ValueError, RecursionError) as exc:
            raise OSError("档案元数据损坏或 ID 不匹配") from exc
        return ProfileMeta(profile_id, raw["name"], raw["saved_at"])

    def find_by_name(self, name: str) -> ProfileMeta | None:
        for meta in self.list_profiles():
            if meta.name == name:
                return meta
        return None

    def list_profiles(self) -> list[ProfileMeta]:
        self.skipped_count = 0
        if not checked_path(self.profiles_root).is_dir():
            return []
        result: list[ProfileMeta] = []
        for child in sorted(self.profiles_root.iterdir(), key=lambda p: p.name):
            try:
                result.append(self.get(child.name))
            except (OSError, ValueError):
                self.skipped_count += 1
        result.sort(key=lambda m: m.saved_at, reverse=True)
        return result

    def state_path(self) -> Path:
        return checked_path(self.vault / "state.json")

    def read_last_profile_id(self) -> str | None:
        path = self.state_path()
        if not path.is_file():
            return None
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (ValueError, RecursionError):
            return None
        value = raw.get("last_profile_id") if isinstance(raw, dict) else None
        return str(value) if value else None

    def write_last_profile_id(self, profile_id: str) -> None:
        checked_path(self.vault).mkdir(parents=True, exist_ok=True)
        payload = {"last_profile_id": profile_id}
        self.state_path().write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def clear_rollback(self) -> None:
        check_tree(self.rollback_dir)
        if self.rollback_dir.exists():
            shutil.rmtree(self.rollback_dir)

    def delete(self, profile_id: str) -> None:
        directory = self.profile_dir(profile_id)
        if not directory.exists():
            raise FileNotFoundError(f"profile not found: {profile_id}")
        self.get(profile_id)
        check_tree(directory)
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
