"""
云端账号领取模块
设备启动时凭硬件指纹向云端申请账号：
  - 已绑定 → 直接复用
  - 未绑定 → 按顺序从账号池分配一个并锁定（一机一号）

调用的是云端 PostgreSQL 函数 claim_device_account（SECURITY DEFINER），
设备端只用 publishableKey 以 anon 身份调用，无法直接读取整张账号表。

依赖：requests（pip install requests，已加入 requirements.txt）
"""
import json
import time

from core.paths import resource_path

try:
    import requests
except ImportError:
    requests = None

# ===== 云端配置（来自 publicConfig，公开值，可随程序分发）=====
CLOUD_ENDPOINT = "https://game-account-admin.app.workbuddy.host"
PUBLISHABLE_KEY = "wbpk_kphm5BIcWqxZZMakUuW3nt_sz1A9Qtz50vBshu0bwr48BUVMZ1wWkTw"
RPC_URL = f"{CLOUD_ENDPOINT}/.cloud/database/rest/rpc/claim_device_account"

# 领取后缓存到本地，云端不可达时仍能启动（离线兜底）
# 路径跟随 exe 所在目录，避免双击 exe 时工作目录不对
def cache_path():
    return resource_path("cloud_account_cache.json")

# 网络参数
TIMEOUT = 15          # 单次请求超时（秒）
MAX_RETRY = 3         # 失败重试次数
RETRY_BACKOFF = 2     # 重试退避基数（秒）


def claim_account(device_id, device_name=None):
    """
    向云端申请账号。返回 (ok: bool, data: dict)
    data 成功时含 username/password/roles/message；
    失败时含 code/message 供调用方判断。
    """
    if requests is None:
        return False, {"code": "NO_REQUESTS", "message": "缺少 requests 依赖"}

    headers = {
        "x-wb-webapp-access-key": PUBLISHABLE_KEY,
        "Content-Type": "application/json",
    }
    payload = {"p_device_id": device_id}
    if device_name:
        payload["p_device_name"] = device_name

    last_err = None
    for attempt in range(1, MAX_RETRY + 1):
        try:
            resp = requests.post(RPC_URL, json=payload, headers=headers, timeout=TIMEOUT)
            if resp.status_code != 200:
                last_err = f"HTTP {resp.status_code}: {resp.text[:200]}"
            else:
                result = resp.json()
                code = result.get("code")
                if code == "OK":
                    data = {
                        "username": result.get("username", ""),
                        "password": result.get("password", ""),
                        "suffix": result.get("suffix", ""),
                        "region": result.get("region", ""),
                        "sub_area": result.get("sub_area", ""),
                        "roles": result.get("roles", []),
                        "role_ids": result.get("role_ids", []),
                        "message": result.get("message", ""),
                        "device_id": result.get("device_id", device_id),
                    }
                    return True, data
                # 业务失败（账号池空、账号停用等）不重试
                return False, {"code": code, "message": result.get("message", "云端拒绝")}
        except Exception as e:
            last_err = str(e)

        if attempt < MAX_RETRY:
            time.sleep(RETRY_BACKOFF * attempt)

    return False, {"code": "NETWORK_ERROR", "message": f"云端不可达（已重试{MAX_RETRY}次）: {last_err}"}


def save_cache(data):
    """云端领取成功后缓存，供离线兜底"""
    try:
        with open(cache_path(), "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    except Exception as e:
        print(f"[警告] 缓存写入失败: {e}")


def load_cache():
    """读取离线缓存"""
    try:
        with open(cache_path(), "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def verify_cached_device(cache, device_id):
    """离线缓存也必须校验设备ID一致，防止缓存被拷到别的机器"""
    return isinstance(cache, dict) and cache.get("device_id") == device_id
