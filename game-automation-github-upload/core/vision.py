"""
视觉识别模块：图像模板匹配 + OCR 文字识别
"""
import os
import cv2
import numpy as np
import mss
from PIL import Image


class Vision:
    def __init__(self, config):
        self.threshold = config["global"]["match_threshold"]
        self.templates = config["templates"]
        self.ocr = None  # OCR 按需加载，避免启动太慢
        # 分辨率：优先自动探测真实屏幕，配置值仅作兜底
        # 这样换显示器/缩放比例也不会因写死尺寸而截错区域
        self.width, self.height = self._detect_screen(config)

    def _detect_screen(self, config):
        """运行时探测主屏分辨率，失败则回退到配置值"""
        try:
            with mss.mss() as sct:
                mon = sct.monitors[1]  # 1 = 主显示器
                w, h = mon["width"], mon["height"]
                print(f"[视觉] 自动探测屏幕分辨率 = {w}x{h}")
                return w, h
        except Exception as e:
            w = config["global"].get("screen_width", 1920)
            h = config["global"].get("screen_height", 1080)
            print(f"[视觉] 分辨率探测失败({e})，回退配置 {w}x{h}")
            return w, h

    def screenshot(self, path=None):
        """截取全屏，返回 OpenCV 图像（BGR）"""
        with mss.mss() as sct:
            mon = sct.monitors[1]
            monitor = {"top": mon["top"], "left": mon["left"],
                       "width": self.width, "height": self.height}
            img = np.array(sct.grab(monitor))
        img = cv2.cvtColor(img, cv2.COLOR_BGRA2BGR)
        if path:
            cv2.imwrite(path, img)
        return img

    def find_template(self, template_name, screen=None):
        """
        模板匹配：找到返回中心点 (x, y)，找不到返回 None
        template_name 对应 config.yaml 里 templates 下的 key
        """
        if screen is None:
            screen = self.screenshot()
        tpl_path = self.templates.get(template_name)
        if not tpl_path or not os.path.exists(tpl_path):
            print(f"[警告] 模板文件不存在: {template_name} -> {tpl_path}")
            return None

        tpl = cv2.imread(tpl_path)
        if tpl is None:
            return None

        result = cv2.matchTemplate(screen, tpl, cv2.TM_CCOEFF_NORMED)
        min_val, max_val, min_loc, max_loc = cv2.minMaxLoc(result)

        if max_val >= self.threshold:
            h, w = tpl.shape[:2]
            center_x = max_loc[0] + w // 2
            center_y = max_loc[1] + h // 2
            print(f"[识别] {template_name} 命中 置信度={max_val:.3f} 坐标=({center_x},{center_y})")
            return (center_x, center_y)
        else:
            print(f"[识别] {template_name} 未命中 最高置信度={max_val:.3f} 阈值={self.threshold}")
            return None

    def wait_for_template(self, template_name, timeout=30, interval=0.5):
        """轮询等待某个模板出现，超时返回 None"""
        import time
        start = time.time()
        while time.time() - start < timeout:
            pos = self.find_template(template_name)
            if pos:
                return pos
            time.sleep(interval)
        print(f"[超时] 等待 {template_name} 超过 {timeout} 秒")
        return None

    def _ensure_ocr(self):
        """按需加载 PaddleOCR（首次较慢，之后复用）"""
        if self.ocr is None:
            from paddleocr import PaddleOCR
            self.ocr = PaddleOCR(use_angle_cls=True, lang="ch", show_log=False)
        return self.ocr

    def _ocr_lines(self, screen=None):
        """返回 [(文字, 中心x, 中心y), ...]"""
        self._ensure_ocr()
        if screen is None:
            screen = self.screenshot()
        result = self.ocr.ocr(screen, cls=True)
        lines = []
        if result and result[0]:
            for line in result[0]:
                text = line[1][0]
                box = line[0]
                cx = int(sum(p[0] for p in box) / 4)
                cy = int(sum(p[1] for p in box) / 4)
                lines.append((text, cx, cy))
        return lines

    @staticmethod
    def _norm_text(s):
        """归一化 OCR 文字：去所有空白（游戏按钮常写成"下 一 步"）"""
        import re
        return re.sub(r"\s+", "", str(s or ""))

    def ocr_contains(self, target_text):
        """OCR 找文字（忽略空格差异），返回中心坐标 (x,y)，找不到返回 None"""
        target = self._norm_text(target_text)
        for text, cx, cy in self._ocr_lines():
            if target in self._norm_text(text):
                print(f"[OCR] 命中文字 '{text}' 坐标=({cx},{cy})")
                return (cx, cy)
        return None

    def ocr_wait(self, target_text, timeout=30, interval=1.0):
        """
        轮询等待某个文字出现（分辨率无关，适合加载/更新完成判定）。
        返回命中坐标 (x,y)，超时返回 None。
        """
        import time
        print(f"[OCR] 等待文字 '{target_text}'（最多 {timeout} 秒）…")
        start = time.time()
        while time.time() - start < timeout:
            pos = self.ocr_contains(target_text)
            if pos:
                return pos
            time.sleep(interval)
        print(f"[OCR] 超时：{timeout} 秒内未出现 '{target_text}'")
        return None

    def ocr_click(self, target_text, actions=None, timeout=30):
        """等待文字出现并点击其中心。返回是否成功"""
        pos = self.ocr_wait(target_text, timeout)
        if not pos:
            return False
        if actions:
            actions.click(pos)
        return True
