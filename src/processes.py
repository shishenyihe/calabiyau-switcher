from __future__ import annotations

import csv
import ctypes
import io
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable

BLOCKING_NAMES = frozenset({"calabiyau.exe", "tqmcenter_64.exe"})
DEFAULT_STOP_TIMEOUT = 8.0


@dataclass(frozen=True)
class BlockingProcess:
    name: str
    pid: int
    handle: object | None = None


def hidden_run_kwargs() -> dict:
    kwargs: dict = {"capture_output": True, "text": True, "check": False}
    if hasattr(subprocess, "CREATE_NO_WINDOW"):
        kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
    return kwargs


def _run_hidden(args: list[str]) -> subprocess.CompletedProcess[str]:
    system = ctypes.create_unicode_buffer(32768)
    size = ctypes.windll.kernel32.GetSystemDirectoryW(system, len(system))
    if not 0 < size < len(system):
        raise OSError("无法定位系统工具")
    return subprocess.run([str(Path(system.value) / (args[0] + ".exe")), *args[1:]],
                          **hidden_run_kwargs())


def _is_blocking_name(name: str) -> bool:
    return name.lower() in BLOCKING_NAMES


def _default_iter_processes() -> Iterable[object]:
    completed = _run_hidden(["tasklist", "/FO", "CSV", "/NH"])
    error = "无法确认游戏进程状态，已停止操作。请关闭游戏后重试。"
    if completed.returncode != 0 or not completed.stdout.strip():
        raise OSError(error)
    rows = csv.reader(io.StringIO(completed.stdout))
    result = []
    for row in rows:
        if len(row) != 5 or not row[0]:
            raise OSError(error)
        name, pid_text = row[0], row[1]
        try:
            pid = int(pid_text.replace(",", "").strip())
        except ValueError as exc:
            raise OSError(error) from exc
        handle = type("TasklistProc", (), {"info": {"name": name, "pid": pid}, "pid": pid})()
        result.append(handle)
    return result


def list_blocking_processes(
    iter_processes: Callable[[], Iterable[object]] | None = None,
) -> list[BlockingProcess]:
    iterator = iter_processes or _default_iter_processes
    found: list[BlockingProcess] = []
    for proc in iterator():
        info = getattr(proc, "info", None)
        if isinstance(info, dict):
            name = str(info.get("name") or "")
            pid = int(info.get("pid") or getattr(proc, "pid", 0))
        else:
            name = str(getattr(proc, "name", "") or "")
            pid = int(getattr(proc, "pid", 0))
        if not name or not _is_blocking_name(name):
            continue
        found.append(BlockingProcess(name=name, pid=pid, handle=proc))
    return found


def belongs_to_game(proc: BlockingProcess, image: Path, game_root: Path) -> bool:
    return (image.name.casefold() == proc.name.casefold()
            and _is_blocking_name(image.name)
            and image.is_relative_to(game_root))


def _stop_verified(proc: BlockingProcess, game_root: Path, timeout: float) -> None:
    # Verify and terminate through one handle so a reused PID cannot redirect the stop.
    from ctypes import wintypes as w
    from paths import checked_path

    api = ctypes.WinDLL("kernel32", use_last_error=True)
    api.OpenProcess.argtypes = (w.DWORD, w.BOOL, w.DWORD)
    api.OpenProcess.restype = w.HANDLE
    api.QueryFullProcessImageNameW.argtypes = (w.HANDLE, w.DWORD, w.LPWSTR, w.LPDWORD)
    api.TerminateProcess.argtypes = (w.HANDLE, w.UINT)
    api.WaitForSingleObject.argtypes = (w.HANDLE, w.DWORD)
    api.CloseHandle.argtypes = (w.HANDLE,)
    # SYNCHRONIZE | PROCESS_QUERY_LIMITED_INFORMATION | PROCESS_TERMINATE
    handle = api.OpenProcess(0x100000 | 0x1000 | 1, False, proc.pid)
    if not handle:
        if ctypes.get_last_error() == 87:  # Already exited. Recheck the process list below.
            return
        raise OSError("无法访问游戏进程，请手动关闭游戏和启动器后重试。")
    try:
        buf = ctypes.create_unicode_buffer(32768)
        size = w.DWORD(len(buf))
        if not api.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            raise OSError("无法核对游戏进程路径，请手动关闭后重试。")
        if not belongs_to_game(proc, checked_path(Path(buf.value)), game_root):
            raise OSError("发现安装目录外的同名进程，已停止操作，请手动检查。")
        if not api.TerminateProcess(handle, 1) or api.WaitForSingleObject(handle, int(timeout * 1000)):
            raise OSError("未能确认游戏进程已退出，请手动关闭后重试。")
    finally:
        api.CloseHandle(handle)


def request_stop(
    list_fn: Callable[[], list[BlockingProcess]] | None = None,
    terminate_fn: Callable[[BlockingProcess], None] | None = None,
    wait_fn: Callable[[BlockingProcess, float], None] | None = None,
    timeout: float = DEFAULT_STOP_TIMEOUT,
    *,
    game_root: Path | None = None,
) -> list[BlockingProcess]:
    lister = list_fn or list_blocking_processes
    remaining = []
    for proc in lister():
        if terminate_fn is not None:
            terminate_fn(proc)
        elif game_root is not None:
            _stop_verified(proc, game_root, timeout)
        else:
            raise OSError("请先确认游戏目录")
        if wait_fn is not None:
            try:
                wait_fn(proc, timeout)
            except TimeoutError:
                remaining.append(proc)
    return remaining if wait_fn is not None else lister()
