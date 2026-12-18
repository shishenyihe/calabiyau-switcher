import sys
import unittest
from pathlib import Path
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from processes import BlockingProcess, list_blocking_processes, request_stop


def _proc(name: str, pid: int, status: str = "running") -> Mock:
    proc = Mock()
    proc.info = {"name": name, "pid": pid}
    proc.pid = pid
    proc.status.return_value = status
    return proc


class ListBlockingProcessesTests(unittest.TestCase):
    def test_matches_launcher_and_game_names(self):
        found = list_blocking_processes(
            iter_processes=lambda: [
                _proc("CalabiYau.exe", 11),
                _proc("Calabiyau.exe", 22),
                _proc("notepad.exe", 33),
            ]
        )
        names = {item.name for item in found}
        self.assertEqual(names, {"CalabiYau.exe", "Calabiyau.exe"})
        pids = {item.pid for item in found}
        self.assertEqual(pids, {11, 22})

    def test_name_match_is_case_insensitive(self):
        found = list_blocking_processes(
            iter_processes=lambda: [_proc("calabiyau.EXE", 44)]
        )
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0].pid, 44)

    def test_matches_tqm_process(self):
        found = list_blocking_processes(
            iter_processes=lambda: [_proc("TQMCenter_64.exe", 55)]
        )
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0].pid, 55)

    def test_ignores_unrelated_processes(self):
        found = list_blocking_processes(
            iter_processes=lambda: [_proc("chrome.exe", 1), _proc("explorer.exe", 2)]
        )
        self.assertEqual(found, [])


class RequestStopTests(unittest.TestCase):
    def test_returns_empty_when_nothing_running(self):
        remaining = request_stop(
            list_fn=lambda: [],
            terminate_fn=lambda proc: None,
            wait_fn=lambda proc, timeout: None,
        )
        self.assertEqual(remaining, [])

    def test_terminates_and_waits(self):
        launcher = BlockingProcess(name="CalabiYau.exe", pid=11, handle=_proc("CalabiYau.exe", 11))
        calls: list[str] = []

        def terminate(proc: BlockingProcess) -> None:
            calls.append(f"term-{proc.pid}")

        def wait(proc: BlockingProcess, timeout: float) -> None:
            calls.append(f"wait-{proc.pid}-{timeout}")

        remaining = request_stop(
            list_fn=lambda: [launcher],
            terminate_fn=terminate,
            wait_fn=wait,
        )
        self.assertEqual(remaining, [])
        self.assertEqual(calls, ["term-11", "wait-11-8.0"])

    def test_reports_process_still_running_after_timeout(self):
        handle = _proc("Calabiyau.exe", 22)
        stuck = BlockingProcess(name="Calabiyau.exe", pid=22, handle=handle)

        def wait(proc: BlockingProcess, timeout: float) -> None:
            raise TimeoutError("still running")

        remaining = request_stop(
            list_fn=lambda: [stuck],
            terminate_fn=lambda proc: None,
            wait_fn=wait,
        )
        self.assertEqual(len(remaining), 1)
        self.assertEqual(remaining[0].pid, 22)

    def test_default_stop_requires_validated_directory(self):
        with self.assertRaises(OSError):
            request_stop(list_fn=lambda: [BlockingProcess("CalabiYau.exe", 11)])

    def test_image_must_match_name_and_game_root(self):
        from processes import belongs_to_game
        root = Path("C:/Games/CalabiYau")
        proc = BlockingProcess("CalabiYau.exe", 11)
        self.assertTrue(belongs_to_game(proc, root / "CalabiYau.exe", root))
        self.assertFalse(belongs_to_game(proc, root / "Other.exe", root))
        self.assertFalse(belongs_to_game(proc, root.parent / "CalabiYau.exe", root))

    def test_hidden_run_sets_no_window_flag(self):
        import subprocess

        from processes import hidden_run_kwargs

        kwargs = hidden_run_kwargs()
        self.assertTrue(kwargs.get("capture_output"))
        self.assertEqual(kwargs.get("creationflags"), subprocess.CREATE_NO_WINDOW)


if __name__ == "__main__":
    unittest.main()
