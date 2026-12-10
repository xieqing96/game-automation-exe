"""
游戏启动模块
负责：拉起游戏客户端 → 走过场页（启动器/公告/选区服…）→ 到达登录界面 → 交棒登录任务

关键设计：
1. 直接启动真实 exe（不是桌面快捷方式），cwd 设为 exe 所在目录
2. 过场页用「配置驱动的步骤链」：
   - 普通步骤 = 等某文字出现(可选) + 点某按钮 + 校验按钮消失
   - select_region / select_sub_area = 按当前账号的大区/小区字段 OCR 匹配按钮 → 点选 → 确认
   新增同类页面只需在 config.yaml 加一条 intro_steps，不用改本文件。
3. 所有识别走 OCR 文字（忽略空格差异），分辨率无关，不依赖固定坐标/模板图。
4. 管理员权限：若启动卡在 UAC 授权框，支持快捷方式兜底。
"""
import os
import time
import subprocess


class GameLauncher:
    def __init__(self, config, vision=None, actions=None, account=None):
        game = config.get("game", {})
        self.exe_path = game.get("exe_path", "")
        self.working_dir = game.get("working_dir", "")
        self.args = game.get("args", [])
        self.shortcut = game.get("shortcut", "")
        self.vision = vision
        self.actions = actions
        self.account = account or {}  # 当前设备绑定的账号，含 region / sub_area

        self.poll_interval = game.get("poll_interval", 2)        # 轮询间隔秒
        self.after_click_wait = game.get("after_click_wait", 2)  # 点击后确认等待秒
        self.intro_timeout = game.get("intro_timeout", 60)       # 单步骤超时秒

        # 过场步骤链：列表，每项 {name, wait_text, click_text, timeout, after_click_wait}
        self.intro_steps = game.get("intro_steps", [])

        # 最终登录界面锚点
        self.ready_template = game.get("ready_template", "login_button")
        self.ready_text = game.get("ready_text", "")
        self.ready_timeout = game.get("ready_timeout", 90)

    def _expand(self, p):
        """展开路径里的环境变量，如 %USERPROFILE%"""
        return os.path.expandvars(os.path.expanduser(p)) if p else p

    def detect_uac_hint(self):
        """静态判断是否可能需要管理员权限（启发式，以运行现象为准）"""
        if not self.exe_path:
            return False
        name = os.path.basename(self.exe_path).lower()
        return any(k in name for k in ("admin", "gm", "launcher"))

    def _popen(self, exe, cwd, args):
        """启动进程，返回 Popen 对象"""
        cmd = [exe] + [str(a) for a in (args or [])]
        return subprocess.Popen(
            cmd,
            cwd=cwd if cwd and os.path.isdir(cwd) else None,
            close_fds=True,
            shell=False,
        )

    @staticmethod
    def _page_changed(vision, step, page_type):
        """
        判断页面是否已翻过去：用「当前页独有文字消失」而不是两页共有的按钮文字。
        大区页独有：'大区列表' / '推荐服务器'
        小区页独有：'您选择的服务器是'
        """
        gone_texts = step.get("verify_gone_text") or (
            ["大区列表", "推荐服务器"] if page_type == "select_region"
            else ["您选择的服务器是"]
        )
        if isinstance(gone_texts, str):
            gone_texts = [gone_texts]
        for t in gone_texts:
            if t and vision.ocr_contains(t):
                return False
        appear_texts = step.get("verify_text") or (
            ["您选择的服务器是"] if page_type == "select_region" else []
        )
        if isinstance(appear_texts, str):
            appear_texts = [appear_texts]
        for t in appear_texts:
            if t and not vision.ocr_contains(t):
                return False
        return True

    def _run_select_step(self, step):
        """
        选择大区/小区步骤：
          1) 从当前账号取 region / sub_area 字段（去掉空格做匹配）
          2) OCR 扫描屏幕文字，优先「整段文字 == 目标名」的按钮，其次做包含匹配
          3) 单击选中 → 点「确认选择」
          4) 校验翻页：大区页独有文字消失 / 小区页独有文字消失
        注意：选中后目标大区名会出现在右侧"您目前选择的大区"，所以每个步骤最多点选一次，
              之后只做校验，避免误点右侧文字。
        """
        name = step.get("name", "选择")
        step_type = step.get("type", "")  # select_region / select_sub_area
        field = "region" if step_type == "select_region" else "sub_area"
        target = self.vision._norm_text(self.account.get(field, ""))
        timeout = step.get("timeout", self.intro_timeout)
        click_wait = step.get("after_click_wait", self.after_click_wait)
        confirm_text = step.get("confirm_text", "确认选择")
        wait_text = step.get("wait_text", "")

        if not target:
            print(f"[过场] {name}：账号信息缺少 {field} 字段，无法自动选择")
            return False
        print(f"[过场] {name}：目标 {field} = '{self.account.get(field)}'")

        # 1) 等待目标页标志文字（若配置）
        if wait_text and not self.vision.ocr_wait(wait_text, timeout):
            print(f"[过场] {name}：超时未出现页面标志 '{wait_text}'")
            return False

        start = time.time()
        clicked = False
        ocr_dumped = False
        while time.time() - start < timeout:
            if not clicked:
                lines = self.vision._ocr_lines()
                if not any(self.vision._norm_text(target) == self.vision._norm_text(t) or
                           (self.vision._norm_text(target) in self.vision._norm_text(t)) for t, _, _ in lines) \
                        and not ocr_dumped and time.time() - start > 8:
                    ocr_dumped = True
                    self._dump_screen_once(name + '(未找到目标)')
                candidates = []
                for text, cx, cy in lines:
                    norm = self.vision._norm_text(text)
                    if not norm:
                        continue
                    if norm == target:
                        candidates.append((0, cx, cy, text))  # 精确匹配优先
                    elif target in norm and len(norm) <= len(target) + 4:
                        # 容忍 OCR 多识别 1~2 个装饰字符
                        candidates.append((1, cx, cy, text))
                if candidates:
                    candidates.sort()
                    _, x, y, raw = candidates[0]
                    print(f"[过场] {name}：点选 '{raw}' @ ({x},{y})")
                    self.actions.click((x, y))
                    clicked = True

                    # 点确认（按钮两页都有，这里不拿它做翻页判据）
                    time.sleep(click_wait)
                    if self.vision.ocr_contains(confirm_text):
                        self.vision.ocr_click(confirm_text, self.actions, timeout=10)
                    else:
                        print(f"[过场] {name}：未发现确认按钮，可能已自动进入下一步")
                    time.sleep(click_wait)
            else:
                # 已点过：只校验页面是否切换，不再点目标文字（右侧也会显示同名大区）
                if self._page_changed(self.vision, step, step_type):
                    print(f"[过场] {name}：页面已切换，选择完成")
                    return True
            time.sleep(self.poll_interval)

        print(f"[过场] {name}：超时，未能完成选择")
        return False

    def _dump_screen_once(self, tag):
        """诊断：把当前屏幕 OCR 到的文字打到日志（只打一次，避免刷屏）"""
        print(f"[诊断-{tag}] 当前屏幕识别到的文字：", flush=True)
        try:
            lines = self.vision._ocr_lines()
            if not lines:
                print("    （未识别到任何文字，可能是黑屏/加载中/窗口未前置）", flush=True)
            for text, x, y in lines[:60]:
                print(f"    {text!r} @ ({x},{y})", flush=True)
        except Exception as e:
            print(f"    OCR 诊断失败: {e}", flush=True)

    def _run_step(self, step):
        """
        执行一个过场步骤：
          1) 若配置 wait_text：先等它出现（说明到了目标页）
          2) 轮询找 click_text 按钮 → 点击
          3) 校验按钮消失（= 翻页成功）；没消失就重试
        返回 True/False
        """
        name = step.get("name", "步骤")
        step_type = step.get("type", "")
        if step_type in ("select_region", "select_sub_area"):
            print(f"[过场] {name}：按账号 {step_type} 选择")
            return self._run_select_step(step)

        click_text = step.get("click_text", "")
        wait_text = step.get("wait_text", "")
        timeout = step.get("timeout", self.intro_timeout)
        click_wait = step.get("after_click_wait", self.after_click_wait)

        if not click_text:
            print(f"[过场] {name}：未配置 click_text，跳过")
            return True

        # 1) 等待目标页标志文字（可选）
        if wait_text:
            if not self.vision.ocr_wait(wait_text, timeout):
                print(f"[过场] {name}：超时未出现 '{wait_text}'")
                return False

        # 2)+3) 轮询点击 + 校验按钮消失
        print(f"[过场] {name}：轮询点击 '{click_text}'（最多 {timeout} 秒）…")
        start = time.time()
        attempt = 0
        ocr_dumped = False
        while time.time() - start < timeout:
            pos = self.vision.ocr_contains(click_text)
            if not pos and not ocr_dumped and time.time() - start > 8:
                # 首次 8 秒还没识别到：打印整屏 OCR，方便日志定位"为什么没点"
                ocr_dumped = True
                self._dump_screen_once(name)
            if pos:
                attempt += 1
                print(f"[过场] {name}：第 {attempt} 次点击 '{click_text}' @ {pos}")
                self.actions.click(pos)
                time.sleep(click_wait)
                # 按钮消失 = 页面已切换 = 该步骤成功
                if not self.vision.ocr_contains(click_text):
                    print(f"[过场] {name}：按钮消失，翻页成功")
                    return True
                print(f"[过场] {name}：按钮仍在（可能灰着/未响应），重试…")
            else:
                # 按钮不在：若之前点过且成功让它消失，也算成功
                if attempt > 0:
                    print(f"[过场] {name}：按钮已消失，判定成功")
                    return True
            time.sleep(self.poll_interval)

        print(f"[过场] {name}：超时，未能翻过此页")
        return False

    def _run_intro_steps(self):
        """依次执行所有过场步骤"""
        if not self.vision:
            print("[启动] 未接入视觉模块，跳过过场步骤，固定等待 15 秒")
            time.sleep(15)
            return True
        if not self.actions:
            print("[启动] 错误：需要 Actions 模块才能点击过场按钮")
            return False
        if not self.intro_steps:
            print("[启动] 未配置过场步骤，直接进入登录等待")
            return True

        for i, step in enumerate(self.intro_steps, 1):
            print(f"\n[过场] === 步骤 {i}/{len(self.intro_steps)}: {step.get('name','未命名')} ===")
            if not self._run_step(step):
                return False
        return True

    def _wait_login_ready(self):
        """过场结束后，等待游戏登录界面出现（文字优先，模板兜底）"""
        if not self.vision:
            return True
        if self.ready_text:
            return self.vision.ocr_wait(self.ready_text, self.ready_timeout) is not None
        # 没配 ready_text 且模板图还没采集时：选区服步骤已经校验过翻页，直接视为就绪，
        # 避免因为 templates/login_button.png 不存在而白等 ready_timeout 然后误判失败
        tpl_path = self.vision.templates.get(self.ready_template, "") if hasattr(self.vision, "templates") else ""
        if not tpl_path or not os.path.exists(tpl_path):
            print(f"[启动] 未配置 ready_text 且模板图不存在（{tpl_path}），跳过登录页二次等待")
            return True
        start = time.time()
        while time.time() - start < self.ready_timeout:
            if self.vision.find_template(self.ready_template):
                print("[启动] 登录界面已就绪")
                return True
            time.sleep(1)
        print(f"[启动] 超时：{self.ready_timeout} 秒内未识别到登录界面 '{self.ready_template}'")
        return False

    def select_server(self, region, sub_area):
        """
        独立于启动流程的选区服接口：在已进入区服选择页时调用。
        便于单独调试：python -c "from core.launcher import ...; ..."
        """
        self.account = {"region": region, "sub_area": sub_area}
        return (self._run_select_step({"name": "选择大区", "type": "select_region",
                                       "timeout": self.intro_timeout}) and
                self._run_select_step({"name": "选择小区", "type": "select_sub_area",
                                       "timeout": self.intro_timeout}))

    def start(self):
        """启动游戏 → 走过场 → 等登录界面。返回 (ok, proc_or_msg)"""
        exe = self._expand(self.exe_path)
        cwd = self._expand(self.working_dir) or (os.path.dirname(exe) if exe else "")

        if not exe or not os.path.isfile(exe):
            print(f"[启动] 错误：exe 不存在 -> {exe}")
            return False, "EXE_NOT_FOUND"
        print(f"[启动] 目标 exe: {exe}")
        print(f"[启动] 工作目录: {cwd}")
        if self.args:
            print(f"[启动] 启动参数: {self.args}")
        if self.detect_uac_hint():
            print("[启动] 提示：该程序名含提权关键词，若卡在授权框请改用快捷方式方案")

        # 主路径：直接启动 exe
        proc = None
        try:
            proc = self._popen(exe, cwd, self.args)
            print(f"[启动] 进程已拉起，PID={proc.pid}")
        except Exception as e:
            print(f"[启动] 直接启动失败: {e}")
            if self.shortcut and os.path.isfile(self._expand(self.shortcut)):
                print(f"[启动] 尝试快捷方式兜底: {self.shortcut}")
                try:
                    os.startfile(self._expand(self.shortcut))
                    proc = None
                except Exception as e2:
                    print(f"[启动] 快捷方式也失败: {e2}")
                    return False, "LAUNCH_FAILED"
            else:
                return False, "LAUNCH_FAILED"

        # 进程秒退告警（启动器拉子进程时会短暂退出）
        if proc is not None:
            time.sleep(2)
            rc = proc.poll()
            if rc is not None:
                print(f"[启动] 警告：主进程已退出（退出码 {rc}），可能启动器模式，继续过场流程…")

        # 过场步骤链
        if not self._run_intro_steps():
            return False, "INTRO_FAILED"
        # 登录界面就绪
        if not self._wait_login_ready():
            return False, "READY_TIMEOUT"

        return True, proc


def launch_from_config(config, vision=None, actions=None, account=None):
    """便捷入口：读配置启动游戏"""
    return GameLauncher(config, vision, actions, account).start()
