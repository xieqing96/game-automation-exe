"""
设备绑定模块：硬件指纹 + 加密 License
实现「一台设备只登录对应账号」

原理：
1. 采集 CPU/主板/硬盘/MAC 硬件信息，哈希生成设备唯一ID
2. 管理员签发 License（含设备ID + 账号 + 角色 + HMAC签名）
3. 运行时校验设备ID匹配 + 签名未被篡改
"""
import hashlib
import hmac
import json
import os
import platform
import subprocess
import sys

from core.paths import resource_path

# 签名密钥：部署前改成你自己的随机字符串，且不要外泄
# 程序里只放校验用的密钥，签发工具单独保管
SECRET_KEY = b"CHANGE_ME_TO_YOUR_SECRET_KEY_2026"

LICENSE_FILE = None  # 运行时解析为 exe 同目录的 device.license


def _run(cmd):
    """执行系统命令并返回输出"""
    try:
        out = subprocess.check_output(
            cmd, shell=True, stderr=subprocess.DEVNULL,
            text=True, timeout=10
        )
        return out.strip()
    except Exception:
        return ""


def get_hardware_info():
    """采集硬件指纹原始信息（Windows）"""
    if platform.system() != "Windows":
        # 非 Windows 环境用 MAC 兜底，方便 Mac 上开发调试
        mac = _run("ifconfig en0 2>/dev/null | grep ether | awk '{print $2}'")
        return {"mac": mac or "dev-machine"}

    cpu = _run("wmic cpu get ProcessorId /value")
    board = _run("wmic baseboard get SerialNumber /value")
    disk = _run("wmic diskdrive get SerialNumber /value")
    mac = _run("getmac /fo csv /nh")

    def clean(s):
        return s.split("=")[-1].strip().strip('"').replace("\n", "").strip()

    return {
        "cpu": clean(cpu),
        "board": clean(board),
        "disk": clean(disk),
        "mac": mac.split(",")[0].strip().strip('"') if mac else "",
    }


def get_device_id():
    """生成设备唯一ID：硬件信息拼接后 SHA256，取前16位大写"""
    info = get_hardware_info()
    raw = "|".join(str(v) for v in info.values()).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:16].upper()


def _sign(device_id, username, roles):
    """生成 HMAC 签名"""
    msg = f"{device_id}|{username}|{','.join(roles)}".encode("utf-8")
    return hmac.new(SECRET_KEY, msg, hashlib.sha256).hexdigest()


def generate_license(username, password, roles, device_id=None, path=None):
    """
    签发 License（管理员用）
    device_id 为空时用当前机器指纹，方便在目标设备上直接生成
    """
    path = path or resource_path("device.license")
    did = device_id or get_device_id()
    data = {
        "device_id": did,
        "username": username,
        "password": password,
        "roles": roles,
    }
    data["signature"] = _sign(did, username, roles)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    print(f"[签发] License 已生成: {path}")
    print(f"       设备ID={did} 账号={username} 角色={roles}")
    return data


def verify_and_load(path=None):
    """
    运行时校验（主程序启动调用）——云端优先，本地兜底：
      1. 联网向云端领取账号（已绑定复用/未绑定按顺序分配）
      2. 云端不可达 → 读本地缓存（仍校验设备ID）
      3. 无缓存 → 读本地 License（旧方案兜底）
    返回账号配置字典；全部失败则终止程序
    """
    from core.cloud_account import (
        claim_account, save_cache, load_cache, verify_cached_device
    )

    device_id = get_device_id()
    print(f"[设备] 硬件指纹 ID = {device_id}")

    # —— 路径1：云端领取（主路径）——
    ok, data = claim_account(device_id, platform.node())
    if ok:
        print(f"[云端] {data['message']} → 账号 {data['username']}")
        save_cache({**data})  # data 已含 device_id
        return {
            "username": data["username"],
            "password": data["password"],
            "suffix": data.get("suffix", ""),
            "region": data.get("region", ""),
            "sub_area": data.get("sub_area", ""),
            "roles": data["roles"],
            "role_ids": data.get("role_ids", []),
        }
    else:
        print(f"[云端] 领取失败（{data.get('code')}）: {data.get('message')}")
        # 业务拒绝（账号池空/账号停用）必须停，不能靠缓存绕过后台管控
        if data.get("code") in ("NO_AVAILABLE", "ACCOUNT_INVALID", "ACCESS_DENIED"):
            print("[拒绝] 云端明确拒绝（账号池空/账号停用/设备吊销），不降级缓存")
            sys.exit(1)

    # —— 路径2：本地缓存兜底（仅网络类故障，仍校验设备ID）——
    cache = load_cache()
    if verify_cached_device(cache, device_id):
        print(f"[缓存] 云端不可用，使用离线缓存账号 {cache['username']}")
        return {
            "username": cache["username"],
            "password": cache["password"],
            "suffix": cache.get("suffix", ""),
            "region": cache.get("region", ""),
            "sub_area": cache.get("sub_area", ""),
            "roles": cache.get("roles", []),
            "role_ids": cache.get("role_ids", []),
        }

    # —— 路径3：本地 License 兜底（兼容旧部署）——
    path = path or resource_path("device.license")
    if not os.path.exists(path):
        print(f"[拒绝] 云端不可用，且无缓存、无绑定文件 {path}，本设备未授权运行")
        sys.exit(1)

    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception as e:
        print(f"[拒绝] License 文件损坏: {e}")
        sys.exit(1)

    current_id = get_device_id()
    license_id = data.get("device_id", "")

    # 校验一：设备ID必须匹配
    if current_id != license_id:
        print(f"[拒绝] 设备不匹配！本机={current_id} 授权={license_id}")
        sys.exit(1)

    # 校验二：签名必须有效（防止手改账号/角色）
    expected_sig = _sign(license_id, data.get("username", ""), data.get("roles", []))
    if not hmac.compare_digest(expected_sig, data.get("signature", "")):
        print("[拒绝] 签名校验失败，License 可能被篡改")
        sys.exit(1)

    print(f"[通过] 设备 {current_id} 已授权账号 {data['username']}")
    return {
        "username": data["username"],
        "password": data["password"],
        "suffix": data.get("suffix", ""),
        "region": data.get("region", ""),
        "sub_area": data.get("sub_area", ""),
        "roles": data.get("roles", []),
        "role_ids": data.get("role_ids", []),
    }
