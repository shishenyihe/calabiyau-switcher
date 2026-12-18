from __future__ import annotations

import hashlib
import json
import shutil
import stat
import tempfile
from pathlib import Path
from typing import Callable

from paths import GamePaths, checked_path, check_tree
from profiles import ProfileMeta, ProfileStore

CopyFn = Callable[[Path, Path], object]
ROLLBACK_MANIFEST = "manifest.json"


class SnapshotError(Exception):
    pass


class RequiredFileMissing(SnapshotError):
    pass


class RestoreError(SnapshotError):
    pass


class SignatureUnavailable(SnapshotError):
    """A file set is missing, unreadable, or changed while being compared."""


def _copy2(src: Path, dst: Path) -> object:
    dst.parent.mkdir(parents=True, exist_ok=True)
    return shutil.copy2(src, dst)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


class SnapshotService:
    def __init__(
        self,
        paths: GamePaths,
        store: ProfileStore,
        copy_file: CopyFn | None = None,
    ) -> None:
        self.paths = paths
        self.store = store
        self.copy_file: CopyFn = copy_file or _copy2

    def content_signature(self, profile_id: str | None = None) -> str:
        """Compare saved bytes, never infer an account or a valid login session.

        SHM is an expendable SQLite index. WAL is saved credential data and must
        participate, including the distinction between absent and empty files.
        Stat the entire set before and after hashing to reject concurrent writes.
        """
        root = self.store.files_dir(profile_id) if profile_id is not None else None
        return self._signature_at(root)

    def _signature_at(self, root: Path | None) -> str:
        files = [item for item in self.paths.tracked_files() if not item.relative.name.endswith("-shm")]
        files.sort(key=lambda item: item.relative.as_posix())
        sources = [root / item.relative if root is not None else item.source for item in files]

        def file_state(path: Path):
            try:
                info = checked_path(path).stat()
            except FileNotFoundError:
                return None
            if not stat.S_ISREG(info.st_mode):
                raise SignatureUnavailable("登录文件不是普通文件")
            return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)

        try:
            before = [file_state(path) for path in sources]
            if any(item.required and state is None for item, state in zip(files, before)):
                raise SignatureUnavailable("缺少必需的登录文件")
            records = []
            for item, path, state in zip(files, sources, before):
                records.append((item.relative.as_posix(), _sha256(path) if state is not None else None))
            if before != [file_state(path) for path in sources]:
                raise SignatureUnavailable("登录文件正在变化，请稍后刷新")
        except OSError as exc:
            raise SignatureUnavailable("登录文件暂时无法读取，请稍后刷新") from exc
        encoded = json.dumps(records, ensure_ascii=True, separators=(",", ":")).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()

    def save_profile(self, name: str) -> ProfileMeta:
        name = name.strip()
        if not name:
            raise SnapshotError("档案名不能为空")
        required = next(item for item in self.paths.base_files() if item.required)
        self._check_live_paths()
        if not required.source.is_file():
            raise RequiredFileMissing(f"缺少必需文件: {required.source}")

        existing = self.store.find_by_name(name)
        profile_id = existing.id if existing else self.store.new_id()
        before = self.content_signature()
        checked_path(self.store.vault).mkdir(parents=True, exist_ok=True)
        # Keep staging and backup outside profiles so neither appears in the UI.
        transaction = Path(tempfile.mkdtemp(prefix=".save-", dir=self.store.vault))
        keep_backup = False
        try:
            staged = ProfileStore(transaction / "staged")
            files_dir = staged.files_dir(profile_id)
            files_dir.mkdir(parents=True)
            manifest = []
            for item in self.paths.live_files():
                self.copy_file(item.source, files_dir / item.relative)
                manifest.append({
                    "relative": item.relative.as_posix(),
                    "required": item.required,
                    "sha256": _sha256(files_dir / item.relative),
                })
            (staged.profile_dir(profile_id) / "manifest.json").write_text(
                json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8",
            )
            meta = staged.write_meta(profile_id, name)
            copied = self._signature_at(files_dir)
            if before != copied or before != self.content_signature():
                raise SignatureUnavailable("登录文件正在变化或快照校验失败，请稍后重试")

            target = self.store.profile_dir(profile_id)
            target.parent.mkdir(parents=True, exist_ok=True)
            backup = transaction / "previous"
            if target.exists():
                check_tree(target)
                target.rename(backup)
            try:
                staged.profile_dir(profile_id).rename(target)
            except OSError as exc:
                if backup.exists():
                    try:
                        backup.rename(target)
                    except OSError as rollback_exc:
                        keep_backup = True
                        raise SnapshotError(
                            f"保存失败，旧档案恢复失败；完整备份保留在 {backup}: {rollback_exc}"
                        ) from exc
                raise SnapshotError(f"保存失败，旧档案未更改: {exc}") from exc
            return meta
        finally:
            # A failed rollback must never delete the remaining good snapshot.
            if not keep_backup:
                shutil.rmtree(transaction, ignore_errors=True)

    def destination_for(self, relative: Path) -> Path:
        rel = Path(relative)
        for item in self.paths.tracked_files():
            if item.relative == rel:
                return item.source
        raise RestoreError(f"未知文件: {relative}")

    def restore_profile(self, profile_id: str) -> ProfileMeta:
        meta = self.store.get(profile_id)
        files_dir = self.store.files_dir(profile_id)
        self._check_live_paths()
        self._validate_profile(profile_id, files_dir)
        self._write_rollback()
        try:
            self._mirror_to_live(files_dir)
            self._verify_mirror(files_dir)
        except Exception as exc:
            try:
                self._restore_rollback()
            except Exception as rollback_exc:
                raise RestoreError(
                    f"切换失败: {exc}。回滚失败: {rollback_exc}。备份目录: {self.store.rollback_dir}"
                ) from rollback_exc
            raise RestoreError(f"切换失败，已恢复切换前的文件: {exc}") from exc
        return meta

    def _check_live_paths(self) -> None:
        for item in self.paths.tracked_files():
            path = checked_path(item.source)
            if path.exists() and not path.is_file():
                raise OSError("登录文件路径异常")

    def _validate_profile(self, profile_id: str, files_dir: Path) -> None:
        if not files_dir.is_dir():
            raise RestoreError(f"档案文件缺失: {profile_id}")
        for item in self.paths.tracked_files():
            if item.required and not (files_dir / item.relative).is_file():
                raise RestoreError(f"档案缺少必需文件: {item.relative.as_posix()}")
        check_tree(files_dir)
        files = self._profile_relatives(files_dir)
        for relative in sorted(files):
            self.destination_for(relative)
        manifest = checked_path(files_dir.parent / "manifest.json")
        try:
            entries = json.loads(manifest.read_text(encoding="utf-8"))
            if not isinstance(entries, list) or len(entries) != len(files):
                raise ValueError
            records = {entry["relative"]: entry for entry in entries}
            if set(records) != {path.as_posix() for path in files}:
                raise ValueError
            # Older versions recorded the complete list without hashes.
            if any("sha256" in entry for entry in entries):
                for path in files:
                    if records[path.as_posix()]["sha256"] != _sha256(files_dir / path):
                        raise ValueError
        except (OSError, KeyError, TypeError, ValueError, RecursionError) as exc:
            raise RestoreError("档案清单缺失、文件不完整或校验失败，请重新登录后保存。") from exc

    def _profile_relatives(self, files_dir: Path) -> set[Path]:
        return {path.relative_to(files_dir) for path in files_dir.rglob("*") if path.is_file()}

    def _mirror_to_live(self, files_dir: Path) -> None:
        keep = self._profile_relatives(files_dir)
        for item in self.paths.tracked_files():
            if item.relative in keep:
                continue
            if item.source.is_file():
                item.source.unlink()
        self._copy_tree(files_dir)

    def _verify_mirror(self, files_dir: Path) -> None:
        for path in sorted(files_dir.rglob("*")):
            if not path.is_file():
                continue
            relative = path.relative_to(files_dir)
            dest = self.destination_for(relative)
            if not dest.is_file() or _sha256(dest) != _sha256(path):
                raise RestoreError(f"校验失败: {relative.as_posix()}")
        keep = self._profile_relatives(files_dir)
        for item in self.paths.tracked_files():
            if item.relative not in keep and item.source.is_file():
                raise RestoreError(f"残留文件未清理: {item.relative.as_posix()}")

    def _write_rollback(self) -> None:
        rollback = self.store.rollback_dir
        self.store.clear_rollback()
        rollback.mkdir(parents=True, exist_ok=True)
        present: list[str] = []
        for item in self.paths.tracked_files():
            if not item.source.is_file():
                continue
            dest = rollback / item.relative
            self.copy_file(item.source, dest)
            present.append(item.relative.as_posix())
        (rollback / ROLLBACK_MANIFEST).write_text(
            json.dumps({"present": present}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def _read_rollback_present(self) -> set[Path] | None:
        path = self.store.rollback_dir / ROLLBACK_MANIFEST
        if not path.is_file():
            return None
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        entries = raw.get("present")
        if not isinstance(entries, list):
            return None
        return {Path(str(entry)) for entry in entries}

    def _restore_rollback(self) -> None:
        rollback = self.store.rollback_dir
        check_tree(rollback)
        if not rollback.is_dir():
            raise RestoreError("回滚备份不存在")
        present = self._read_rollback_present()
        if present is not None:
            for item in self.paths.tracked_files():
                if item.relative in present:
                    continue
                if item.source.is_file():
                    item.source.unlink()
        self._copy_tree(rollback, skip={Path(ROLLBACK_MANIFEST)})

    def _copy_tree(self, source_root: Path, skip: set[Path] | None = None) -> None:
        skipped = skip or set()
        for path in sorted(source_root.rglob("*")):
            if not path.is_file():
                continue
            relative = path.relative_to(source_root)
            if relative in skipped:
                continue
            self.copy_file(path, self.destination_for(relative))
