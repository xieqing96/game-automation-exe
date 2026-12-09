"""
路径解析：兼容源码运行与 PyInstaller 打包。

打包成 exe 后，config.yaml / 账号缓存 / License 都放在 exe 所在目录，
避免双击 exe 时工作目录不是 exe 目录导致读不到配置、写不了缓存。
"""
import os
import sys


def app_dir():
    """程序目录：打包后为 exe 所在目录，源码运行为项目根目录"""
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def resource_path(*parts):
    """返回程序目录下某个资源的绝对路径"""
    return os.path.join(app_dir(), *parts)
