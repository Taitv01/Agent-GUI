"""Third desktop tab: local multi-project queue and progress inspection."""
import json
import queue
import threading
from pathlib import Path
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, simpledialog

from .task_queue import TaskQueue, session_info
from .router import route


class Dashboard:
    def __init__(self, parent, app):
        self.app = app
        self.store = TaskQueue()
        self.bus = queue.Queue()
        self.active = False
        self.parent = parent
        self.summary = tk.StringVar(value="")
        ttk.Label(parent, textvariable=self.summary, style="Section.TLabel").pack(anchor="w", pady=5)
        bar = ttk.Frame(parent)
        bar.pack(fill="x")
        for label, callback in [("Tạo từ Tab 01", self.add_current), ("Thêm phiên", self.add), ("Phê duyệt", self.approve),
                                ("Chạy tiếp theo", self.run_next), ("Làm mới", self.refresh),
                                ("Gợi ý model", self.suggest)]:
            ttk.Button(bar, text=label, command=callback).pack(side="left", padx=2)
        cols = ("project", "priority", "status", "phase", "calls")
        self.table = ttk.Treeview(parent, columns=cols, show="headings", height=12)
        for col, title, width in zip(cols, ["Dự án", "Ưu tiên", "Trạng thái", "Bước", "Lượt gọi"], [180,75,150,130,80]):
            self.table.heading(col, text=title)
            self.table.column(col, width=width, stretch=col in ("project", "status"))
        self.table.pack(fill="both", expand=True, pady=6)
        self.table.bind("<<TreeviewSelect>>", self.details)
        self.log = tk.Text(parent, height=9, wrap="word", state="disabled")
        self.log.pack(fill="both", expand=True)
        self.refresh()
        parent.after(1000, self.poll)

    def selected(self):
        selection = self.table.selection()
        return next((r for r in self.store.list() if str(r["id"]) in selection), None)

    def show(self, text):
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        self.log.insert("end", text)
        self.log.configure(state="disabled")

    def refresh(self):
        rows = self.store.list()
        selected = self.table.selection()
        for item in self.table.get_children():
            self.table.delete(item)
        counts = {}
        for row in rows:
            status = row["status"]
            counts[status] = counts.get(status, 0) + 1
            try:
                _, _, _, req, state = session_info(row["folder"])
                phase = state["phase"]
                calls = f"{state.get('agent_calls', 0)}/{req.get('max_agent_calls', 30)}"
            except Exception:
                phase, calls = "INVALID", "?"
            self.table.insert("", "end", iid=str(row["id"]), values=(Path(row["project"]).name,
                              row["priority"], status, phase, calls))
        for item in selected:
            if self.table.exists(item):
                self.table.selection_add(item)
        self.summary.set(" | ".join([f"Tổng: {len(rows)}"] + [f"{k}: {v}" for k,v in sorted(counts.items())]))

    def details(self, _event=None):
        row = self.selected()
        if not row:
            return
        try:
            folder, _, _, req, state = session_info(row["folder"])
            # Only event tail, not raw provider output or credential files.
            events = folder / "events.jsonl"
            tail = ""
            if events.is_file():
                with events.open("rb") as stream:
                    stream.seek(max(0, events.stat().st_size - 8192))
                    tail = stream.read().decode("utf-8", errors="replace")
            self.show(f"{row['project']}\n{req['task']}\n{state['status']} / {state['phase']}\n{tail}")
        except Exception as exc:
            self.show(str(exc))

    def add_current(self):
        if self.active or self.app.active:
            return
        priority = simpledialog.askinteger("Ưu tiên", "0–100", initialvalue=50, minvalue=0, maxvalue=100)
        if priority is None:
            return
        try:
            folder = self.app.prepare_session()
            self.store.add(folder, priority)
            self.refresh()
        except Exception as exc:
            messagebox.showerror("Queue", str(exc))

    def add(self):
        path = filedialog.askopenfilename(title="Chọn request.json của phiên", filetypes=[("Request", "request.json")])
        if not path:
            return
        priority = simpledialog.askinteger("Ưu tiên", "0–100 (cao hơn chạy trước)", initialvalue=50, minvalue=0, maxvalue=100)
        if priority is None:
            return
        try:
            self.store.add(Path(path).parent, priority)
            self.refresh()
        except Exception as exc:
            messagebox.showerror("Queue", str(exc))

    def approve(self):
        row = self.selected()
        if not row:
            return
        try:
            _, _, _, req, _ = session_info(row["folder"])
            if messagebox.askyesno("Phê duyệt thực thi", f"Dự án: {row['project']}\nAgent: {req['agents']}\n\n{req['task']}\n\nCho phép Agent thực thi phạm vi này?"):
                self.store.approve(row["id"])
                self.refresh()
        except Exception as exc:
            messagebox.showerror("Queue", str(exc))

    def run_next(self):
        if self.active or self.app.active:
            return
        if not messagebox.askyesno("Chạy hàng đợi", "Chạy một phiên đã phê duyệt theo độ ưu tiên?"):
            return
        self.active = True
        def work():
            try:
                self.bus.put(("result", self.store.run_next(lambda msg: self.bus.put(("log", msg)))))
            except Exception as exc:
                self.bus.put(("result", str(exc)))
        threading.Thread(target=work, daemon=False).start()

    def suggest(self):
        path = filedialog.askopenfilename(title="Chọn model inventory JSON", filetypes=[("JSON", "*.json")])
        if not path:
            return
        kind = simpledialog.askstring("Loại nhiệm vụ", "Capability (ví dụ coding, review)")
        if not kind:
            return
        try:
            self.show(json.dumps(route(json.loads(Path(path).read_text(encoding="utf-8")), kind), ensure_ascii=False, indent=2))
        except Exception as exc:
            messagebox.showerror("Router", str(exc))

    def poll(self):
        try:
            while True:
                kind, value = self.bus.get_nowait()
                self.show(str(value))
                if kind == "result":
                    self.active = False
        except queue.Empty:
            pass
        try:
            self.refresh()
        finally:
            self.parent.after(1000, self.poll)
