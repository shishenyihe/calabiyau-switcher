import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from app import SwitcherApp, format_saved_at
from controller import SwitcherController
from detect import UNCONFIGURED_ROOT
from paths import GamePaths
from profiles import ProfileStore
from snapshot import SnapshotService


class AppSmokeTests(unittest.TestCase):
    def setUp(self):
        try:
            import tkinter as tk
        except Exception:
            self.skipTest("tkinter unavailable")
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest("no display")
        self.root.withdraw()
        self._ctx = tempfile.TemporaryDirectory()
        base = Path(self._ctx.name)
        self.game_root = base / "game"
        self.appdata = base / "appdata"
        (self.game_root / "storage").mkdir(parents=True)
        (self.game_root / "storage" / "mssdk.db").write_bytes(b"db")
        (self.game_root / "CalabiYau.exe").write_bytes(b"exe")
        self.paths = GamePaths(self.game_root, local_appdata=self.appdata)
        self.write_login("111", "openid-a")
        self.store = ProfileStore(base / "vault")
        self.ctrl = SwitcherController(
            paths=self.paths,
            store=self.store,
            snapshot=SnapshotService(self.paths, self.store),
            list_blocking=lambda: [],
            stop_blocking=lambda: [],
            launch_fn=lambda exe: None,
        )

    def tearDown(self):
        self.root.destroy()
        self._ctx.cleanup()

    def write_login(self, account, open_id=None):
        ini = self.paths.game_ini
        ini.parent.mkdir(parents=True, exist_ok=True)
        lines = ["[/Script/PMGame.PMLoginDataCenter]"]
        if account is not None:
            lines.append(f"LoginAccount={account}")
        if open_id is not None:
            lines.append(f"OpenId={open_id}")
        ini.write_text("\n".join(lines) + "\n", encoding="utf-8")

    def make_app(self) -> SwitcherApp:
        return SwitcherApp(self.root, self.ctrl)

    def test_table_shows_current_profile(self):
        self.ctrl.save_current("大号")
        app = self.make_app()
        self.assertEqual("当前登录态：大号", app.current_var.get())
        self.assertNotIn("playerId", app.current_var.get())
        rows = app.tree.get_children()
        self.assertEqual(len(rows), 1)
        values = app.tree.item(rows[0], "values")
        self.assertEqual(values[0], "大号")
        self.assertEqual(values[2], "文件一致")
        self.assertEqual(len(values), 3)
        self.assertIn("current", app.tree.item(rows[0], "tags"))
        self.assertEqual(app._selected_id(), rows[0])
        self.assertEqual(str(app.btn_save.cget("state")), "normal")
        self.assertEqual(str(app.btn_switch_launch.cget("state")), "normal")

    def test_file_content_distinguishes_same_identity_profiles(self):
        self.ctrl.save_current("大号")
        (self.game_root / "storage" / "mssdk.db").write_bytes(b"different-credential")
        self.ctrl.save_current("小号")
        app = self.make_app()
        self.assertEqual("当前登录态：小号", app.current_var.get())
        rows = app.tree.get_children()
        self.assertEqual(len(rows), 2)
        states = {
            app.tree.item(row, "values")[0]: app.tree.item(row, "values")[2] for row in rows
        }
        self.assertEqual(states["小号"], "文件一致")
        self.assertEqual(states["大号"], "")

    def test_legacy_profiles_report_ambiguity(self):
        self.write_login("111")
        self.ctrl.save_current("大号")
        self.ctrl.save_current("小号")
        app = self.make_app()
        text = app.current_var.get()
        self.assertEqual("当前登录态：多份档案匹配", text)
        for row in app.tree.get_children():
            values = app.tree.item(row, "values")
            self.assertEqual(values[2], "内容一致（多份）")

    def test_save_same_identity_different_content_has_no_duplicate_prompt(self):
        self.ctrl.save_current("A")
        (self.game_root / "storage" / "mssdk.db").write_bytes(b"new-credential")
        app = self.make_app()
        with patch.object(app.dialogs, "askstring", return_value="B"), \
                patch.object(app.dialogs, "askyesno") as confirm:
            app.on_save()
        confirm.assert_not_called()
        self.assertEqual(len(self.store.list_profiles()), 2)

    def test_identical_content_can_be_saved_separately(self):
        self.ctrl.save_current("A")
        app = self.make_app()
        with patch.object(app.dialogs, "askstring", return_value="B"), \
                patch.object(app.dialogs, "askyesno", return_value=True) as confirm:
            app.on_save()
        self.assertIn("登录文件内容一致", confirm.call_args.args[0])
        self.assertNotIn("playerId", str(confirm.call_args))
        self.assertEqual(len(self.store.list_profiles()), 2)
        self.assertEqual(app.current_var.get(), "当前登录态：多份档案匹配")

    def test_cancel_overwrite_keeps_saved_bytes(self):
        meta = self.ctrl.save_current("A")
        saved = self.store.files_dir(meta.id) / "storage" / "mssdk.db"
        before = saved.read_bytes()
        (self.game_root / "storage" / "mssdk.db").write_bytes(b"changed")
        app = self.make_app()
        with patch.object(app.dialogs, "askstring", return_value=" A "), \
                patch.object(app.dialogs, "askyesno", return_value=False) as confirm:
            app.on_save()
        self.assertEqual(confirm.call_args.args[0], "覆盖档案")
        self.assertEqual(saved.read_bytes(), before)

    def test_confirmed_overwrite_keeps_profile_id(self):
        meta = self.ctrl.save_current("A")
        (self.game_root / "storage" / "mssdk.db").write_bytes(b"updated")
        app = self.make_app()
        with patch.object(app.dialogs, "askstring", return_value="A"), \
                patch.object(app.dialogs, "askyesno", return_value=True):
            app.on_save()
        self.assertEqual(self.store.list_profiles()[0].id, meta.id)
        self.assertEqual((self.store.files_dir(meta.id) / "storage" / "mssdk.db").read_bytes(), b"updated")

    def test_remembered_selection_does_not_claim_current_identity(self):
        first = self.ctrl.save_current("A")
        self.ctrl.save_current("B")
        self.store.write_last_profile_id(first.id)
        (self.game_root / "storage" / "mssdk.db").write_bytes(b"official-update")
        app = self.make_app()
        self.assertEqual(app._selected_id(), first.id)
        self.assertEqual(app.current_var.get(), "当前登录态：未确认")

    def test_startup_auto_detects_and_selects_match_before_last_profile(self):
        first = self.ctrl.save_current("大号")
        db = self.game_root / "storage" / "mssdk.db"
        first_bytes = db.read_bytes()
        db.write_bytes(b"second-credential")
        last = self.ctrl.save_current("小号")
        db.write_bytes(first_bytes)
        before = self._vault_bytes()
        with patch.object(self.ctrl, "current_status", wraps=self.ctrl.current_status) as detect:
            app = self.make_app()
        detect.assert_called_once()
        self.assertEqual(app.current_var.get(), "当前登录态：大号")
        self.assertEqual(app._selected_id(), first.id)
        self.assertIn("current", app.tree.item(first.id, "tags"))
        self.assertEqual(self.store.read_last_profile_id(), last.id)
        self.assertEqual(self._vault_bytes(), before)

    def test_refresh_keeps_manual_selection_separate_from_current_profile(self):
        first = self.ctrl.save_current("A")
        (self.game_root / "storage" / "mssdk.db").write_bytes(b"B-credential")
        self.ctrl.save_current("B")
        app = self.make_app()
        app.tree.selection_set(first.id)
        app.refresh()
        self.assertEqual(app.current_var.get(), "当前登录态：B")
        self.assertEqual(app._selected_id(), first.id)

    def test_startup_missing_credentials_does_not_use_remembered_name(self):
        saved = self.ctrl.save_current("已保存的账号")
        (self.game_root / "storage" / "mssdk.db").unlink()
        app = self.make_app()
        self.assertEqual(app.current_var.get(), "当前登录态：未确认")
        self.assertIn("登录文件缺失", app.match_hint_var.get())
        self.assertNotIn(saved.name, app.current_var.get())

    def test_current_profile_full_name_clears_when_match_is_lost(self):
        name = "这是一个需要完整保留并可以悬停查看的长账号档案名称" * 3
        self.ctrl.save_current(name)
        app = self.make_app()
        self.assertEqual(app._current_full_name, name)
        self.assertIn("…", app.current_var.get())
        (self.game_root / "storage" / "mssdk.db").write_bytes(b"unrecognized-credential")
        app.refresh()
        self.assertEqual(app._current_full_name, "")
        self.assertEqual(app.current_var.get(), "当前登录态：未确认")

    def _vault_bytes(self):
        return {p.relative_to(self.store.vault).as_posix(): p.read_bytes()
                for p in self.store.vault.rglob("*") if p.is_file()}

    def test_replace_selected_keeps_name_id_and_other_profile(self):
        name = "需要保留的完整档案名称" * 5
        selected = self.ctrl.save_current(name)
        self.store.write_meta(selected.id, name, saved_at="2000-01-01T00:00:00Z")
        db = self.game_root / "storage" / "mssdk.db"
        db.write_bytes(b"other-credential")
        other = self.ctrl.save_current("另一个档案")
        other_root = self.store.profile_dir(other.id)
        other_bytes = {p.relative_to(other_root): p.read_bytes()
                       for p in other_root.rglob("*") if p.is_file()}
        self.write_login("222", "new-open-id")
        db.write_bytes(b"current-credential")
        live = {item.source: item.source.read_bytes() for item in self.paths.live_files()}
        app = self.make_app()
        app.tree.selection_set(selected.id)
        app._sync_buttons()
        self.assertEqual(str(app.btn_replace.cget("state")), "normal")
        with patch.object(app.dialogs, "askstring") as ask, \
                patch.object(app.dialogs, "askyesno", return_value=True) as confirm:
            app.on_replace_selected()
        ask.assert_not_called()
        confirm.assert_called_once()
        self.assertIn(name, confirm.call_args.args[1])
        updated = self.store.get(selected.id)
        self.assertEqual(updated.name, name)
        self.assertEqual(updated.id, selected.id)
        self.assertNotEqual(updated.saved_at, "2000-01-01T00:00:00Z")
        self.assertEqual(len(self.store.list_profiles()), 2)
        self.assertEqual((self.store.files_dir(selected.id) / "storage" / "mssdk.db").read_bytes(),
                         b"current-credential")
        self.assertEqual({p.relative_to(other_root): p.read_bytes()
                          for p in other_root.rglob("*") if p.is_file()}, other_bytes)
        self.assertEqual({item.source: item.source.read_bytes() for item in self.paths.live_files()}, live)
        self.assertEqual(app._selected_id(), selected.id)
        self.assertEqual(self.store.read_last_profile_id(), selected.id)
        self.assertIn("已替换", app.status_var.get())

    def test_cancel_replace_changes_no_vault_files(self):
        self.ctrl.save_current("A")
        app = self.make_app()
        before = self._vault_bytes()
        with patch.object(app.dialogs, "askyesno", return_value=False), \
                patch.object(app.dialogs, "askstring") as ask:
            app.on_replace_selected()
        self.assertEqual(self._vault_bytes(), before)
        self.assertIn("已取消", app.status_var.get())
        ask.assert_not_called()

    def test_replace_same_content_has_only_one_confirmation(self):
        self.ctrl.save_current("A")
        self.ctrl.save_current("B")
        app = self.make_app()
        with patch.object(app.dialogs, "askyesno", return_value=True) as confirm, \
                patch.object(self.ctrl, "other_profile_with_same_content") as duplicate:
            app.on_replace_selected()
        confirm.assert_called_once()
        duplicate.assert_not_called()
        self.assertEqual(len(self.store.list_profiles()), 2)

    def test_replace_without_selection_does_not_save(self):
        app = self.make_app()
        with patch.object(app.dialogs, "showinfo") as info, \
                patch.object(app.dialogs, "askyesno") as confirm, \
                patch.object(self.ctrl, "save_current") as save:
            app.on_replace_selected()
        info.assert_called_once()
        confirm.assert_not_called()
        save.assert_not_called()

    def test_replace_invalid_root_does_not_save(self):
        self.ctrl.save_current("A")
        app = self.make_app()
        self.ctrl.paths = GamePaths(UNCONFIGURED_ROOT, local_appdata=self.appdata)
        app.refresh()
        with patch.object(app, "ensure_game_root") as ensure, \
                patch.object(app.dialogs, "askyesno") as confirm, \
                patch.object(self.ctrl, "save_current") as save:
            app.on_replace_selected()
        self.assertEqual(str(app.btn_replace.cget("state")), "disabled")
        ensure.assert_called_once()
        confirm.assert_not_called()
        save.assert_not_called()

    def test_replace_rechecks_profile_after_confirmation(self):
        selected = self.ctrl.save_current("A")
        db = self.game_root / "storage" / "mssdk.db"
        db.write_bytes(b"updated")
        app = self.make_app()

        def rename_before_confirmation_returns(*args, **kwargs):
            self.ctrl.rename_profile(selected.id, "renamed")
            return True

        with patch.object(app.dialogs, "askyesno", side_effect=rename_before_confirmation_returns), \
                patch.object(app.dialogs, "showerror") as error:
            app.on_replace_selected()

        self.assertIn("请刷新", error.call_args.args[1])
        self.assertEqual([meta.name for meta in self.store.list_profiles()], ["renamed"])
        self.assertEqual((self.store.files_dir(selected.id) / "storage" / "mssdk.db").read_bytes(), b"db")

    def test_refresh_and_switch_report_busy_without_clearing_selection(self):
        selected = self.ctrl.save_current("A")
        app = self.make_app()

        with self.store.operation_lock(), patch.object(app.dialogs, "showerror") as error:
            app._refresh_now()
            self.assertIn("请稍后重试", app.status_var.get())
            app.on_switch(launch=False)
            self.assertIn("请稍后重试", app.status_var.get())

        error.assert_not_called()
        self.assertEqual(app._selected_id(), selected.id)
        self.assertFalse(self.store.rollback_dir.exists())
        app._refresh_now()
        self.assertEqual(app.status_var.get(), "已刷新")

    def test_replace_missing_profile_reports_error(self):
        selected = self.ctrl.save_current("A")
        app = self.make_app()
        self.store.delete(selected.id)
        with patch.object(app.dialogs, "showerror") as error, \
                patch.object(app.dialogs, "askyesno") as confirm:
            app.on_replace_selected()
        error.assert_called_once()
        confirm.assert_not_called()
        self.assertEqual(self.store.list_profiles(), [])

    def test_replace_failure_reports_error_and_restores_buttons(self):
        self.ctrl.save_current("A")
        app = self.make_app()
        before = self._vault_bytes()
        with patch.object(app.dialogs, "askyesno", return_value=True), \
                patch.object(app.dialogs, "showerror") as error, \
                patch.object(self.ctrl, "save_current", side_effect=OSError("disk full")):
            app.on_replace_selected()
        error.assert_called_once()
        self.assertIn("失败", app.status_var.get())
        self.assertFalse(app._busy)
        self.assertEqual(str(app.btn_replace.cget("state")), "normal")
        self.assertEqual(self._vault_bytes(), before)

    def test_context_replace_targets_right_clicked_profile(self):
        first = self.ctrl.save_current("A")
        db = self.game_root / "storage" / "mssdk.db"
        db.write_bytes(b"B-credential")
        other = self.ctrl.save_current("B")
        app = self.make_app()
        app.tree.selection_set(other.id)
        menu = Mock()
        with patch("app.tk.Menu", return_value=menu), \
                patch.object(app.tree, "identify_row", return_value=first.id):
            app._on_context_menu(SimpleNamespace(y=1, x_root=0, y_root=0))
        item = next(call.kwargs for call in menu.add_command.call_args_list
                    if call.kwargs.get("label") == "替换选中登录态")
        self.assertEqual(item["state"], "normal")
        with patch.object(app.dialogs, "askyesno", return_value=True) as confirm:
            item["command"]()
        self.assertIn("「A」", confirm.call_args.args[1])
        self.assertEqual(app._selected_id(), first.id)
        self.assertEqual((self.store.files_dir(first.id) / "storage" / "mssdk.db").read_bytes(),
                         b"B-credential")
        self.assertEqual(self.store.get(other.id), other)

    def test_context_replace_disabled_for_invalid_root(self):
        selected = self.ctrl.save_current("A")
        app = self.make_app()
        self.ctrl.paths = GamePaths(UNCONFIGURED_ROOT, local_appdata=self.appdata)
        menu = Mock()
        with patch("app.tk.Menu", return_value=menu), \
                patch.object(app.tree, "identify_row", return_value=selected.id):
            app._on_context_menu(SimpleNamespace(y=1, x_root=0, y_root=0))
        item = next(call.kwargs for call in menu.add_command.call_args_list
                    if call.kwargs.get("label") == "替换选中登录态")
        self.assertEqual(item["state"], "disabled")

    def test_rename_and_delete_preserve_valid_selection(self):
        first = self.ctrl.save_current("A")
        second = self.ctrl.save_current("B")
        app = self.make_app()
        app.tree.selection_set(first.id)
        with patch.object(app.dialogs, "askstring", return_value="renamed"):
            app.on_rename()
        self.assertEqual(app._selected_id(), first.id)
        self.assertIn("renamed", app.selected_var.get())
        with patch.object(app.dialogs, "askyesno", return_value=True):
            app.on_delete()
        self.assertEqual(app._selected_id(), second.id)

    def test_busy_shortcuts_do_not_open_dialogs(self):
        self.ctrl.save_current("A")
        app = self.make_app()
        app._set_busy(True)
        with patch.object(app.dialogs, "askstring") as ask, patch.object(app.dialogs, "askyesno") as confirm:
            app.on_save()
            app.on_replace_selected()
            app.on_rename()
            app.on_delete()
            app.on_stop()
            app.on_switch(False)
        ask.assert_not_called()
        confirm.assert_not_called()

    def test_empty_state_disables_selection_actions(self):
        app = self.make_app()
        rows = app.tree.get_children()
        self.assertEqual(len(rows), 1)
        self.assertEqual(app.tree.item(rows[0], "values")[0], "还没有保存的档案")
        self.assertIsNone(app._selected_id())
        self.assertEqual(str(app.btn_replace.cget("state")), "disabled")
        self.assertEqual(str(app.btn_rename.cget("state")), "disabled")
        self.assertEqual(str(app.btn_delete.cget("state")), "disabled")
        self.assertEqual(str(app.btn_switch.cget("state")), "disabled")
        self.assertEqual(str(app.btn_save.cget("state")), "normal")

    def test_launch_failure_reports_successful_switch(self):
        profile = self.ctrl.save_current("A")
        db = self.game_root / "storage" / "mssdk.db"
        db.write_bytes(b"B")
        app = self.make_app()
        with patch.object(self.ctrl, "_launch_fn", side_effect=PermissionError()), patch.object(
            app.dialogs, "showinfo"
        ) as info:
            app.on_switch(True)
        self.assertEqual(db.read_bytes(), b"db")
        self.assertIn("已切换", info.call_args.args[0])
        self.assertFalse(app._busy)

    def test_release_page_only_opens_on_click(self):
        with patch("app.os.startfile") as launch:
            app = self.make_app()
            launch.assert_not_called()
            app.btn_release.invoke()
            launch.assert_called_once_with("https://github.com/shishenyihe/calabiyau-switcher/releases")

    def test_clear_backup_requires_confirmation(self):
        profile = self.ctrl.save_current("A")
        self.ctrl.switch_to(profile.id)
        app = self.make_app()
        with patch.object(app.dialogs, "askyesno", side_effect=[False, True]):
            app.btn_clear.invoke()
            self.assertTrue(self.store.rollback_dir.exists())
            app.btn_clear.invoke()
            self.assertFalse(self.store.rollback_dir.exists())

    def test_busy_disables_all_buttons(self):
        self.ctrl.save_current("大号")
        app = self.make_app()
        app._set_busy(True)
        self.assertEqual(app.status_var.get(), "处理中…")
        for button in app._all_buttons():
            self.assertEqual(str(button.cget("state")), "disabled")
        app._set_busy(False)
        self.assertEqual(str(app.btn_switch.cget("state")), "normal")
        self.assertEqual(str(app.btn_save.cget("state")), "normal")

    def test_shortcuts_and_mouse_bindings(self):
        app = self.make_app()
        self.assertTrue(app.tree.bind("<Double-1>"))
        self.assertTrue(app.tree.bind("<Button-3>"))
        self.assertTrue(app.tree.bind("<Return>"))
        self.assertTrue(app.root.bind("<F5>"))
        self.assertTrue(app.root.bind("<F2>"))
        self.assertTrue(app.root.bind("<Delete>"))

    def test_column_sort_toggles_direction(self):
        self.ctrl.save_current("大号")
        app = self.make_app()
        app._on_sort("name")
        self.assertEqual(app._sort_column, "name")
        self.assertFalse(app._sort_reverse)
        app._on_sort("name")
        self.assertEqual(app._sort_column, "name")
        self.assertTrue(app._sort_reverse)

    def test_status_levels_change_color(self):
        app = self.make_app()
        app._set_status("出错了", "error")
        self.assertEqual(app.status_var.get(), "出错了")
        self.assertEqual(str(app.status_label.cget("foreground")), "#B00020")
        app._set_status("好了", "ok")
        self.assertEqual(str(app.status_label.cget("foreground")), "#0B6B3A")

    def test_invalid_game_root_disables_actions(self):
        self.ctrl.save_current("大号")
        app = self.make_app()
        self.ctrl.paths = GamePaths(UNCONFIGURED_ROOT, local_appdata=self.appdata)
        app.refresh()
        self.assertEqual(str(app.btn_save.cget("state")), "disabled")
        self.assertIn("未设置", app.path_var.get())


class FormatSavedAtTests(unittest.TestCase):
    def test_formats_utc_to_local(self):
        expected = (
            datetime.strptime("2026-08-28T09:26:57Z", "%Y-%m-%dT%H:%M:%SZ")
            .replace(tzinfo=timezone.utc)
            .astimezone()
            .strftime("%Y-%m-%d %H:%M")
        )
        self.assertEqual(format_saved_at("2026-08-28T09:26:57Z"), expected)

    def test_keeps_unknown_values(self):
        self.assertEqual(format_saved_at("nonsense"), "nonsense")
        self.assertEqual(format_saved_at(""), "-")


if __name__ == "__main__":
    unittest.main()
