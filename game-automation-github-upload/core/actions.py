"""
操作执行模块：鼠标键盘模拟 + 失败重试
"""
import time
import random
import pyautogui

pyautogui.FAILSAFE = True   # 鼠标移到左上角可紧急停止
pyautogui.PAUSE = 0.1


class Actions:
    def __init__(self, config):
        self.delay = config["global"]["action_delay"]
        self.retry = config["global"]["retry_times"]

    def click(self, pos, offset=True):
        """点击坐标，offset=True 时加微小随机偏移，模拟真人"""
        x, y = pos
        if offset:
            x += random.randint(-3, 3)
            y += random.randint(-3, 3)
        pyautogui.click(x, y)
        time.sleep(self.delay)
        print(f"[操作] 点击 ({x},{y})")

    def double_click(self, pos):
        x, y = pos
        pyautogui.doubleClick(x, y, interval=0.1)
        time.sleep(self.delay)
        print(f"[操作] 双击 ({x},{y})")

    def type_text(self, text, interval=0.01):
        """逐字符输入文字（账号/密码，ASCII）"""
        pyautogui.write(str(text), interval=interval)
        time.sleep(self.delay)
        print(f"[操作] 输入文本: {'*' * len(str(text))}")
        return True

    def paste_text(self, text):
        """剪贴板粘贴输入：部分游戏输入框不接受逐字符按键时可兜底"""
        s = str(text)
        ok = False
        try:
            import pyperclip
            pyperclip.copy(s)
            ok = True
        except Exception:
            pass
        if not ok:
            try:
                import tkinter as tk
                root = tk.Tk()
                root.withdraw()
                root.clipboard_clear()
                root.clipboard_append(s)
                root.update()
                root.destroy()
                ok = True
            except Exception as e:
                print(f"[警告] 剪贴板不可用: {e}")
                return False
        pyautogui.hotkey("ctrl", "v")
        time.sleep(self.delay)
        print(f"[操作] 粘贴文本: {'*' * len(s)}")
        return True

    def press(self, key, presses=1, interval=0.1):
        """按指定键 N 次（用于下拉框键盘选择）"""
        pyautogui.press(key, presses=max(1, int(presses)), interval=interval)
        time.sleep(self.delay)
        print(f"[操作] 按键 {key} x{presses}")
        return True

    def hotkey(self, *keys):
        """组合键，如 ctrl+a 全选、ctrl+v 粘贴"""
        pyautogui.hotkey(*keys)
        time.sleep(self.delay)
        print(f"[操作] 组合键 {'+'.join(keys)}")
        return True

    def click_template(self, vision, template_name):
        """识别模板并点击，带重试"""
        for i in range(self.retry):
            pos = vision.find_template(template_name)
            if pos:
                self.click(pos)
                return True
            print(f"[重试] {template_name} 第 {i+1}/{self.retry} 次")
            time.sleep(0.5)
        print(f"[失败] {template_name} 点击失败，已达重试上限")
        return False
