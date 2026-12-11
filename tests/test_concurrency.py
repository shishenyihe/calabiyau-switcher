import multiprocessing
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from controller import SwitcherController
from paths import GamePaths
from profiles import ProfileStore, VaultBusyError
from snapshot import SnapshotService


def make_controller(base, *, copy_file=None, list_blocking=None):
    paths = GamePaths(base / "game", base / "appdata")
    store = ProfileStore(base / "vault")
    return SwitcherController(
        paths, store, SnapshotService(paths, store, copy_file=copy_file),
        list_blocking=list_blocking or (lambda: []),
        stop_blocking=lambda: [],
        launch_fn=lambda exe: None,
    )


def run_paused_operation(base, operation, profile_id, ready, proceed):
    def pause_copy(source, destination):
        ready.set()
        if not proceed.wait(15):
            raise TimeoutError("Test did not release the paused operation")
        destination.parent.mkdir(parents=True, exist_ok=True)
        return shutil.copy2(source, destination)

    if operation == "lock":
        store = ProfileStore(base / "vault")
        with store.operation_lock():
            ready.set()
            if not proceed.wait(15):
                raise TimeoutError("Test did not release the lock")
        return

    controller = make_controller(base, copy_file=pause_copy)
    if operation == "save":
        controller.save_current("B")
    else:
        controller.switch_to(profile_id)


class ConcurrencyTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name)
        self.list_blocking = Mock(return_value=[])
        self.controller = make_controller(self.base, list_blocking=self.list_blocking)
        self.db = self.base / "game" / "storage" / "mssdk.db"
        self.db.parent.mkdir(parents=True)
        self.db.write_bytes(b"saved")
        self.original = self.controller.save_current("A")
        self.db.write_bytes(b"current")
        self.context = multiprocessing.get_context("spawn")

    def start_paused(self, operation):
        ready = self.context.Event()
        proceed = self.context.Event()
        worker = self.context.Process(
            target=run_paused_operation,
            args=(self.base, operation, self.original.id, ready, proceed),
        )
        worker.start()

        def stop_worker():
            if worker.is_alive():
                worker.kill()
            worker.join(5)
            worker.close()

        self.addCleanup(stop_worker)
        self.assertTrue(ready.wait(8), "Child did not enter the operation")
        return worker, proceed

    def test_save_in_another_process_blocks_overlapping_mutations(self):
        worker, proceed = self.start_paused("save")
        operations = (
            lambda: self.controller.switch_to(self.original.id, stop_if_running=True),
            lambda: self.controller.save_current("A"),
            lambda: self.controller.rename_profile(self.original.id, "renamed"),
            lambda: self.controller.delete_profile(self.original.id),
        )
        for operation in operations:
            with self.subTest(operation=operation), self.assertRaises(VaultBusyError):
                operation()

        self.list_blocking.assert_not_called()
        self.assertEqual(self.db.read_bytes(), b"current")
        self.assertFalse(self.controller.store.rollback_dir.exists())
        proceed.set()
        worker.join(8)
        self.assertEqual(worker.exitcode, 0)
        self.assertEqual({p.name for p in self.controller.list_profiles()}, {"A", "B"})
        self.controller.switch_to(self.original.id)
        self.assertEqual(self.db.read_bytes(), b"saved")

    def test_switch_in_another_process_blocks_save(self):
        worker, proceed = self.start_paused("switch")
        with self.assertRaises(VaultBusyError):
            self.controller.save_current("B")
        self.assertEqual(self.controller.list_profiles(), [self.original])
        proceed.set()
        worker.join(8)
        self.assertEqual(worker.exitcode, 0)
        self.assertEqual(self.db.read_bytes(), b"saved")
        self.assertEqual(self.controller.save_current("B").name, "B")

    def test_lock_is_released_when_its_process_exits_unexpectedly(self):
        worker, _ = self.start_paused("lock")
        worker.kill()
        worker.join(8)
        self.assertIsNotNone(worker.exitcode)
        self.assertEqual(self.controller.save_current("B").name, "B")
