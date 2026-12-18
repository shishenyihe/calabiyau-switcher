from __future__ import annotations

import os
import tkinter as tk
from tkinter import font as tkfont
from datetime import datetime, timezone
from pathlib import Path
from tkinter import filedialog, ttk

from controller import CurrentStatus, LaunchError, ProcessesRunning, SwitcherController, build_controller
from detect import find_candidates
from processes import BlockingProcess
from profiles import ProfileMeta, VaultBusyError
from snapshot import RestoreError, SnapshotError
from ui import BG, SELECTED, STATUS_COLORS, SURFACE, TEXT, DesktopLayout, ThemedDialogs, asset_path


VERSION = "1.0.1"
RELEASES_URL = "https://github.com/shishenyihe/calabiyau-switcher/releases"

DISCLAIMER = (
    "每个账号先在本机用官方启动器登录，再保存档案。\n\n"
    "切换前需要结束启动器和游戏；工具会先备份，恢复失败时尝试回滚。\n\n"
    "启动时自动对照已保存档案，顶部“当前登录态”显示唯一匹配的档案名。"
    "匹配只表示文件内容一致，账号身份与登录有效期请以官方启动器为准。"
    "官方程序更新文件后可能无法匹配；按 F5 可重新检测，仍可选择已有档案切换。\n\n"
    "登录失效时请在官方启动器重新登录，选中对应档案，点击“替换选中登录态”并确认。"
    "档案名称会保留。"
    "换电脑也需要重新登录并保存。\n\n"
    "档案含登录凭证，位于 %LOCALAPPDATA%\\CalabiYauSwitcher，"
    "请勿上传、分享或复制到其他电脑。\n\n"
    "「查看新版」会用浏览器打开 GitHub 发布页。程序不会自动联网或下载。"
)


def format_saved_at(value: str) -> str:
    raw = (value or "").strip()
    if not raw:
        return "-"
    try:
        parsed = datetime.strptime(raw, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return raw
    return parsed.astimezone().strftime("%Y-%m-%d %H:%M")


def enable_dpi_awareness() -> None:
    try:
        import ctypes
    except ImportError:
        return
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("CalabiYau.Switcher")
    except Exception:
        pass
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
        return
    except Exception:
        pass
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass


class SwitcherApp(DesktopLayout):
    def __init__(self, root: tk.Tk, controller: SwitcherController) -> None:
        self.root = root
        self.ctrl = controller
        self._profile_ids: set[str] = set()
        self._sort_column = "saved_at"
        self._sort_reverse = True
        self._busy = False
        root.title(f"卡拉比丘账户切换器 v{VERSION}")
        self.scale = max(1.0, root.winfo_fpixels("1i") / 96)
        self.u = lambda value: round(value * self.scale)
        self.dialogs = ThemedDialogs(root, self.scale)
        self._images: dict[str, tk.PhotoImage] = {}
        root.minsize(self.u(760), self.u(540))
        root.geometry(f"{self.u(900)}x{self.u(620)}")
        root.configure(background=BG)
        # A *Font option would override ttk's title/section font styles.
        for font_name in ("TkDefaultFont", "TkTextFont", "TkMenuFont"):
            tkfont.nametofont(font_name, root=root).configure(family="Microsoft YaHei UI", size=10)
        root._app_icons = [tk.PhotoImage(master=root, file=str(asset_path(f"app-{size}.png")))
                           for size in (16, 32, 64, 256)]
        root._app_icon = root._app_icons[2]
        root.iconphoto(True, *root._app_icons)
        self._configure_style()
        self._build()
        self._bind_shortcuts()
        self.refresh()

    def on_release(self) -> None:
        if self._busy:
            return
        try:
            os.startfile(RELEASES_URL)
        except OSError:
            self.dialogs.showinfo("请在浏览器中打开", RELEASES_URL, parent=self.root)

    def on_clear_rollback(self) -> None:
        if self._busy or not self.dialogs.askyesno(
            "清理回滚备份",
            "确定删除上次切换前的登录文件备份？清理后无法用它恢复。"
            "如果上次切换失败且尚未恢复，请取消。保存的档案和当前游戏文件不受影响。",
            parent=self.root,
        ):
            return
        try:
            self.ctrl.clear_rollback()
        except (VaultBusyError, OSError) as exc:
            self._report_operation_error("清理失败", exc)
            return
        self._set_status("已清理回滚备份", "ok")

    def on_help(self) -> None:
        if not self._busy:
            self.dialogs.showinfo("使用说明", DISCLAIMER, parent=self.root)

    def _bind_shortcuts(self) -> None:
        self.root.bind("<F5>", lambda event: self._refresh_now())
        self.root.bind("<F2>", lambda event: self.on_rename())
        self.root.bind("<Delete>", lambda event: self.on_delete())

    def _all_buttons(self) -> tuple[ttk.Button, ...]:
        return (
            self.btn_save,
            self.btn_replace,
            self.btn_switch_launch,
            self.btn_switch,
            self.btn_stop,
            self.btn_rename,
            self.btn_delete,
            self.btn_refresh,
            self.btn_change_dir,
            self.btn_help,
            self.btn_clear,
            self.btn_release,
        )

    def _on_root_configure(self, event: tk.Event) -> None:
        if event.widget is not self.root:
            return
        width = max(int(event.width), 320)
        self.path_label.configure(wraplength=max(width - self.u(190), self.u(200)))
        for label in (self.match_label, self.match_hint_label, self.selection_label):
            label.configure(wraplength=max(width - self.u(90), self.u(200)))
        self.status_label.configure(wraplength=max(width - self.u(300), self.u(150)))

    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        if busy:
            self.status_var.set("处理中…")
            self.status_label.configure(foreground=STATUS_COLORS["info"])
        for button in self._all_buttons():
            button.configure(state="disabled" if busy else "normal")
        self.root.update_idletasks()
        if not busy:
            self._sync_buttons()

    def _sync_buttons(self) -> None:
        valid = self.ctrl.game_root_valid()
        has_selection = self._selected_id() is not None

        def state(enabled: bool) -> str:
            return "normal" if enabled and not self._busy else "disabled"

        self.btn_save.configure(state=state(valid))
        self.btn_replace.configure(state=state(valid and has_selection))
        self.btn_switch_launch.configure(state=state(valid and has_selection))
        self.btn_switch.configure(state=state(valid and has_selection))
        self.btn_stop.configure(state=state(True))
        self.btn_rename.configure(state=state(has_selection))
        self.btn_delete.configure(state=state(has_selection))
        for button in (self.btn_refresh, self.btn_change_dir, self.btn_help, self.btn_clear, self.btn_release):
            button.configure(state=state(True))
        selected_id = self._selected_id()
        selected = next((meta for meta in getattr(self, "_profiles", []) if meta.id == selected_id), None)
        name = selected.name if selected else ""
        self._selected_full_name = name
        self.selected_var.set(f"已选：{name[:40]}{'…' if len(name) > 40 else ''}" if selected else "先用官方启动器登录，再保存当前登录态")

    def refresh(self) -> bool:
        try:
            with self.ctrl.store.operation_lock():
                status = self.ctrl.current_status()
                profiles = self.ctrl.list_profiles()
                last_id = self.ctrl.store.read_last_profile_id()
        except (VaultBusyError, OSError) as exc:
            self._report_operation_error("刷新失败", exc)
            return False

        valid = self.ctrl.game_root_valid()
        if valid:
            self.path_var.set(f"游戏目录：{self.ctrl.paths.game_root}")
        else:
            self.path_var.set("游戏目录：未设置（请选择完整的游戏安装目录）")

        matched = status.matched_profiles
        self._current_full_name = ""
        if status.match_state == "unique":
            name = matched[0].name
            self._current_full_name = name
            current = f"当前登录态：{name[:28]}{'…' if len(name) > 28 else ''}"
            hint = "已匹配保存的档案；账号身份与登录有效期请以官方启动器为准。"
        elif status.match_state == "multiple":
            current = "当前登录态：多份档案匹配"
            hint = f"有 {len(matched)} 份档案与当前文件一致，无法唯一确认。可按名称选择切换。"
        else:
            current = "当前登录态：未确认"
            hint = ("登录文件缺失、无法读取或正在变化，请稍后刷新。" if status.match_state == "unavailable"
                    else "当前文件与已保存快照不一致；仍可选择档案切换，或登录后保存。")
        if status.unavailable_profile_ids and matched:
            hint += " 部分档案文件无法读取。"
        if self.ctrl.store.skipped_count:
            hint += f" 已跳过 {self.ctrl.store.skipped_count} 个损坏或无法读取的档案。"
        self.current_var.set(current)
        self.match_hint_var.set(hint)

        self._fill_tree(status, profiles, last_id)
        self._sync_buttons()
        return True

    def _fill_tree(
        self, status: CurrentStatus, profiles: list[ProfileMeta], last_id: str | None
    ) -> None:
        keep_id = self._selected_id()
        self.tree.delete(*self.tree.get_children())
        self._profile_ids = set()
        self._profiles = profiles
        self.count_var.set(f"{len(profiles)} 个")
        if not profiles:
            self.tree.insert(
                "", tk.END, iid="empty", values=("还没有保存的档案", "", ""), tags=("empty",)
            )
            return
        matched = {meta.id for meta in status.matched_profiles}
        ambiguous = status.match_state == "multiple"
        self._profile_states = {meta.id: ("内容一致（多份）" if ambiguous else "文件一致")
                                if meta.id in matched else "无法读取"
                                if meta.id in status.unavailable_profile_ids else "" for meta in profiles}
        titles = {"name": "档案名称", "saved_at": "保存时间", "state": "文件匹配"}
        for column, title in titles.items():
            arrow = (" ↓" if self._sort_reverse else " ↑") if column == self._sort_column else ""
            self.tree.heading(column, text=title + arrow)
        for meta in sorted(profiles, key=self._sort_key, reverse=self._sort_reverse):
            if meta.id in matched:
                state_text = "内容一致（多份）" if ambiguous else "文件一致"
                tags: tuple[str, ...] = ("current",)
            elif meta.id in status.unavailable_profile_ids:
                state_text = "无法读取"
                tags = ("unavailable",)
            else:
                state_text = ""
                tags = ()
            self.tree.insert(
                "",
                tk.END,
                iid=meta.id,
                values=(
                    meta.name,
                    format_saved_at(meta.saved_at),
                    state_text,
                ),
                tags=tags,
            )
            self._profile_ids.add(meta.id)
        if keep_id and keep_id in self._profile_ids:
            self.tree.selection_set(keep_id)
            self.tree.see(keep_id)
        elif self._profile_ids:
            current = status.unique_profile if status.match_state == "unique" else None
            preferred_id = current.id if current is not None else last_id
            self.tree.selection_set(preferred_id if preferred_id in self._profile_ids else self.tree.get_children()[0])
            self.tree.see(self.tree.selection()[0])

    def _sort_key(self, meta: ProfileMeta) -> str:
        if self._sort_column == "name":
            return meta.name
        if self._sort_column == "state":
            return self._profile_states.get(meta.id, "")
        return meta.saved_at

    def _on_sort(self, column: str) -> None:
        if self._sort_column == column:
            self._sort_reverse = not self._sort_reverse
        else:
            self._sort_column = column
            self._sort_reverse = column == "saved_at"
        self.refresh()

    def _selected_id(self) -> str | None:
        selection = self.tree.selection()
        if not selection:
            return None
        candidate = selection[0]
        return candidate if candidate in self._profile_ids else None

    def _refresh_now(self) -> None:
        if self._busy:
            return
        if self.refresh():
            self._set_status("已刷新", "ok")

    def _set_status(self, text: str, level: str = "info") -> None:
        self.status_var.set(text)
        self.status_label.configure(foreground=STATUS_COLORS.get(level, STATUS_COLORS["info"]))

    def _report_operation_error(self, title: str, exc: Exception) -> None:
        if isinstance(exc, VaultBusyError):
            self._set_status(str(exc), "warn")
            return
        self._set_status(title, "error")
        self.dialogs.showerror(title, str(exc), parent=self.root)

    def _on_activate(self, event: tk.Event) -> None:
        if self._busy:
            return
        row = self.tree.identify_row(event.y)
        if not row:
            return
        self.tree.selection_set(row)
        self._sync_buttons()
        self.on_switch(launch=True)

    def _on_return(self, event: tk.Event) -> None:
        if self._busy:
            return
        if self._selected_id() is not None:
            self.on_switch(launch=True)

    def _on_context_menu(self, event: tk.Event) -> None:
        row = self.tree.identify_row(event.y)
        if row:
            self.tree.selection_set(row)
            self._sync_buttons()
        has_selection = self._selected_id() is not None
        state = "normal" if has_selection and not self._busy else "disabled"
        menu = tk.Menu(self.root, tearoff=0, background=SURFACE, foreground=TEXT,
                       activebackground=SELECTED, activeforeground=TEXT)
        menu.add_command(
            label="切换并启动", command=lambda: self.on_switch(launch=True), state=state
        )
        menu.add_command(
            label="仅切换不启动", command=lambda: self.on_switch(launch=False), state=state
        )
        menu.add_separator()
        replace_state = "normal" if has_selection and self.ctrl.game_root_valid() and not self._busy else "disabled"
        menu.add_command(label="替换选中登录态", command=self.on_replace_selected, state=replace_state)
        menu.add_separator()
        menu.add_command(label="重命名", command=self.on_rename, state=state)
        menu.add_command(label="删除档案", command=self.on_delete, state=state)
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()

    def ensure_game_root(self) -> None:
        if self.ctrl.game_root_valid():
            return
        candidates = find_candidates()
        if len(candidates) == 1:
            path = candidates[0]
            if self.dialogs.askyesno(
                "检测到游戏目录",
                f"使用这个安装目录？\n{path}",
                parent=self.root,
            ):
                try:
                    self.ctrl.set_game_root(path)
                    self.refresh()
                    self._set_status(f"已设置游戏目录：{path}", "ok")
                    return
                except ValueError as exc:
                    self.dialogs.showerror("无效目录", str(exc), parent=self.root)
                except (VaultBusyError, OSError) as exc:
                    self._report_operation_error("设置目录失败", exc)
                    return
        elif candidates:
            listed = "\n".join(str(item) for item in candidates[:5])
            self.dialogs.showinfo(
                "检测到多个目录",
                "请选择包含 CalabiYau.exe 和游戏文件的完整安装目录。\n\n" + listed,
                parent=self.root,
            )
        else:
            self.dialogs.showinfo(
                "需要游戏目录",
                "未找到启动器。请选择包含 CalabiYau.exe 和游戏文件的完整安装目录。",
                parent=self.root,
            )
        self.on_change_dir()

    def on_change_dir(self) -> None:
        if self._busy:
            return
        initial = str(self.ctrl.paths.game_root) if self.ctrl.game_root_valid() else ""
        chosen = filedialog.askdirectory(
            parent=self.root,
            title="选择卡拉比丘安装目录（含 CalabiYau.exe）",
            initialdir=initial or None,
        )
        if not chosen:
            self._set_status("已取消更改目录")
            return
        path = Path(chosen)
        try:
            self.ctrl.set_game_root(path)
        except ValueError as exc:
            self.dialogs.showerror("无效目录", str(exc), parent=self.root)
            self._set_status("游戏目录无效", "error")
            return
        except (VaultBusyError, OSError) as exc:
            self._report_operation_error("设置目录失败", exc)
            return
        self.refresh()
        self._set_status(f"已设置游戏目录：{path}", "ok")

    def on_save(self) -> None:
        if self._busy:
            return
        if not self.ctrl.game_root_valid():
            self.ensure_game_root()
            return
        name = self.dialogs.askstring("保存档案", "为当前登录态起个容易辨认的名称：", parent=self.root)
        if name is None or name is False:
            self._set_status("已取消保存")
            return
        name = name.strip()
        if not name:
            self.dialogs.showerror("名称不能为空", "请输入档案名称，再保存。", parent=self.root)
            return
        try:
            with self.ctrl.store.operation_lock():
                existing = self.ctrl.store.find_by_name(name)
                other = self.ctrl.other_profile_with_same_content(name) if existing is None else None
        except (VaultBusyError, OSError) as exc:
            self._report_operation_error("保存失败", exc)
            return
        if existing is not None:
            if not self.dialogs.askyesno("覆盖档案", f"用当前登录文件覆盖「{name}」？旧快照将被替换。", parent=self.root):
                self._set_status("已取消覆盖")
                return
        elif other is not None and not self.dialogs.askyesno(
            "登录文件内容一致",
            f"登录文件与已有档案「{other.name}」一致。仍保存为「{name}」？\n这只表示文件内容相同，不用于判断账号身份。",
            parent=self.root,
        ):
            self._set_status("已取消保存")
            return
        self._set_busy(True)
        try:
            meta = self.ctrl.save_current(name, expected_profile_id=existing.id if existing else "")
        except Exception as exc:
            self._report_operation_error("保存失败", exc)
            return
        finally:
            self._set_busy(False)
        self.refresh()
        self._set_status(f"已保存「{meta.name}」", "ok")

    def on_replace_selected(self) -> None:
        if self._busy:
            return
        if not self.ctrl.game_root_valid():
            self.ensure_game_root()
            return
        profile_id = self._selected_id()
        if profile_id is None:
            self.dialogs.showinfo("未选择", "请先选择一个档案。", parent=self.root)
            return
        try:
            with self.ctrl.store.operation_lock():
                selected = self.ctrl.store.get(profile_id)
        except Exception as exc:
            self._report_operation_error("替换失败", exc)
            return
        if not self.dialogs.askyesno(
            "替换登录态",
            f"用当前登录文件替换「{selected.name}」的已保存登录态？\n"
            "档案名称保持不变，旧快照将被覆盖。",
            parent=self.root,
        ):
            self._set_status("已取消替换")
            return
        self._set_busy(True)
        try:
            meta = self.ctrl.save_current(selected.name, expected_profile_id=selected.id)
        except Exception as exc:
            self._report_operation_error("替换失败", exc)
            return
        finally:
            self._set_busy(False)
        self.refresh()
        self._set_status(f"已替换「{meta.name}」的登录态", "ok")

    def on_rename(self) -> None:
        if self._busy:
            return
        profile_id = self._selected_id()
        if not profile_id:
            self.dialogs.showinfo("未选择", "请先选择一个档案。", parent=self.root)
            return
        try:
            with self.ctrl.store.operation_lock():
                meta = self.ctrl.store.get(profile_id)
        except (VaultBusyError, OSError) as exc:
            self._report_operation_error("重命名失败", exc)
            return
        name = self.dialogs.askstring(
            "重命名",
            "新名称：",
            initialvalue=meta.name,
            parent=self.root,
        )
        if not name:
            self._set_status("已取消重命名")
            return
        try:
            renamed = self.ctrl.rename_profile(profile_id, name)
        except (VaultBusyError, OSError, ValueError) as exc:
            self._report_operation_error("重命名失败", exc)
            return
        self.refresh()
        self._set_status(f"已重命名为「{renamed.name}」", "ok")

    def on_delete(self) -> None:
        if self._busy:
            return
        profile_id = self._selected_id()
        if not profile_id:
            self.dialogs.showinfo("未选择", "请先选择一个档案。", parent=self.root)
            return
        try:
            with self.ctrl.store.operation_lock():
                meta = self.ctrl.store.get(profile_id)
        except (VaultBusyError, OSError) as exc:
            self._report_operation_error("删除失败", exc)
            return
        if not self.dialogs.askyesno(
            "删除档案",
            f"删除「{meta.name}」？\n此操作只删除保存的快照，不会注销账号。当前登录文件和回滚备份仍可能保留凭证。",
            parent=self.root,
        ):
            self._set_status("已取消删除")
            return
        try:
            self.ctrl.delete_profile(profile_id)
        except (VaultBusyError, OSError) as exc:
            self._report_operation_error("删除失败", exc)
            return
        self.refresh()
        self._set_status(f"已删除「{meta.name}」", "ok")

    def on_stop(self) -> None:
        if self._busy:
            return
        if not self.dialogs.askyesno("结束进程", "强制结束卡拉比丘启动器和游戏？未保存的进度可能丢失。", parent=self.root):
            self._set_status("已取消结束进程")
            return
        self._set_busy(True)
        try:
            remaining = self.ctrl.stop_game()
        except (VaultBusyError, OSError) as exc:
            self._report_operation_error("结束进程失败", exc)
            return
        finally:
            self._set_busy(False)
        if remaining:
            self._set_status("占用：进程未能结束", "error")
            self.dialogs.showerror(
                "未能结束",
                _format_processes(remaining),
                parent=self.root,
            )
            return
        self._set_status("启动器/游戏已结束", "ok")

    def on_switch(self, launch: bool) -> None:
        if self._busy:
            return
        if not self.ctrl.game_root_valid():
            self.ensure_game_root()
            return
        profile_id = self._selected_id()
        if not profile_id:
            self.dialogs.showinfo("未选择", "请先选择一个档案。", parent=self.root)
            return
        meta = self._attempt_switch(profile_id, launch=launch, stop_if_running=False)
        if meta is None:
            return
        self.refresh()
        action = "切换并启动" if launch else "仅切换"
        self._set_status(f"{action}成功：{meta.name}", "ok")

    def _attempt_switch(
        self, profile_id: str, *, launch: bool, stop_if_running: bool
    ) -> ProfileMeta | None:
        self._set_busy(True)
        try:
            return self.ctrl.switch_to(profile_id, stop_if_running=stop_if_running, launch=launch)
        except LaunchError as exc:
            self._set_busy(False)
            self.refresh()
            self._set_status(str(exc), "warn")
            self.dialogs.showinfo("已切换，启动失败", str(exc), parent=self.root)
            return None
        except ProcessesRunning as exc:
            self._set_busy(False)
            if stop_if_running:
                self._set_status("占用：进程未能结束", "error")
                self.dialogs.showerror("占用", str(exc), parent=self.root)
                return None
            if not self.dialogs.askyesno(
                "进程占用",
                "启动器或游戏正在运行，强制结束后再切换？\n" + _format_processes(exc.processes),
                parent=self.root,
            ):
                self._set_status("占用：已取消切换", "warn")
                return None
            return self._attempt_switch(profile_id, launch=launch, stop_if_running=True)
        except Exception as exc:
            self._handle_switch_error(exc)
            return None
        finally:
            self._set_busy(False)

    def _handle_switch_error(self, exc: Exception) -> None:
        if isinstance(exc, VaultBusyError):
            self._report_operation_error("切换失败", exc)
            return
        if isinstance(exc, ProcessesRunning):
            self._set_status("占用：进程未能结束", "error")
            self.dialogs.showerror("占用", str(exc), parent=self.root)
            return
        if isinstance(exc, RestoreError):
            self._set_status("切换失败，请查看错误详情", "error")
            self.dialogs.showerror("切换失败", str(exc), parent=self.root)
            return
        if isinstance(exc, SnapshotError):
            self._set_status("切换失败", "error")
            self.dialogs.showerror("切换失败", str(exc), parent=self.root)
            return
        self._set_status("切换失败", "error")
        self.dialogs.showerror("切换失败", str(exc), parent=self.root)


def _format_processes(processes: list[BlockingProcess]) -> str:
    return "\n".join(f"{item.name}  PID {item.pid}" for item in processes)


def main() -> None:
    enable_dpi_awareness()
    controller = build_controller()
    root = tk.Tk()
    app = SwitcherApp(root, controller)
    root.after_idle(app.ensure_game_root)
    root.mainloop()


if __name__ == "__main__":
    main()
