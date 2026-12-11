"""Safe UI preview with disposable files and a launcher stub, never live accounts."""
from __future__ import annotations

import argparse
import json
import sys
import tempfile
import tkinter as tk
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from app import SwitcherApp, enable_dpi_awareness
from controller import SwitcherController
from paths import GamePaths
from profiles import ProfileStore
from snapshot import SnapshotService


def check_layout(app):
    root = app.root
    root.update()
    problems = []
    for widget in (*app._all_buttons(), app.tree, app.status_label, app.match_label, app.selection_label):
        x = widget.winfo_rootx() - root.winfo_rootx()
        y = widget.winfo_rooty() - root.winfo_rooty()
        if (not widget.winfo_ismapped() or x < 0 or y < 0 or
                x + widget.winfo_width() > root.winfo_width() + 2 or
                y + widget.winfo_height() > root.winfo_height() + 2):
            problems.append(str(widget))
    if app.tree.winfo_height() < app.u(90):
        problems.append("table too short")
    buttons = app._all_buttons()
    for button in buttons:
        if button.winfo_width() < button.winfo_reqwidth():
            problems.append(f"button clipped: {button}")
    for index, left in enumerate(buttons):
        for right in buttons[index + 1:]:
            overlap_x = min(left.winfo_rootx() + left.winfo_width(), right.winfo_rootx() + right.winfo_width()) - max(left.winfo_rootx(), right.winfo_rootx())
            overlap_y = min(left.winfo_rooty() + left.winfo_height(), right.winfo_rooty() + right.winfo_height()) - max(left.winfo_rooty(), right.winfo_rooty())
            if overlap_x > 0 and overlap_y > 0:
                problems.append(f"overlap: {left} {right}")
    return {"scale": round(app.scale, 2), "window": [root.winfo_width(), root.winfo_height()],
            "tree_height": app.tree.winfo_height(), "problems": problems}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scale", type=float, choices=(1.0, 1.25, 1.5), default=1.0)
    parser.add_argument("--empty", action="store_true")
    parser.add_argument("--long", action="store_true")
    parser.add_argument("--minimum", action="store_true")
    parser.add_argument("--check-layout", action="store_true")
    parser.add_argument("--auto-close", type=int, default=300)
    options = parser.parse_args()
    enable_dpi_awareness()
    with tempfile.TemporaryDirectory(prefix="switcher-preview-") as temp:
        base = Path(temp)
        paths = GamePaths(base / "game", base / "appdata")
        db = paths.game_root / "storage" / "mssdk.db"
        db.parent.mkdir(parents=True)
        paths.launcher_exe.write_bytes(b"preview-only")
        store = ProfileStore(base / "vault")
        controller = SwitcherController(paths, store, SnapshotService(paths, store),
                                       list_blocking=lambda: [], stop_blocking=lambda: [], launch_fn=lambda exe: None)
        db.write_bytes(b"preview-current")
        if not options.empty:
            for index, name in enumerate(("日常主号", "周末小号", "排位练习")):
                db.write_bytes(f"preview-{index}".encode())
                if options.long and index == 2:
                    name = "这是一个用于验证窗口缩放与长档案名称显示的测试档案" * 5
                controller.save_current(name)
        root = tk.Tk()
        root.withdraw()
        root.tk.call("tk", "scaling", options.scale * 96 / 72)
        app = SwitcherApp(root, controller)
        root.title(f"卡拉比丘 · 界面预览 {options.scale:.0%}")
        if options.minimum:
            root.geometry(f"{app.u(760)}x{app.u(540)}")
        root.deiconify()
        root.update()
        report = check_layout(app)
        print(json.dumps(report, ensure_ascii=True), flush=True)
        if options.check_layout:
            root.destroy()
            return 1 if report["problems"] else 0
        root.after(options.auto_close * 1000, root.destroy)
        root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
