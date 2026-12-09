"""
游戏自动化 - 主入口
用法:
  开发调试: python main.py
  打包后:   双击 game-automation.exe
"""
import sys
import time
import yaml

from core.vision import Vision
from core.actions import Actions
from core.device import verify_and_load
from core.launcher import GameLauncher
from core.paths import resource_path
from tasks.daily import LoginTask, RoleSwitchTask, DailyTask


def load_config(path=None):
    # 打包后从 exe 同目录读配置；源码运行时从项目根目录读
    path = path or resource_path("config.yaml")
    with open(path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def run_account(vision, actions, config, account):
    """跑完一个账号下的所有角色"""
    print(f"\n{'='*50}")
    print(f"开始处理账号: {account['username']}")
    print(f"{'='*50}")

    # 1. 登录
    login = LoginTask(vision, actions, config, account)
    if login.run() != "success":
        print(f"账号 {account['username']} 登录失败，跳过")
        return

    # 2. 后续任务（角色切换 / 日常）暂不启用：
    #    当前阶段只开发登录流程，LoginTask 已默认选中第一个角色进入游戏。
    if config.get("game", {}).get("only_login", True):
        print("[阶段说明] 当前只开发登录流程，已默认选择第一个角色进入游戏；跳过角色切换与日常任务。")
        return

    for role in account["roles"]:
        print(f"\n--- 角色: {role} ---")
        switch = RoleSwitchTask(vision, actions, config, role)
        if switch.run() == "success":
            daily = DailyTask(vision, actions, config)
            daily.run()
        time.sleep(2)


def main():
    print("=" * 50)
    print("  游戏自动化工具 v0.1 (PoC)")
    print("=" * 50)

    config = load_config()

    # 启动校验：本设备是否绑定了账号（不通过直接终止）
    account = verify_and_load()

    vision = Vision(config)
    actions = Actions(config)

    # 启动游戏并等待登录界面就绪（失败则终止，不带着错误状态往下跑）
    # 传入当前账号：过场中的「选择大区/选择小区」步骤会读它的 region/sub_area 字段
    print("\n[步骤] 启动游戏客户端…")
    ok, result = GameLauncher(config, vision, actions, account).start()
    if not ok:
        print(f"[终止] 游戏启动失败（{result}），请检查 exe 路径 / UAC 授权 / 启动器文字")
        sys.exit(1)

    mode = config.get("run_mode", "serial")
    print(f"运行模式: {mode}")

    # 只跑本机 License 绑定的账号，不再遍历 config 里的账号列表
    run_account(vision, actions, config, account)

    print("\n本机账号处理完毕。")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\n用户中断。鼠标移到屏幕左上角可紧急停止。")
