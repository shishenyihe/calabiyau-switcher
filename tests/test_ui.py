"""Modal keyboard behavior: Cancel must never approve an operation."""
import sys
import tkinter as tk
import unittest
from pathlib import Path
from tkinter import ttk

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from ui import ThemedDialogs


class DialogTests(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest("no display")
        self.root.geometry("400x200")
        self.root.update()
        self.dialogs = ThemedDialogs(self.root)
        self.timeout = self.root.after(4000, self.fail_timeout)

    def fail_timeout(self):
        for child in self.root.winfo_children():
            if isinstance(child, tk.Toplevel):
                child.destroy()
        self.timed_out = True

    def tearDown(self):
        self.root.after_cancel(self.timeout)
        self.root.destroy()
        self.assertFalse(getattr(self, "timed_out", False), "dialog did not close")

    def top(self):
        return next(child for child in self.root.winfo_children() if isinstance(child, tk.Toplevel))

    def children(self, widget, cls):
        result = []
        for child in widget.winfo_children():
            if isinstance(child, cls):
                result.append(child)
            result.extend(self.children(child, cls))
        return result

    def button(self, text):
        return next(b for b in self.children(self.top(), ttk.Button) if b.cget("text") == text)

    def test_cancel_does_not_accept_confirmation(self):
        self.root.after(100, lambda: self.button("取消").invoke())
        self.assertFalse(self.dialogs.askyesno("确认", "测试确认"))

    def test_enter_on_cancel_does_not_accept_confirmation(self):
        def enter():
            self.button("取消").focus_force()
            self.top().event_generate("<Return>")
        self.root.after(100, enter)
        self.assertFalse(self.dialogs.askyesno("确认", "测试确认"))

    def test_escape_returns_none_for_input(self):
        def escape():
            self.top().focus_force()
            self.top().event_generate("<Escape>")
        self.root.after(100, escape)
        self.assertIsNone(self.dialogs.askstring("输入", "测试输入"))

    def test_enter_on_input_returns_text(self):
        def enter():
            entry = self.children(self.top(), ttk.Entry)[0]
            entry.delete(0, "end")
            entry.insert(0, "新档案")
            entry.focus_force()
            entry.event_generate("<Return>")
        self.root.after(100, enter)
        self.assertEqual(self.dialogs.askstring("输入", "测试输入", initialvalue="旧档案"), "新档案")

    def test_confirmation_accepts_explicit_continue(self):
        self.root.after(100, lambda: self.button("继续").invoke())
        self.assertTrue(self.dialogs.askyesno("确认", "测试确认"))

    def test_information_dialog_closes_with_ok(self):
        self.root.after(100, lambda: self.button("确定").invoke())
        self.assertIsNone(self.dialogs.showinfo("说明", "测试说明"))


if __name__ == "__main__":
    unittest.main()
