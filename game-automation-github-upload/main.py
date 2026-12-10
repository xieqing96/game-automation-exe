"""
游戏自动化 - 主入口（带实时日志窗口）

双击 game-automation.exe 后会弹出「实时运行日志」窗口：
  - 所有 print 输出实时显示在窗口里（线程安全），同时写入 exe 同目录的 run.log
  - 自动化流程在后台线程执行，窗口可持续刷新、可滚动查看
  - 过场失败时自动打印当前屏幕 OCR 识别到的全部文字，便于定位"没点开始"等问题

用法:
  开发调试: python main.py
  打包后:   双击 game-automation.exe
"""
import os
import sys
import queue
import threading
import traceback
from datetime import datetime


# ============================================================
# 实时日志窗口（只依赖标准库，确保最先可用；tkinter 缺失时自动降级到控制台）
# ============================================================
class LogHub:
    def __init__(self, log_file):
        self.q = queue.Queue()
        self.log_file = log_file
        self._file_lock = threading.Lock()
        self.root = None
        self.text = None
        self.gui_ok = False
        self._orig_stdout = sys.stdout

    def write(self, msg):
        s = str(msg)
        if not s.strip():
            return
        ts = datetime.now().strftime("%H:%M:%S")
        for seg in s.rstrip("\n").split("\n"):
            if seg.strip():
                line = f"[{ts}] {seg}"
                self.q.put(line)
                self._to_file(line)

    def _to_file(self, line):
        try:
            with self._file_lock:
                with open(self.log_file, "a", encoding="utf-8") as f:
                    f.write(line + "\n")
        except Exception:
            pass

    def flush(self):
        pass


class _LogStream:
    """替换 sys.stdout/stderr：攒够一行再送进 LogHub，避免 print 被拆碎"""
    def __init__(self, hub):
        self.hub = hub
        self.buf = ""

    def write(self, s):
        self.buf += str(s)
        while "\n" in self.buf:
            line, self.buf = self.buf.split("\n", 1)
            if line.strip():
                self.hub.write(line)

    def flush(self):
        if self.buf.strip():
            self.hub.write(self.buf)
            self.buf = ""

    def isatty(self):
        return False


HUB = LogHub(os.path.join(
    os.path.dirname(os.path.abspath(sys.executable)) if getattr(sys, "frozen", False)
    else os.path.dirname(os.path.abspath(__file__)),
    "run.log",
))


def _build_gui(hub):
    """构建 tkinter 日志窗口；失败返回 False（降级控制台）"""
    try:
        import tkinter as tk
        from tkinter import scrolledtext, ttk

        root = tk.Tk()
        root.title("游戏自动化 - 实时运行日志")
        root.geometry("940x640")
        root.minsize(700, 420)

        header = tk.Label(
            root,
            text="实时运行日志（日志同时保存在同目录 run.log）",
            anchor="w", font=("Microsoft YaHei", 10, "bold"), fg="#1a5fb4",
        )
        header.pack(fill="x", padx=10, pady=(10, 4))

        text = scrolledtext.ScrolledText(root, wrap=tk.WORD, font=("Consolas", 10))
        text.pack(fill=tk.BOTH, expand=True, padx=10, pady=4)
        text.configure(state="disabled")

        bar = tk.Frame(root)
        bar.pack(fill="x", padx=10, pady=(4, 10))

        def clear():
            text.configure(state="normal")
            text.delete("1.0", tk.END)
            text.configure(state="disabled")

        def toggle_top():
            cur = root.attributes("-topmost")
            root.attributes("-topmost", not cur)
            top_btn.config(text="取消置顶" if not cur else "窗口置顶")

        def on_close():
            root.quit()
            root.destroy()
            os._exit(0)

        ttk.Button(bar, text="清空日志", command=clear).pack(side="left", padx=4)
        top_btn = ttk.Button(bar, text="窗口置顶", command=toggle_top)
        top_btn.pack(side="left", padx=4)
        ttk.Button(bar, text="退出程序", command=on_close).pack(side="right", padx=4)
        tk.Label(bar, text="鼠标移到屏幕左上角可紧急停止", fg="#999").pack(side="right", padx=8)

        hub.root, hub.text, hub.gui_ok = root, text, True

        def poll():
            try:
                for _ in range(300):
                    line = hub.q.get_nowait()
                    text.configure(state="normal")
                    text.insert(tk.END, line + "\n")
                    text.see(tk.END)
                    text.configure(state="disabled")
            except queue.Empty:
                pass
            root.after(150, poll)

        root.after(100, poll)
        return True
    except Exception as e:
        try:
            hub._orig_stdout.write(f"[提示] 日志窗口不可用（{e}），改为控制台输出\n")
        except Exception:
            pass
        return False


def _run_with_window(hub, worker):
    """GUI 模式：worker 放后台线程，主线程跑 tkinter 主循环"""
    def _worker():
        try:
            worker()
        except SystemExit:
            pass
        except Exception:
            print("\n[致命错误] 程序异常：\n" + traceback.format_exc())
        finally:
            print("\n=== 流程结束，窗口保持打开，可滚动查看日志 ===")

    threading.Thread(target=_worker, daemon=True).start()
    hub.root.mainloop()


# ============================================================
# 业务逻辑
# ============================================================
def _dump_ocr_screen(vision, tag):
    """诊断：打印当前屏幕 OCR 识别到的全部文字"""
    print(f"[诊断-{tag}] 当前屏幕 OCR 识别结果：", flush=True)
    try:
        lines = vision._ocr_lines()
        if not lines:
            print("  （未识别到任何文字）", flush=True)
        for text, x, y in lines[:60]:
            print(f"    {text!r} @ ({x},{y})", flush=True)
    except Exception as e:
        print(f"  OCR 诊断失败: {e}", flush=True)
        print(traceback.format_exc(), flush=True)


def load_config(path=None):
    from core.paths import resource_path
    import yaml
    path = path or resource_path("config.yaml")
    print(f"[配置] 读取 {path}", flush=True)
    with open(path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def run_account(vision, actions, config, account):
    from tasks.daily import LoginTask, RoleSwitchTask, DailyTask
    import time
    print(f"\n{'='*46}", flush=True)
    print(f"开始处理账号: {account.get('username')}", flush=True)
    print(f"{'='*46}", flush=True)

    login = LoginTask(vision, actions, config, account)
    if login.run() != "success":
        print(f"账号 {account.get('username')} 登录失败，跳过", flush=True)
        return
    print("登录成功", flush=True)

    if config.get("game", {}).get("only_login", True):
        print("[阶段说明] 当前只开发登录流程，已默认选第一个角色进入游戏；跳过后续任务。", flush=True)
        return

    for role in account.get("roles", []):
        print(f"\n--- 角色: {role} ---", flush=True)
        switch = RoleSwitchTask(vision, actions, config, role)
        if switch.run() == "success":
            DailyTask(vision, actions, config).run()
        time.sleep(2)


def main_business():
    from core.vision import Vision
    from core.actions import Actions
    from core.device import verify_and_load
    from core.launcher import GameLauncher

    print("=" * 46, flush=True)
    print("  游戏自动化工具 v0.1 (带实时日志)", flush=True)
    print("=" * 46, flush=True)

    print("[步骤 1/5] 加载配置…", flush=True)
    config = load_config()
    print("[步骤 2/5] 云端领号校验…", flush=True)
    account = verify_and_load()
    if not account:
        print("[终止] 未领取到账号，无法继续", flush=True)
        return
    print(f"[领号成功] 账号={account.get('username')} 大区={account.get('region')} 小区={account.get('sub_area')}", flush=True)

    print("[步骤 3/5] 初始化视觉/操作模块（首次加载 OCR 可能需 10-30 秒）…", flush=True)
    vision = Vision(config)
    actions = Actions(config)
    print("[初始化完成]", flush=True)

    print("[步骤 4/5] 启动游戏并走过场…", flush=True)
    launcher = GameLauncher(config, vision, actions, account)
    ok, result = launcher.start()
    if not ok:
        print(f"[终止] 游戏启动/过场失败：{result}", flush=True)
        _dump_ocr_screen(vision, "过场失败")
        return

    print("[步骤 5/5] 执行登录…", flush=True)
    run_account(vision, actions, config, account)
    print("\n本机账号处理完毕。", flush=True)


if __name__ == "__main__":
    _build_gui(HUB)
    sys.stdout = _LogStream(HUB)
    sys.stderr = _LogStream(HUB)

    if HUB.gui_ok:
        _run_with_window(HUB, main_business)
    else:
        try:
            main_business()
        except SystemExit:
            pass
        except Exception:
            print("[致命错误]\n" + traceback.format_exc())
        try:
            input("按回车退出…")
        except Exception:
            pass
