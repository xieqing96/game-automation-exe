"""
日常任务示例：演示完整流程
实际任务逻辑按你的游戏流程改这里
"""
from core.task import BaseTask, TaskResult
import re
import time


class LoginTask(BaseTask):
    """
    游戏登录：输入账号 → 按序号选后缀 → 输入密码 → 点进入游戏

    输入框位置不写死坐标：用界面上的「输入账号 / 输入密码 / 选择账号后缀」三个
    OCR 标签反推（标签下方即输入框）。两个账号标签的纵向距离还能推算窗口缩放比例，
    因此换分辨率也能用。OCR 找不到标签时才回退到 config 里的绝对坐标。
    """

    def __init__(self, vision, actions, config, account):
        super().__init__(f"登录-{account['username']}", vision, actions, config)
        self.account = account
        self.cfg = (config.get("game", {}).get("login", {}))

    def _parse_suffix_index(self):
        """后缀字段现在是序号：1/2/3...（兼容 '第2个' 写法）"""
        raw = self.account.get("suffix", "")
        m = re.search(r"(\d+)", str(raw or ""))
        if not m:
            self.logger.error(f"后缀字段必须是序号（如 1/2/3），当前值: {raw!r}")
            return None
        idx = int(m.group(1))
        if idx < 1:
            self.logger.error(f"后缀序号从 1 开始，当前值: {idx}")
            return None
        return idx

    def _locate_inputs(self):
        """返回 (账号输入框, 密码输入框, 后缀下拉框, 缩放比例)"""
        ref_gap = float(self.cfg.get("ref_label_gap", 45))       # 参考截图(1026x800)两标签间距
        acc_off = float(self.cfg.get("account_input_offset", 19))
        pwd_off = float(self.cfg.get("password_input_offset", 22))
        sfx_off = float(self.cfg.get("suffix_dropdown_offset", 20))

        acc_label = self.vision.ocr_contains("输入账号")
        pwd_label = self.vision.ocr_contains("输入密码")
        sfx_label = self.vision.ocr_contains("选择账号后缀")

        scale = 1.0
        if acc_label and pwd_label:
            gap = pwd_label[1] - acc_label[1]
            if 10 < gap < 300:
                scale = gap / ref_gap
                self.logger.info(f"检测到界面缩放比例 ≈ {scale:.2f}")

        def pos_or(label, offset_y, cfg_key):
            if label:
                return (label[0], label[1] + offset_y * scale)
            fallback = self.cfg.get(cfg_key)
            if fallback and len(fallback) == 2:
                self.logger.warning(f"未识别到标签，使用配置坐标 {cfg_key}={fallback}")
                return tuple(fallback)
            return None

        return (
            pos_or(acc_label, acc_off, "account_input"),
            pos_or(pwd_label, pwd_off, "password_input"),
            pos_or(sfx_label, sfx_off, "suffix_dropdown"),
            scale,
        )

    def _fill_input(self, pos, value, label):
        """点击输入框 → 全选清空 → 输入（逐字符失败则粘贴兜底）"""
        self.actions.click(pos)
        self.actions.hotkey("ctrl", "a")
        self.actions.press("delete")
        mode = str(self.cfg.get("input_mode", "type")).lower()
        if mode == "paste":
            self.actions.paste_text(value)
        else:
            self.actions.type_text(value, interval=float(self.cfg.get("type_interval", 0.01)))
        time.sleep(float(self.cfg.get("after_input_wait", 0.3)))
        self.logger.info(f"{label}已输入")

    def _suffix_options(self, dropdown_pos, scale):
        """下拉展开后，OCR 找候选后缀（含 @ 或点号的域名文字），按纵向顺序返回"""
        opts = []
        for text, cx, cy in self.vision._ocr_lines():
            norm = self.vision._norm_text(text)
            if not norm or ("@" not in norm and "." not in norm):
                continue
            if cy <= dropdown_pos[1] + 4 * scale:   # 排除当前显示值
                continue
            if abs(cx - dropdown_pos[0]) > 260 * scale:  # 排除页面其他文字
                continue
            opts.append((cy, cx, text))
        opts.sort()
        # y 很接近的视为同一行，去重
        result, last_y = [], None
        for cy, cx, text in opts:
            if last_y is not None and abs(cy - last_y) < 8 * scale:
                continue
            result.append((cx, cy, text))
            last_y = cy
        return result

    def _select_suffix(self, dropdown_pos, idx, scale):
        """按序号选择后缀：优先 OCR 点击第 N 项，失败则用键盘 Home + Down + Enter"""
        self.actions.click(dropdown_pos)
        time.sleep(float(self.cfg.get("dropdown_wait", 0.6)))

        if str(self.cfg.get("suffix_mode", "auto")).lower() != "keyboard":
            opts = self._suffix_options(dropdown_pos, scale)
            self.logger.info(f"后缀下拉候选 {len(opts)} 项: {[o[2] for o in opts]}")
            if len(opts) >= idx:
                cx, cy, text = opts[idx - 1]
                self.actions.click((cx, cy))
                time.sleep(float(self.cfg.get("after_input_wait", 0.3)))
                self.logger.info(f"已选择第 {idx} 个后缀: {text}")
                return True

        # 键盘兜底：Home 回到第一项，向下 idx-1 次，回车选中
        self.actions.press("home")
        if idx > 1:
            self.actions.press("down", presses=idx - 1, interval=0.12)
        self.actions.press("enter")
        time.sleep(float(self.cfg.get("after_input_wait", 0.3)))
        self.logger.info(f"已用键盘选择第 {idx} 个后缀")
        return True

    def _role_page_scale(self, enter_pos):
        """用『进入游戏』与『创建角色』按钮间距推算角色页缩放比例"""
        role_cfg = self.cfg.get("role", {})
        ref_gap = float(role_cfg.get("button_gap_ref", 55))
        create_pos = self.vision.ocr_contains("创建角色")
        if create_pos and enter_pos:
            gap = create_pos[1] - enter_pos[1]
            if 10 < gap < 300:
                return gap / ref_gap
        return 1.0

    def _select_first_role(self, enter_pos, scale):
        """默认选择第一个角色：优先按账号角色1名称 OCR 匹配，失败则点第一张卡片固定位置"""
        role_cfg = self.cfg.get("role", {})
        roles = self.account.get("roles") or []
        if role_cfg.get("prefer_role_name", True) and roles:
            name = str(roles[0])
            pos = self.vision.ocr_wait(name, float(role_cfg.get("name_timeout", 3)))
            if pos:
                self.actions.click(pos)
                self.logger.info(f"已按角色名选中第一个角色: {name}")
                return True
            self.logger.warning(f"未识别到角色名 '{name}'，改用卡片位置")

        fallback = role_cfg.get("first_role")
        if fallback and len(fallback) == 2:
            pos = tuple(fallback)
        elif enter_pos:
            pos = (enter_pos[0], enter_pos[1] + float(role_cfg.get("first_role_offset_y", -277)) * scale)
        else:
            self.logger.error("无法定位第一个角色卡片")
            return False
        self.actions.click(pos)
        self.logger.info(f"已点选第一个角色卡片 @ {pos}")
        return True

    def run_task(self):
        ready_text = self.cfg.get("ready_text", "输入后缀登录")
        if not self.vision.ocr_wait(ready_text, float(self.cfg.get("login_timeout", 60))):
            self.logger.error(f"未等到登录界面文字 '{ready_text}'")
            return TaskResult.FAILED

        idx = self._parse_suffix_index()
        if idx is None:
            return TaskResult.FAILED

        acc_pos, pwd_pos, sfx_pos, scale = self._locate_inputs()
        if not acc_pos or not pwd_pos or not sfx_pos:
            self.logger.error("无法定位输入框/下拉框：请检查 OCR 标签或配置坐标")
            return TaskResult.FAILED
        self.logger.info(f"输入框位置 账号={acc_pos} 密码={pwd_pos} 后缀={sfx_pos}")

        # 1) 账号
        self._fill_input(acc_pos, self.account["username"], "账号")
        # 2) 后缀（序号）
        self._select_suffix(sfx_pos, idx, scale)
        # 3) 密码
        self._fill_input(pwd_pos, self.account["password"], "密码")

        # 4) 进入游戏
        enter_text = self.cfg.get("enter_text", "进入游戏")
        enter_pos = self.vision.ocr_wait(enter_text, float(self.cfg.get("enter_timeout", 20)))
        if not enter_pos:
            self.logger.error(f"未找到 '{enter_text}' 按钮")
            return TaskResult.FAILED
        self.actions.click(enter_pos)

        # 5) 角色选择页：等页面出现 → 默认选第一个角色 → 再点进入游戏
        after_text = self.cfg.get("after_login_text", "")
        if after_text and not self.vision.ocr_wait(after_text, float(self.cfg.get("after_login_timeout", 60))):
            self.logger.error(f"点击登录成功，但未识别到角色选择页 '{after_text}'")
            return TaskResult.FAILED

        role_cfg = self.cfg.get("role", {})
        role_enter_text = role_cfg.get("enter_text", "进入游戏")
        role_enter_pos = self.vision.ocr_wait(role_enter_text, float(role_cfg.get("enter_timeout", 20)))
        if not role_enter_pos:
            self.logger.error(f"角色选择页未找到 '{role_enter_text}' 按钮")
            return TaskResult.FAILED
        if not self._select_first_role(role_enter_pos, self._role_page_scale(role_enter_pos)):
            return TaskResult.FAILED
        time.sleep(float(role_cfg.get("after_select_wait", 0.5)))

        # 选中后再点一次进入游戏 = 真正登录成功
        role_enter_pos = self.vision.ocr_wait(role_enter_text, float(role_cfg.get("enter_timeout", 20)))
        if not role_enter_pos:
            self.logger.error("选中角色后未找到进入游戏按钮")
            return TaskResult.FAILED
        self.actions.click(role_enter_pos)

        time.sleep(float(self.cfg.get("after_login_wait", 5)))
        self.logger.info("已选择第一个角色并进入游戏")
        return TaskResult.SUCCESS


class RoleSwitchTask(BaseTask):
    """切换到指定角色"""

    def __init__(self, vision, actions, config, role_name):
        super().__init__(f"切换角色-{role_name}", vision, actions, config)
        self.role_name = role_name

    def run_task(self):
        if not self.vision.wait_for_template("role_select", timeout=30):
            return TaskResult.FAILED
        # 实际逻辑：OCR 识别角色名 → 点击对应角色 → 点进入游戏
        pos = self.vision.ocr_contains(self.role_name)
        if not pos:
            self.logger.warning(f"未识别到角色名: {self.role_name}")
            return TaskResult.SKIPPED
        self.actions.click(pos)
        time.sleep(3)
        return TaskResult.SUCCESS


class DailyTask(BaseTask):
    """日常任务：循环执行若干步骤"""

    def __init__(self, vision, actions, config):
        super().__init__("日常任务", vision, actions, config)

    def run_task(self):
        if not self.actions.click_template(self.vision, "daily_button"):
            return TaskResult.FAILED

        # OCR 找到"领取奖励"并点击
        pos = self.vision.ocr_contains("领取奖励")
        if pos:
            self.actions.click(pos)
            self.logger.info("已领取奖励")

        return TaskResult.SUCCESS
