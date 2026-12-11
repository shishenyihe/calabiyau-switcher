from __future__ import annotations

import csv
import io
import subprocess
from dataclasses import dataclass
from typing import Callable, Iterable

BLOCKING_NAMES = frozenset({"calabiyau.exe", "tqmcenter_64.exe"})
KILL_IMAGE_NAMES = ("CalabiYau.exe", "TQMCenter_64.exe")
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
    return subprocess.run(args, **hidden_run_kwargs())


def _is_blocking_name(name: str) -> bool:
    return name.lower() in BLOCKING_NAMES


def _default_iter_processes() -> Iterable[object]:
    completed = _run_hidden(["tasklist", "/FO", "CSV", "/NH"])
    if completed.returncode != 0 or not completed.stdout.strip():
        return []
    rows = csv.reader(io.StringIO(completed.stdout))
    result = []
    for row in rows:
        if len(row) < 2:
            continue
        name, pid_text = row[0], row[1]
        try:
            pid = int(pid_text.replace(",", "").strip())
        except ValueError:
            continue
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


def _default_terminate(proc: BlockingProcess) -> None:
    _run_hidden(["taskkill", "/F", "/T", "/PID", str(proc.pid)])


def force_stop_images(run_fn: Callable[[list[str]], object] | None = None) -> None:
    runner = run_fn or _run_hidden
    for image_name in KILL_IMAGE_NAMES:
        runner(["taskkill", "/F", "/T", "/IM", image_name])


def request_stop(
    list_fn: Callable[[], list[BlockingProcess]] | None = None,
    terminate_fn: Callable[[BlockingProcess], None] | None = None,
    wait_fn: Callable[[BlockingProcess, float], None] | None = None,
    timeout: float = DEFAULT_STOP_TIMEOUT,
    run_fn: Callable[[list[str]], object] | None = None,
) -> list[BlockingProcess]:
    if terminate_fn is not None or wait_fn is not None:
        lister = list_fn or list_blocking_processes
        terminator = terminate_fn or _default_terminate
        remaining: list[BlockingProcess] = []
        for proc in lister():
            terminator(proc)
            if wait_fn is not None:
                try:
                    wait_fn(proc, timeout)
                except TimeoutError:
                    remaining.append(proc)
            else:
                leftover = [item for item in lister() if item.pid == proc.pid]
                remaining.extend(leftover)
        return remaining

    force_stop_images(run_fn)
    return (list_fn or list_blocking_processes)()
