#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
pcwake —— 飞牛上的电脑与本地模型控制面板（Python 3 标准库实现，无第三方依赖）。

功能：
  - Wake-on-LAN 唤醒局域网 Windows 电脑
  - SSH 关闭电脑、启动/停止本地模型服务
  - 实时状态：电脑在线 / 模型就绪 / 加载进度
  - 设置页：MAC、IP、SSH 用户、命令、超时
  - 生成 PC 端初始化脚本（OpenSSH + 公钥 + 关闭快速启动 + WOL 设置）

运行环境由 cmd/main 注入：
  FN_SOCKET / FN_DATA / FN_APPNAME / FN_PREFIX / TRIM_APPDEST / TRIM_PKGVAR / TRIM_APPVER
"""

import base64
import copy
import json
import os
import re
import signal
import socket
import socketserver
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler

APPNAME = os.environ.get("FN_APPNAME") or os.environ.get("TRIM_APPNAME") or "pcwake"
PREFIX = (os.environ.get("FN_PREFIX") or ("/app/" + APPNAME)).rstrip("/")
APPDEST = os.environ.get("TRIM_APPDEST") or os.path.dirname(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
)
SOCKET_PATH = os.environ.get("FN_SOCKET") or os.path.join(APPDEST, "app.sock")
DATA_DIR = os.environ.get("FN_DATA") or os.environ.get("TRIM_PKGVAR") or "/tmp"
VERSION = os.environ.get("TRIM_APPVER") or "1.0.0"

SERVER_DIR = os.path.dirname(os.path.abspath(__file__))
INDEX_HTML_PATH = os.path.join(SERVER_DIR, "index.html")
SETUP_TEMPLATE_PATH = os.path.join(SERVER_DIR, "setup-pc.ps1.tpl")
OFFLINE_DIR = os.path.join(SERVER_DIR, "offline")
OPENSSH_MSI_NAME = "OpenSSH-Win64-v10.4.0.0.msi"
OPENSSH_ZIP_NAME = "OpenSSH-Win64.zip"

CONFIG_PATH = os.path.join(DATA_DIR, "config.json")
KEY_DIR = os.path.join(DATA_DIR, "keys")
KEY_PATH = os.path.join(KEY_DIR, "pc_ed25519")
PUB_PATH = KEY_PATH + ".pub"
KNOWN_HOSTS = os.path.join(DATA_DIR, "known_hosts")
HISTORY_PATH = os.path.join(DATA_DIR, "history.json")
ACTION_LOG_PATH = os.path.join(DATA_DIR, "actions.log")

SSH_BIN = "/usr/bin/ssh"
SSH_KEYGEN = "/usr/bin/ssh-keygen"

DEFAULT_CONFIG = {
    "pc": {
        "mac": "",
        "ip": "",
        "broadcast": "",
        "ssh_port": 22,
    },
    "ssh": {
        "user": "",
    },
    "model": {
        "name": "Qwen4-35B-A3B",
        "health_url": "",
        "models_url": "",
        "api_key_file": "",
        "selected": "",
    },
    "commands": {
        "start": "",
        "stop": "",
        "shutdown": "shutdown /s /t 0",
    },
    "timeouts": {
        "boot": 120,
        "model_start": 180,
        "model_stop": 25,
    },
}

STARTED_AT = time.time()
CONFIG_LOCK = threading.Lock()
STATE_LOCK = threading.Lock()
STATE = {
    "busy": None,
    "progress": "",
    "last": None,
    "history": [],
}
IDENTITY_UID = "X-Trim-Userid"
IDENTITY_USER = "X-Trim-Username"
IDENTITY_ADMIN = "X-Trim-Isadmin"
MAX_POST_BYTES = 262144


# ───────────────────────────── 配置 ─────────────────────────────

def deep_merge(base, over):
    out = copy.deepcopy(base)
    if not isinstance(over, dict):
        return out
    for k, v in over.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def norm_mac(value):
    s = (value or "").strip().replace("-", ":").upper()
    if not s:
        return ""
    if not re.fullmatch(r"([0-9A-F]{2}:){5}[0-9A-F]{2}", s):
        raise ValueError("MAC 格式不正确（示例 AA:BB:CC:DD:EE:FF）")
    return s


def norm_ipv4(value, field):
    s = (value or "").strip()
    if not s:
        return ""
    if not re.fullmatch(r"(\d{1,3}\.){3}\d{1,3}", s):
        raise ValueError("%s 不是 IPv4 地址" % field)
    if any(int(x) > 255 for x in s.split(".")):
        raise ValueError("%s 不是 IPv4 地址" % field)
    return s


def norm_url(value, field):
    s = (value or "").strip()
    if not s:
        return ""
    if not re.match(r"^https?://", s):
        raise ValueError("%s 必须以 http:// 或 https:// 开头" % field)
    return s


def norm_int(value, field, lo, hi):
    try:
        n = int(value)
    except (TypeError, ValueError):
        raise ValueError("%s 必须是整数" % field)
    if n < lo or n > hi:
        raise ValueError("%s 必须在 %d–%d 之间" % (field, lo, hi))
    return n


def normalize_config(raw):
    cfg = deep_merge(DEFAULT_CONFIG, raw if isinstance(raw, dict) else {})
    pc = cfg["pc"]
    pc["mac"] = norm_mac(pc.get("mac"))
    pc["ip"] = norm_ipv4(pc.get("ip"), "电脑 IP")
    pc["broadcast"] = norm_ipv4(pc.get("broadcast"), "广播地址")
    pc["ssh_port"] = norm_int(pc.get("ssh_port"), "SSH 端口", 1, 65535)

    ssh = cfg["ssh"]
    ssh["user"] = str(ssh.get("user") or "").strip()
    if ssh["user"]:
        if len(ssh["user"]) > 64:
            raise ValueError("SSH 用户名过长（最多 64 个字符）")
        if ssh["user"].startswith("-"):
            raise ValueError("SSH 用户名不能以连字符 - 开头")
        if not re.fullmatch(r"[A-Za-z0-9_.\u0080-\uffff][A-Za-z0-9_.\- \u0080-\uffff]*", ssh["user"]):
            raise ValueError("SSH 用户名格式不正确（仅允许中英文、数字、点、下划线、连字符和内部空格）")

    model = cfg["model"]
    model["name"] = str(model.get("name") or "").strip()
    model["health_url"] = norm_url(model.get("health_url"), "健康检查地址")
    model["models_url"] = norm_url(model.get("models_url"), "模型列表地址")
    model["api_key_file"] = str(model.get("api_key_file") or "").strip()
    if model["api_key_file"] and re.search(r'["\x00-\x1f]', model["api_key_file"]):
        raise ValueError("API Key 文件路径含非法字符")
    model["selected"] = str(model.get("selected") or "").strip()[:200]

    cmds = cfg["commands"]
    for k in ("start", "stop", "shutdown"):
        cmds[k] = str(cmds.get(k) or "").strip()

    t = cfg["timeouts"]
    t["boot"] = norm_int(t.get("boot"), "开机超时", 10, 600)
    t["model_start"] = norm_int(t.get("model_start"), "模型启动超时", 20, 900)
    t["model_stop"] = norm_int(t.get("model_stop"), "模型停止超时", 5, 300)
    return cfg


def load_config():
    with CONFIG_LOCK:
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                raw = json.load(f)
        except Exception:
            raw = {}
        try:
            cfg = normalize_config(raw)
        except Exception:
            # 配置损坏时回落到默认值，避免整个面板不可用
            cfg = copy.deepcopy(DEFAULT_CONFIG)
    return cfg


def save_config(raw):
    cfg = normalize_config(raw)
    with CONFIG_LOCK:
        os.makedirs(DATA_DIR, exist_ok=True)
        tmp = CONFIG_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
        os.chmod(tmp, 0o600)
        os.replace(tmp, CONFIG_PATH)
    return cfg


# ───────────────────────────── 密钥 ─────────────────────────────

def ensure_key():
    os.makedirs(KEY_DIR, mode=0o700, exist_ok=True)
    try:
        os.chmod(KEY_DIR, 0o700)
    except OSError:
        pass
    if not os.path.exists(KEY_PATH):
        subprocess.run(
            [SSH_KEYGEN, "-q", "-t", "ed25519", "-N", "", "-C", "pcwake@fnos", "-f", KEY_PATH],
            check=True, capture_output=True, text=True, timeout=15,
        )
        try:
            os.chmod(KEY_PATH, 0o600)
        except OSError:
            pass
    if not os.path.exists(PUB_PATH) and os.path.exists(KEY_PATH):
        p = subprocess.run([SSH_KEYGEN, "-y", "-f", KEY_PATH], capture_output=True, text=True, timeout=10)
        if p.returncode == 0 and p.stdout.strip():
            with open(PUB_PATH, "w", encoding="utf-8") as f:
                f.write(p.stdout.strip() + "\n")
            try:
                os.chmod(PUB_PATH, 0o644)
            except OSError:
                pass
    return os.path.exists(KEY_PATH)


def read_pubkey():
    try:
        with open(PUB_PATH, "r", encoding="utf-8") as f:
            return f.read().strip()
    except Exception:
        return ""


# ───────────────────────────── 网络探测 ─────────────────────────────

def tcp_open(host, port, timeout=0.8):
    try:
        with socket.create_connection((host, int(port)), timeout=timeout):
            return True
    except OSError:
        return False


ONLINE_PORTS = (445, 3389, 135, 139)


def probe_pc_online(cfg, timeout=0.7):
    """判断电脑是否在线：除 SSH / 模型端口外，也探测 Windows 常见端口（SMB 445、RDP 3389、RPC 135、NetBIOS 139）。
    电脑开机但 sshd 没启动时，SSH 端口连不上，但这些端口能证明它已经开机。"""
    ip = cfg["pc"]["ip"]
    model_port = 8081
    for u in (cfg["model"].get("health_url") or "", cfg["model"].get("models_url") or ""):
        if u:
            try:
                pu = urllib.parse.urlsplit(u)
                model_port = pu.port or (443 if pu.scheme == "https" else 80)
                break
            except Exception:
                pass
    ports = []
    for p in [cfg["pc"]["ssh_port"], model_port] + list(ONLINE_PORTS):
        if p not in ports:
            ports.append(p)

    def one(port):
        if not ip:
            return False
        try:
            return tcp_open(ip, port, timeout)
        except Exception:
            return False

    with ThreadPoolExecutor(max_workers=len(ports)) as pool:
        res = list(pool.map(one, ports))
    return {"any": any(res), "ssh": res[0], "model": res[1],
            "ports": {str(p): ok for p, ok in zip(ports, res)}}


def _origin_tuple(url):
    u = urllib.parse.urlsplit(url)
    scheme = (u.scheme or "http").lower()
    port = u.port or (443 if scheme == "https" else 80)
    return (scheme, (u.hostname or "").lower(), port)


class _SameOriginRedirectHandler(urllib.request.HTTPRedirectHandler):
    """只允许同协议/主机/端口的重定向，避免把 Authorization 头泄露给第三方地址。"""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if _origin_tuple(newurl) != _origin_tuple(req.full_url):
            raise urllib.error.HTTPError(req.full_url, code, "cross-origin redirect blocked", headers, fp)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


HTTP_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}), _SameOriginRedirectHandler())


def http_get(url, timeout=1.4):
    """返回 (http_status, body_text)；连接失败返回 (None, '')。"""
    if not url:
        return None, ""
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "pcwake/" + VERSION})
        with HTTP_OPENER.open(req, timeout=timeout) as resp:
            body = resp.read(131072).decode("utf-8", "replace")
            return resp.status, body
    except urllib.error.HTTPError as exc:
        try:
            body = exc.read(131072).decode("utf-8", "replace")
        except Exception:
            body = ""
        return exc.code, body
    except Exception:
        return None, ""


def extract_percent(data):
    if not isinstance(data, dict):
        return None
    candidates = [
        ("load", "percent"), ("load", "progress"), ("load", "pct"),
        ("load_percent",), ("percent",), ("progress",), ("pct",),
    ]
    for path in candidates:
        v = data
        for key in path:
            v = v.get(key) if isinstance(v, dict) else None
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            return round(float(v), 1)
    return None


def probe_model(cfg):
    """返回 {state: ready|loading|unreachable|unknown, loaded, percent, detail, loaded_model}。"""
    url = cfg["model"]["health_url"]
    if not url:
        return {"state": "unreachable", "loaded": False, "percent": None, "detail": "", "loaded_model": None}
    code, body = http_get(url, 1.4)
    if code is None:
        return {"state": "unreachable", "loaded": False, "percent": None, "detail": "", "loaded_model": None}

    data = None
    try:
        data = json.loads(body) if body else None
    except Exception:
        data = None

    loaded_model = None
    if isinstance(data, dict):
        for key in ("model", "active_model", "current_model"):
            v = data.get(key)
            if isinstance(v, str) and v:
                loaded_model = v
                break
        if loaded_model is None and isinstance(data.get("load"), dict):
            v = data["load"].get("model")
            if isinstance(v, str) and v:
                loaded_model = v

    def result(state, loaded, percent, detail="", lm=None):
        return {"state": state, "loaded": loaded, "percent": percent,
                "detail": detail, "loaded_model": lm if lm is not None else loaded_model}

    pct = extract_percent(data)
    if code == 503:
        detail = ""
        if isinstance(data, dict):
            detail = str(data.get("message") or data.get("detail") or "")
        return result("loading", False, pct, detail[:200])

    if code == 200:
        loaded = None
        if isinstance(data, dict):
            loaded = data.get("loaded")
            if loaded is None and isinstance(data.get("load"), dict):
                loaded = data["load"].get("loaded")
            if loaded is None:
                loaded = data.get("ready")
        loading_flag = data.get("loading") if isinstance(data, dict) else None
        if loaded is True and not loading_flag:
            return result("ready", True, 100, "")
        if loading_flag:
            return result("loading", False, pct, "")
        if loaded is False:
            return result("stopped", False, None, "")
        if pct is not None:
            return result("loading", False, pct, "")
        # /health 没给出 loaded 字段时，退回 /v1/models
        mres = fetch_models(cfg, timeout=1.2)
        models = mres.get("models") or []
        if mres.get("ok"):
            loaded_ids = [m["id"] for m in models if str(m.get("status") or "").lower() in ("loaded", "running", "ready")]
            if loaded_ids:
                return result("ready", True, 100,
                              "models: " + ", ".join(str(x) for x in loaded_ids),
                              loaded_model or (loaded_ids[0] if len(loaded_ids) == 1 else None))
        return result("unknown", False, pct, "")

    return result("unknown", False, pct, "HTTP %s" % code)


# ───────────────────────────── 模型列表 / API Key ─────────────────────────────

MODELS_CACHE_PATH = os.path.join(DATA_DIR, "models_cache.json")
KEY_LOCK = threading.Lock()
KEY_STATE = {"key": "", "path": "", "ts": 0.0, "fail_ts": 0.0}
MODELS_LAST_SAVE = {"ts": 0.0, "sig": ""}


def http_request(url, method="GET", payload=None, token="", timeout=1.5):
    """返回 (status_code, body_text, error)。status_code 为 None 表示连接失败/超时。"""
    headers = {"User-Agent": "pcwake/" + VERSION}
    data = None
    if token:
        headers["Authorization"] = "Bearer " + token
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with HTTP_OPENER.open(req, timeout=timeout) as resp:
            return resp.status, resp.read(262144).decode("utf-8", "replace"), ""
    except urllib.error.HTTPError as exc:
        try:
            body = exc.read(262144).decode("utf-8", "replace")
        except Exception:
            body = ""
        return exc.code, body, ""
    except Exception as exc:
        return None, "", str(exc)


def api_base(cfg):
    url = cfg["model"]["models_url"]
    idx = url.find("/v1/")
    return url[:idx] if idx > 0 else url.rstrip("/")


def _remote_text(cfg, path):
    """通过 SSH 读取电脑上的一个文本文件（用 cmd 的 type，避免 PowerShell 引号嵌套）。"""
    path = (path or "").strip()
    if not path or '"' in path or "&" in path or "^" in path or "\n" in path or "\r" in path:
        return ""
    rc, out, err = ssh_run(cfg, 'type "' + path + '"', 10)
    if rc != 0:
        return ""
    for line in (out or "").splitlines():
        line = line.lstrip("\ufeff").strip()
        if line:
            return line
    return ""


def _key_file_from_process(cfg):
    ps = ("powershell -NoProfile -Command \"(Get-CimInstance Win32_Process | "
          "Where-Object { $_.Name -eq 'basalt.exe' -and $_.CommandLine -match '--api-key-file' } | "
          "Select-Object -First 1).CommandLine\"")
    rc, out, err = ssh_run(cfg, ps, 12)
    if rc != 0 or not out:
        return ""
    m = re.search(r'--api-key-file\s+"?([^"\s]+)"?', out)
    return m.group(1) if m else ""


def ensure_api_key(cfg, force=False):
    """取模型服务的 API Key（按配置路径缓存 5 分钟）；配置为空时从运行中进程命令行探测 --api-key-file。"""
    configured = (cfg["model"].get("api_key_file") or "").strip()
    now = time.time()
    with KEY_LOCK:
        if KEY_STATE.get("configured") != configured:
            KEY_STATE.update(key="", configured=configured, ts=0.0, fail_ts=0.0)
        if not force and KEY_STATE["key"] and now - KEY_STATE["ts"] < 300:
            return KEY_STATE["key"]
        if not force and KEY_STATE["fail_ts"] and now - KEY_STATE["fail_ts"] < 30:
            return ""

    path = configured or _key_file_from_process(cfg)
    key = _remote_text(cfg, path) if path else ""
    with KEY_LOCK:
        if key:
            KEY_STATE.update(key=key, path=path, configured=configured, ts=time.time(), fail_ts=0.0)
        else:
            KEY_STATE.update(key="", path=path, configured=configured, ts=0.0, fail_ts=time.time())
        return key


def parse_models(data):
    arr = []
    if isinstance(data, dict):
        arr = data.get("data") or data.get("models") or []
    out = []
    for item in arr:
        if not isinstance(item, dict):
            continue
        mid = item.get("id")
        if not isinstance(mid, str) or not mid:
            continue
        st = item.get("status")
        if isinstance(st, dict):
            st = st.get("value")
        ctx = item.get("context_length")
        out.append({
            "id": mid,
            "status": str(st or ""),
            "asleep": bool(item.get("asleep")),
            "context": ctx if isinstance(ctx, int) else None,
        })
    return out


def load_models_cache():
    try:
        with open(MODELS_CACHE_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict) and isinstance(data.get("models"), list):
            return data
    except Exception:
        pass
    return {"ts": 0, "models": []}


def save_models_cache(models):
    now = time.time()
    sig = json.dumps(models, ensure_ascii=False, sort_keys=True)
    with KEY_LOCK:
        if MODELS_LAST_SAVE["sig"] == sig and now - MODELS_LAST_SAVE["ts"] < 15:
            return
        MODELS_LAST_SAVE.update(ts=now, sig=sig)
    try:
        tmp = MODELS_CACHE_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"ts": now, "models": models}, f, ensure_ascii=False)
        os.chmod(tmp, 0o600)
        os.replace(tmp, MODELS_CACHE_PATH)
        try:
            os.chmod(MODELS_CACHE_PATH, 0o600)
        except OSError:
            pass
    except Exception:
        pass


def fetch_models(cfg, timeout=1.5):
    """抓取 Basalt 的模型列表；失败时回退到上次缓存。"""
    url = cfg["model"]["models_url"]
    if not url:
        cached = load_models_cache()
        return {"ok": False, "models": cached.get("models", []), "cached": True,
                "cache_ts": cached.get("ts"), "error": "未配置模型列表地址"}
    code, body, err = http_request(url, timeout=timeout)
    if code == 401:
        key = ensure_api_key(cfg)
        if key:
            code, body, err = http_request(url, token=key, timeout=timeout)
        else:
            key = ensure_api_key(cfg, force=True)
            if key:
                code, body, err = http_request(url, token=key, timeout=timeout)
    if code == 200:
        try:
            data = json.loads(body)
        except Exception:
            data = None
        models = parse_models(data)
        save_models_cache(models)
        return {"ok": True, "models": models, "cached": False, "cache_ts": None, "error": ""}
    cached = load_models_cache()
    if code is None:
        msg = "模型服务未运行或不可达"
    elif code == 401:
        msg = "读取模型列表需要 API Key：请在设置里填 API Key 文件的路径（例如 你的模型服务目录\\xxx.apikey）"
    else:
        msg = "读取模型列表失败（HTTP %s）" % code
    return {"ok": False, "models": cached.get("models", []), "cached": True,
            "cache_ts": cached.get("ts"), "error": msg}


def post_load(cfg, model_name):
    """请求 Basalt 加载指定模型（POST /v1/load）。返回 (ok, message)。"""
    base = api_base(cfg)
    if not base:
        return False, "未配置模型列表地址，无法请求加载模型"
    url = base + "/v1/load"
    key = ensure_api_key(cfg)
    # Basalt 的 /v1/load 会同步等待模型权重加载完成才返回（实测 20~35 秒），
    # 给 40 秒超时，尽量避免每次都因 10 秒超时而提前断开。
    code, body, err = http_request(url, method="POST", payload={"model": model_name}, token=key, timeout=40)
    if code == 401:
        key = ensure_api_key(cfg, force=True)
        code, body, err = http_request(url, method="POST", payload={"model": model_name}, token=key, timeout=40)
    if code is None:
        # 连接中断/超时：请求可能已经在加载中
        return True, "加载请求已发出（等待响应时超时，继续轮询）"
    if code in (200, 201, 202):
        return True, ""
    detail = ""
    if body:
        try:
            obj = json.loads(body)
            if isinstance(obj, dict):
                e = obj.get("error")
                if isinstance(e, dict):
                    detail = str(e.get("message") or "")
                if not detail:
                    detail = str(obj.get("message") or "")
        except Exception:
            detail = body[:200]
    return False, "HTTP %s %s" % (code, detail or err or "")


# ───────────────────────────── WOL / SSH ─────────────────────────────

def send_wol(mac, broadcast):
    raw = bytes.fromhex(mac.replace(":", ""))
    packet = b"\xff" * 6 + raw * 16
    targets = []
    for b in (broadcast, "255.255.255.255"):
        if b and b not in targets:
            targets.append(b)
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        for target in targets:
            for port in (9, 7):
                for _ in range(2):
                    sock.sendto(packet, (target, port))
    finally:
        sock.close()


def _decode_remote(data):
    """解码 Windows 远程命令输出。

    PowerShell 的错误/中文输出走的是 Windows 控制台代码页（中文系统为 GBK/CP936），
    不是 UTF-8；直接按 UTF-8 解码会把报错变成乱码。这里先按 UTF-8 严格解码，
    失败再按 GB18030（GBK 的超集），两种都不行才用替换字符兜底。
    """
    if not data:
        return ""
    for enc in ("utf-8", "gb18030"):
        try:
            return data.decode(enc).strip()
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", "replace").strip()


def ssh_run(cfg, remote_cmd, timeout=20):
    """返回 (returncode, stdout, stderr)。124 表示超时。"""
    if not os.path.exists(KEY_PATH):
        return 127, "", "SSH 密钥不存在"
    user = cfg["ssh"]["user"]
    if not user:
        return 127, "", "未配置 SSH 用户名"
    host = cfg["pc"]["ip"]
    port = str(cfg["pc"]["ssh_port"])
    args = [
        SSH_BIN, "-F", "/dev/null", "-i", KEY_PATH, "-p", port,
        "-o", "BatchMode=yes",
        "-o", "IdentitiesOnly=yes",
        "-o", "PreferredAuthentications=publickey",
        "-o", "StrictHostKeyChecking=accept-new",
        "-o", "UserKnownHostsFile=" + KNOWN_HOSTS,
        "-o", "ConnectTimeout=5",
        "-o", "ServerAliveInterval=5",
        "-o", "ServerAliveCountMax=2",
        "-o", "LogLevel=ERROR",
        "--",
        "%s@%s" % (user, host),
        remote_cmd,
    ]
    env = os.environ.copy()
    env["HOME"] = DATA_DIR
    try:
        p = subprocess.run(
            args, capture_output=True, timeout=timeout, env=env,
        )
        return p.returncode, _decode_remote(p.stdout or b""), _decode_remote(p.stderr or b"")
    except subprocess.TimeoutExpired:
        return 124, "", "SSH 命令超时（%ds）" % timeout
    except Exception as exc:
        return 1, "", str(exc)


# ───────────────────────────── 状态 / 历史 ─────────────────────────────

def load_history():
    try:
        with open(HISTORY_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, list) else []
    except Exception:
        return []


def append_history(entry):
    try:
        hist = load_history()
        hist.append(entry)
        hist = hist[-30:]
        tmp = HISTORY_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(hist, f, ensure_ascii=False, indent=2)
        os.chmod(tmp, 0o600)
        os.replace(tmp, HISTORY_PATH)
        os.chmod(HISTORY_PATH, 0o600)
    except Exception:
        pass
    try:
        with open(ACTION_LOG_PATH, "a", encoding="utf-8") as f:
            f.write("%s\t%s\t%s\t%s\n" % (
                entry.get("time", ""), entry.get("action", ""),
                "OK" if entry.get("ok") else "FAIL", entry.get("message", ""),
            ))
        os.chmod(ACTION_LOG_PATH, 0o600)
    except Exception:
        pass


def set_progress(text):
    with STATE_LOCK:
        STATE["progress"] = text


def finish_action(action, ok, message):
    entry = {
        "action": action,
        "ok": bool(ok),
        "message": message,
        "ts": time.time(),
        "time": time.strftime("%Y-%m-%d %H:%M:%S"),
    }
    with STATE_LOCK:
        STATE["busy"] = None
        STATE["progress"] = ""
        STATE["last"] = entry
        STATE["history"].append(entry)
        STATE["history"] = STATE["history"][-30:]
    append_history(entry)


def compute_status():
    cfg = load_config()
    with ThreadPoolExecutor(max_workers=3) as pool:
        fut_model = pool.submit(probe_model, cfg)
        fut_online = pool.submit(probe_pc_online, cfg, 0.7)
        fut_models = pool.submit(fetch_models, cfg, 1.2)
        model = fut_model.result()
        online_res = fut_online.result()
        models_res = fut_models.result()
    ssh = bool(online_res["ssh"])
    online = bool(online_res["any"] or model["state"] in ("ready", "loading"))
    if not cfg["model"]["health_url"]:
        shown = "unconfigured"
    elif not online:
        shown = "offline"
    elif model["state"] == "unreachable":
        shown = "stopped"
    else:
        shown = model["state"]
    with STATE_LOCK:
        busy = STATE["busy"]
        progress = STATE["progress"]
        last = STATE["last"]
        hist = list(STATE["history"][-10:])
    return {
        "ok": True,
        "app": APPNAME,
        "version": VERSION,
        "pc": {
            "online": online,
            "ssh": bool(ssh),
            "ip": cfg["pc"]["ip"],
            "mac": cfg["pc"]["mac"] or None,
        },
        "model": {
            "state": shown,
            "loaded": bool(model.get("loaded")),
            "percent": model.get("percent"),
            "name": cfg["model"]["name"],
            "loaded_model": model.get("loaded_model"),
            "detail": model.get("detail") or "",
        },
        "models": models_res.get("models", []),
        "models_error": models_res.get("error") or "",
        "models_cached": bool(models_res.get("cached")),
        "selected_model": cfg["model"].get("selected") or "",
        "busy": busy,
        "progress": progress,
        "last": last,
        "history": hist,
        "configured": bool(cfg["pc"]["mac"] and cfg["pc"]["ip"] and cfg["ssh"]["user"] and cfg["model"]["health_url"]),
        "ssh_user": cfg["ssh"]["user"],
        "key_exists": os.path.exists(KEY_PATH),
        "server_time": time.strftime("%Y-%m-%d %H:%M:%S"),
    }


# ───────────────────────────── 动作实现 ─────────────────────────────

def _ssh_ready(cfg):
    if not cfg["pc"]["ip"]:
        return False, "未配置电脑 IP，请先在设置里填写"
    if not cfg["ssh"]["user"]:
        return False, "未配置 SSH 用户名，请先在设置里填写（并运行 PC 端初始化脚本）"
    if not os.path.exists(KEY_PATH):
        return False, "SSH 密钥不存在"
    if not tcp_open(cfg["pc"]["ip"], cfg["pc"]["ssh_port"], 1.0):
        if probe_pc_online(cfg)["any"]:
            return False, ("电脑已开机，但 SSH 连不上：sshd 没有在运行。请在电脑上以管理员身份打开 PowerShell，"
                           "执行一次：Set-Service sshd -StartupType Automatic; Start-Service sshd（之后重启也会自动启动）")
        return False, "电脑 SSH 端口不可达（电脑未开机或 OpenSSH 未启用）"
    return True, ""


def _do_wake(cfg):
    if not cfg["pc"]["ip"]:
        return False, "未配置电脑 IP，请先在设置里填写"
    mac = cfg["pc"]["mac"]
    if not mac:
        return False, "未配置电脑 MAC，请先填写或点「读取电脑信息」"
    if probe_pc_online(cfg)["any"] or probe_model(cfg)["state"] != "unreachable":
        return True, "电脑已在线"
    if not mac:
        return False, "未配置电脑 MAC，请先填写或点「读取电脑信息」"
    send_wol(mac, cfg["pc"]["broadcast"])
    set_progress("已发送唤醒包，等待电脑上线…")
    deadline = time.time() + int(cfg["timeouts"]["boot"])
    while time.time() < deadline:
        st = probe_pc_online(cfg, 0.6)
        if st["any"]:
            if st["ssh"]:
                return True, "电脑已上线"
            return True, "电脑已上线（SSH 未就绪，sshd 可能没随系统启动）"
        if probe_model(cfg)["state"] != "unreachable":
            return True, "电脑已上线（模型端口可达）"
        time.sleep(2)
    return False, "超时：电脑未上线。请检查 BIOS/网卡 WOL 设置、网线、电源与 Windows 快速启动。"


def _do_shutdown(cfg):
    if not probe_pc_online(cfg)["any"] and probe_model(cfg)["state"] == "unreachable":
        return True, "电脑已离线"
    ok, msg = _ssh_ready(cfg)
    if not ok:
        return False, msg
    cmd = cfg["commands"]["shutdown"] or "shutdown /s /t 0"
    set_progress("正在发送关机命令…")
    rc, out, err = ssh_run(cfg, cmd, 15)
    if rc == 124:
        return False, "关机命令 15 秒未返回"
    if rc != 0:
        return False, "关机命令失败（rc=%s）：%s" % (rc, (err or out or "无输出")[:500])
    set_progress("关机命令已发送，等待电脑下线…")
    deadline = time.time() + 90
    while time.time() < deadline:
        if not tcp_open(cfg["pc"]["ip"], cfg["pc"]["ssh_port"], 0.8):
            return True, "电脑已关机"
        time.sleep(2)
    return False, "已发送关机命令，但 90 秒内电脑仍在线（可能有程序阻止关机）"


def _basalt_config_dir(cfg):
    """从 API Key 路径推断 basalt_config.json 所在目录（默认 G:\\basalt-v0.7.1-windows-x64）。"""
    import ntpath
    key_file = (cfg.get("model", {}).get("api_key_file") or "").strip()
    if key_file and ("\\" in key_file or ":" in key_file):
        d = ntpath.dirname(key_file)
        if d:
            return d
    return r"G:\basalt-v0.7.1-windows-x64"


def promote_basalt_default_model(cfg, target):
    """冷启动前把 target 移到 basalt_config.json 的 models 首位，避免 Basalt 启动预加载顶掉所选模型。

    非 Windows/非 Basalt 配置目录不存在时不报错（返回 False, msg），由后续接口切换兜底。
    返回 (ok, msg)：ok=True 表示已就位（或无需调整）；ok=False 仅在明确找到配置但不含该模型时返回，阻止误启动。
    """
    target = (target or "").strip()
    if not target:
        return True, ""
    cfg_path = _basalt_config_dir(cfg) + r"\basalt_config.json"
    ps_target = target.replace("'", "''")
    ps_path = cfg_path.replace("'", "''")
    script = (
        "$ErrorActionPreference = 'Stop'\n"
        "$path = '%s'\n" % ps_path +
        "$target = '%s'\n" % ps_target +
        "if (-not (Test-Path -LiteralPath $path)) { Write-Output 'NO_CONFIG'; exit 0 }\n"
        "try { $cfg = Get-Content -LiteralPath $path -Raw -Encoding UTF8 | ConvertFrom-Json } catch { Write-Output ('BAD_JSON: ' + $_.Exception.Message); exit 4 }\n"
        "if ($null -eq $cfg.models -or @($cfg.models).Count -eq 0) { Write-Output 'EMPTY_MODELS'; exit 0 }\n"
        "$list = New-Object System.Collections.ArrayList\n"
        "foreach ($it in @($cfg.models)) { [void]$list.Add($it) }\n"
        "$foundIdx = -1\n"
        "for ($i = 0; $i -lt $list.Count; $i++) {\n"
        "  $a = [string]$list[$i].alias; $m = [string]$list[$i].model\n"
        "  if ($a -eq $target -or $m -eq $target) { $foundIdx = $i; break }\n"
        "}\n"
        "if ($foundIdx -lt 0) {\n"
        "  $names = @($list | ForEach-Object { if ($_.alias) { $_.alias } else { $_.model } }) -join ', '\n"
        "  Write-Output ('NOT_IN_CONFIG: ' + $names)\n"
        "  exit 3\n"
        "}\n"
        "if ($foundIdx -eq 0) { Write-Output 'ALREADY_FIRST'; exit 0 }\n"
        "$bak = $path + '.pcwake.bak'\n"
        "try { Copy-Item -LiteralPath $path -Destination $bak -Force } catch {}\n"
        "$item = $list[$foundIdx]\n"
        "$list.RemoveAt($foundIdx)\n"
        "$list.Insert(0, $item)\n"
        "$cfg.models = $list.ToArray()\n"
        "$json = $cfg | ConvertTo-Json -Depth 32\n"
        "[System.IO.File]::WriteAllText($path, $json, (New-Object System.Text.UTF8Encoding($false)))\n"
        "Write-Output 'PROMOTED'\n"
    )
    b64 = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    rc, out, err = ssh_run(cfg, "powershell -NoProfile -ExecutionPolicy Bypass -EncodedCommand " + b64, timeout=20)
    out_s = (out or "").strip()
    if rc == 3 or "NOT_IN_CONFIG:" in out_s:
        detail = out_s.split("NOT_IN_CONFIG:", 1)[-1].strip()[:200]
        return False, "所选模型不在 PC 的 basalt_config.json 中（配置内模型：%s）。请先在 Basalt 面板添加该模型，或在列表中重新选择。" % (detail or "空")
    if rc != 0:
        # 配置目录可能不存在（非默认 Basalt 安装位置）：不阻塞启动，交给接口切换
        if "NO_CONFIG" in out_s:
            return True, ""
        return True, "调整默认模型配置未成功（rc=%s），将继续尝试通过接口切换" % rc
    return True, ""


def _do_start_model(cfg):
    if not cfg["model"]["health_url"] or not cfg["model"]["models_url"]:
        return False, "未配置模型健康检查地址 / 模型列表地址，请先在设置里填写"
    ok, msg = _ssh_ready(cfg)
    if not ok:
        return False, msg
    target = (cfg["model"].get("selected") or "").strip()
    model = probe_model(cfg)
    if model["state"] == "ready" and (not target or model.get("loaded_model") == target):
        return True, "模型已就绪（无需重复启动）" + (("，当前模型 " + target) if target else "")

    if model["state"] not in ("ready", "loading"):
        cmd = (cfg["commands"]["start"] or "").strip()
        if not cmd:
            return False, "未配置启动命令"
        # 若指定了目标模型，冷启动前将其提升为 basalt_config.json 的 models[0]，
        # 避免 Basalt 自带启动预加载先拉起配置第一个模型、随后又把目标模型切走。
        if target:
            set_progress("正在同步默认模型配置…")
            ok_cfg, cfg_msg = promote_basalt_default_model(cfg, target)
            if not ok_cfg:
                return False, cfg_msg
        set_progress("正在通过 SSH 启动模型服务…")
        rc, out, err = ssh_run(cfg, cmd, 25)
        if rc == 124:
            return False, "启动命令 25 秒未返回。请用分离方式启动（计划任务），不要在前台阻塞 SSH。"
        if rc != 0:
            return False, "启动命令失败（rc=%s）：%s" % (rc, (err or out or "无输出")[:500])
        set_progress("启动命令已执行，等待模型服务接口…")
        # 早期服务就绪预算：取 model_start 超时的一半，夹在 45～180 秒之间（不再写死 45 秒）
        early_budget = max(45, min(180, int(cfg["timeouts"]["model_start"]) // 2))
        t0 = time.time()
        port_up = False
        while time.time() - t0 < early_budget:
            st_m = probe_model(cfg)
            if st_m["state"] in ("ready", "loading", "stopped", "unknown"):
                port_up = True
                break
            time.sleep(1.5)
        if not port_up:
            return False, "启动命令已执行，但 %d 秒内未检测到模型服务接口（%s）。请检查启动脚本、模型服务路径与日志。" % (early_budget, cfg["model"]["health_url"])
    else:
        set_progress("模型服务正在加载…")

    # 每次启动都抓一次最新的模型列表，校验用户选定的模型是否存在
    if target:
        set_progress("正在读取模型列表…")
        res = fetch_models(cfg, timeout=2.0)
        ids = [x["id"] for x in res.get("models", [])] if res.get("ok") else []
        if res.get("ok") and ids and target not in ids:
            return False, "所选模型 %s 不在模型服务的列表里（当前可用：%s）。请刷新后重新选择。" % (target, "、".join(ids))
        m = probe_model(cfg)
        if not (m.get("state") == "ready" and m.get("loaded_model") == target):
            set_progress("正在切换到所选模型：%s…" % target)
            ok_load, lmsg = post_load(cfg, target)
            if not ok_load:
                return False, "加载所选模型失败：%s" % lmsg

    set_progress("等待模型加载完成…")
    deadline = time.time() + int(cfg["timeouts"]["model_start"])
    while time.time() < deadline:
        m = probe_model(cfg)
        if m["state"] == "ready" and (not target or m.get("loaded_model") == target):
            return True, "模型已就绪" + ("（%s）" % target if target else "")
        if m["state"] == "loading":
            pct = m.get("percent")
            set_progress("模型加载中…" + (" %s%%" % pct if pct is not None else ""))
        elif m["state"] == "unreachable":
            return False, "模型服务启动后又退出了，请查看模型服务日志"
        time.sleep(1.5)
    if target:
        return False, "超时：模型 %s 未在 %d 秒内就绪" % (target, int(cfg["timeouts"]["model_start"]))
    return False, "超时：模型服务未在 %d 秒内就绪" % int(cfg["timeouts"]["model_start"])


def _do_stop_model(cfg):
    model = probe_model(cfg)
    if model["state"] == "unreachable":
        if not probe_pc_online(cfg)["any"]:
            return True, "电脑已离线，模型未运行"
        return True, "模型未运行（端口不可达）"
    ok, msg = _ssh_ready(cfg)
    if not ok:
        return False, msg
    cmd = (cfg["commands"]["stop"] or "").strip()
    if not cmd:
        return False, "未配置停止命令"
    set_progress("正在通过 SSH 停止模型服务…")
    rc, out, err = ssh_run(cfg, cmd, 25)
    if rc == 124:
        return False, "停止命令 25 秒未返回。请确认停止脚本不会阻塞 SSH。"
    deadline = time.time() + int(cfg["timeouts"]["model_stop"])
    while time.time() < deadline:
        m = probe_model(cfg)
        if m["state"] == "unreachable":
            return True, "模型服务已停止"
        if m["state"] == "stopped":
            return True, "模型已卸载（服务保持运行）" if rc == 0 else "模型已停止"
        time.sleep(1)
    return False, "停止命令已执行（rc=%s），但模型仍在运行：%s" % (rc, (err or out or "无输出")[:300])


def _do_switch_model(cfg):
    """在模型服务已运行的情况下，直接实时切换到当前 selected 模型（不重启电脑/服务）。"""
    target = (cfg["model"].get("selected") or "").strip()
    if not target:
        return False, "请先在上方下拉框选择一个具体模型，再点击「现在切换模型」"
    model = probe_model(cfg)
    if model["state"] == "unreachable":
        if not probe_pc_online(cfg)["any"]:
            return False, "电脑当前离线。请先用「一键启动」或「开机」打开电源"
        return False, "模型服务未在运行。「现在切换模型」用于服务运行中实时切换；冷启动请直接点「启动模型」"
    res = fetch_models(cfg, timeout=3.0)
    ids = [x["id"] for x in res.get("models", [])] if res.get("ok") else []
    if res.get("ok") and ids and target not in ids:
        return False, "所选模型 %s 不在模型服务列表里，请刷新列表后重新选择" % target
    if model["state"] == "ready" and model.get("loaded_model") == target:
        return True, "当前运行的已是所选模型（%s），无需切换" % target

    set_progress("正在请求加载模型：%s…" % target)
    ok_load, lmsg = post_load(cfg, target)
    if not ok_load:
        return False, "切换模型请求失败：%s" % lmsg

    set_progress("正在加载并切换模型：%s…" % target)
    deadline = time.time() + max(120, int(cfg["timeouts"]["model_start"]))
    confirmed = 0
    while time.time() < deadline:
        m = probe_model(cfg)
        if m["state"] == "ready" and m.get("loaded_model") == target:
            confirmed += 1
            # 连续两次探测一致才确认，避免把切换中间态误判为完成
            if confirmed >= 2:
                return True, "已实时切换为模型（%s），未重启模型服务" % target
        else:
            confirmed = 0
        if m["state"] == "loading":
            pct = m.get("percent")
            set_progress("模型加载中…" + (" %s%%" % pct if pct is not None else "") + "（目标 %s）" % target)
        elif m["state"] == "unreachable":
            return False, "切换过程中模型服务失去响应，请查看 PC 端模型服务状态"
        time.sleep(1.5)
    return False, "切换超时：目标模型 %s 未在限定时间内就绪" % target


def _do_start_all(cfg):
    if not probe_pc_online(cfg)["any"] and probe_model(cfg)["state"] == "unreachable":
        ok, msg = _do_wake(cfg)
        if not ok:
            return False, msg
    return _do_start_model(cfg)


def _do_stop_all(cfg):
    m = probe_model(cfg)
    if m["state"] not in ("unreachable", "stopped"):
        ok, msg = _do_stop_model(cfg)
        if not ok:
            return False, "停止模型失败：" + msg
    if probe_pc_online(cfg)["any"]:
        return _do_shutdown(cfg)
    return True, "电脑已关机"


def _run_action(action):
    ok, message = False, ""
    try:
        cfg = load_config()
        handlers = {
            "wake": _do_wake,
            "shutdown": _do_shutdown,
            "start_model": _do_start_model,
            "switch_model": _do_switch_model,
            "stop_model": _do_stop_model,
            "start_all": _do_start_all,
            "stop_all": _do_stop_all,
        }
        handler = handlers.get(action)
        if handler is None:
            ok, message = False, "未知操作"
        else:
            ok, message = handler(cfg)
    except Exception as exc:
        ok, message = False, "内部错误：%s" % exc
    finally:
        finish_action(action, ok, message)


def start_action(action):
    if action not in ("wake", "shutdown", "start_model", "switch_model", "stop_model", "start_all", "stop_all"):
        return False, "未知操作"
    with STATE_LOCK:
        if STATE["busy"]:
            return False, "已有操作正在进行：" + str(STATE["busy"])
        STATE["busy"] = action
        STATE["progress"] = "准备中…"
    t = threading.Thread(target=_run_action, args=(action,), daemon=True)
    t.start()
    return True, ""


# ───────────────────────────── PC 信息探测 ─────────────────────────────

PROBE_PS = r"""
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$OutputEncoding = [System.Text.Encoding]::UTF8
$ErrorActionPreference = 'SilentlyContinue'
$out = [ordered]@{}
$out.user = $env:USERNAME
$out.computer = $env:COMPUTERNAME
$procs = @(Get-CimInstance Win32_Process | Where-Object { $_.Name -match '^basalt' })
$out.basalt = @($procs | ForEach-Object { [ordered]@{ name=$_.Name; pid=$_.ProcessId; exe=$_.ExecutablePath; cmd=$_.CommandLine } })
$out.adapters = @(Get-NetAdapter -Physical | Where-Object { $_.Status -eq 'Up' } | ForEach-Object { [ordered]@{ name=$_.Name; mac=$_.MacAddress; desc=$_.InterfaceDescription; speed=$_.LinkSpeed } })
$out.ips = @(Get-NetIPAddress -AddressFamily IPv4 | Where-Object { $_.IPAddress -notlike '127.*' -and $_.IPAddress -notlike '169.254.*' } | ForEach-Object { [ordered]@{ ip=$_.IPAddress; iface=$_.InterfaceAlias } })
$out | ConvertTo-Json -Depth 6 -Compress
"""


def probe_pc_info(cfg):
    b64 = base64.b64encode(PROBE_PS.encode("utf-16-le")).decode("ascii")
    cmd = "powershell -NoProfile -ExecutionPolicy Bypass -EncodedCommand " + b64
    rc, out, err = ssh_run(cfg, cmd, 30)
    if rc != 0:
        return {"ok": False, "error": (err or out or "SSH 失败")[:800]}
    text = (out or "").strip()
    try:
        data = json.loads(text)
    except Exception:
        start = text.find("{")
        end = text.rfind("}")
        if start >= 0 and end > start:
            try:
                data = json.loads(text[start:end + 1])
            except Exception:
                data = None
        else:
            data = None
    if data is None:
        return {"ok": False, "error": "无法解析探测输出：" + text[:400]}
    return {"ok": True, "info": data}


# ───────────────────────────── PC 初始化脚本 ─────────────────────────────

def build_setup_script(cfg):
    try:
        with open(SETUP_TEMPLATE_PATH, "r", encoding="utf-8") as f:
            tpl = f.read()
    except Exception as exc:
        return "# 无法读取模板: %s\n" % exc
    pub = read_pubkey()
    user = cfg["ssh"]["user"] or ""
    # 单引号是 PowerShell 字符串定界符，需要转义
    user_ps = user.replace("'", "''")
    script = (tpl
              .replace("__PUBKEY__", pub)
              .replace("__SSH_USER__", user_ps)
              .replace("__PC_IP__", cfg["pc"]["ip"])
              .replace("__PC_MAC__", cfg["pc"]["mac"] or ""))
    # Windows PowerShell 5.1 需要 BOM 才能正确识别 UTF-8 中文
    return "\ufeff" + script


# ───────────────────────────── HTTP ─────────────────────────────

class Handler(BaseHTTPRequestHandler):
    server_version = "pcwake/" + VERSION
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        sys.stdout.write("%s [%s] %s\n" % (
            time.strftime("%Y-%m-%d %H:%M:%S"),
            getattr(self, "client_address", ("", ""))[0] if isinstance(self.client_address, tuple) and self.client_address else "unix",
            fmt % args,
        ))
        sys.stdout.flush()

    def _strip_prefix(self, path):
        path = path.split("?", 1)[0].split("#", 1)[0]
        if PREFIX and (path == PREFIX or path.startswith(PREFIX + "/")):
            path = path[len(PREFIX):]
        return path or "/"

    def _identity(self):
        return {
            "uid": self.headers.get(IDENTITY_UID) or "",
            "user": self.headers.get(IDENTITY_USER) or "",
            "admin": (self.headers.get(IDENTITY_ADMIN) or "").lower() == "true",
        }

    def _require_admin(self):
        """网关只负责确认登录态；业务权限（本应用所有接口仅限管理员）由应用自身校验。"""
        ident = self._identity()
        if not ident["uid"]:
            self._json({"ok": False, "error": "未登录（缺少网关身份）"}, 401)
            return False
        if not ident["admin"]:
            self._json({"ok": False, "error": "仅限管理员访问"}, 403)
            return False
        return True

    def _same_origin_ok(self):
        """CSRF 纵深防御：若请求携带 Origin / Referer，其 host 必须与外部访问 host 一致。

        兼容飞牛网关链路：外层 nginx 将 Host 设为 $host（不带端口），
        并把原始 Host（含端口）放入 X-Forwarded-Host。优先使用 X-Forwarded-Host，
        同时兼容 X-Forwarded-Proto 判断默认端口。
        """
        fwd_host = (self.headers.get("X-Forwarded-Host") or "").split(",")[0].strip().lower()
        host = fwd_host or (self.headers.get("Host") or "").strip().lower()
        if not host:
            return False

        def _canon(h):
            h = h.strip().lower()
            if h.endswith(":80"):
                return h[:-3]
            if h.endswith(":443"):
                return h[:-4]
            return h

        allowed = _canon(host)
        # 网关若把 Host 剥成不带端口的域名，同时接受浏览器实际访问的非标准端口（如 56666/56667）
        # 安全边界在于主机名（IP/域名）必须完全一致，端口放宽只在外部端口不可知时兜底。
        allowed_hostname = host.rsplit(":", 1)[0] if ":" in host and not host.startswith("[") else host
        allow_port_wildcard = ":" not in host

        for hname in ("Origin", "Referer"):
            val = (self.headers.get(hname) or "").strip()
            if not val:
                continue
            try:
                parsed = urllib.parse.urlsplit(val)
            except Exception:
                return False
            if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
                return False
            ohost = _canon(parsed.netloc)
            if ohost == allowed:
                continue
            ohostname = parsed.hostname or ""
            if allow_port_wildcard and ohostname.lower() == allowed_hostname:
                continue
            return False
        return True

    def _send(self, code, body, ctype="application/json; charset=utf-8", headers=None):
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        try:
            if self.command != "HEAD":
                self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _json(self, obj, code=200):
        self._send(code, json.dumps(obj, ensure_ascii=False, indent=2))

    def _send_file(self, path, ctype, filename):
        try:
            with open(path, "rb") as f:
                data = f.read()
        except Exception as exc:
            self._json({"ok": False, "error": "文件不存在：%s" % exc}, 404)
            return
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Content-Disposition", 'attachment; filename="%s"' % filename)
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        route = self._strip_prefix(self.path)

        if route in ("/", "/index.html"):
            try:
                with open(INDEX_HTML_PATH, "r", encoding="utf-8") as f:
                    html = f.read()
            except Exception as exc:
                self._send(500, "index.html 读取失败: %s" % exc, "text/plain; charset=utf-8")
                return
            self._send(200, html, "text/html; charset=utf-8")
            return

        if route == "/api/health":
            self._json({"ok": True, "app": APPNAME, "version": VERSION, "pid": os.getpid(),
                        "uptime": round(time.time() - STARTED_AT, 1)})
            return

        if not self._require_admin():
            return

        if route == "/api/status":
            self._json(compute_status())
            return

        if route == "/api/config":
            self._json({"ok": True, "config": load_config()})
            return

        if route == "/api/models":
            cfg = load_config()
            res = fetch_models(cfg, timeout=2.0)
            res["selected"] = cfg["model"].get("selected") or ""
            self._json(res)
            return

        if route == "/api/pubkey":
            pub = read_pubkey()
            self._send(200, pub + "\n", "text/plain; charset=utf-8")
            return

        if route in ("/api/setup.ps1", "/setup.ps1"):
            script = build_setup_script(load_config())
            self._send(200, script, "text/plain; charset=utf-8",
                       {"Content-Disposition": 'attachment; filename="setup-pc.ps1"'})
            return

        if route in ("/api/openssh-msi", "/offline/" + OPENSSH_MSI_NAME):
            self._send_file(os.path.join(OFFLINE_DIR, OPENSSH_MSI_NAME),
                            "application/x-msdownload", OPENSSH_MSI_NAME)
            return

        if route in ("/api/openssh-zip", "/offline/" + OPENSSH_ZIP_NAME):
            self._send_file(os.path.join(OFFLINE_DIR, OPENSSH_ZIP_NAME),
                            "application/zip", OPENSSH_ZIP_NAME)
            return

        self._json({"ok": False, "error": "not found", "path": self.path}, 404)

    def do_OPTIONS(self):
        # 不开放任何 CORS 跨域请求（预检直接 405/403，跨站 application/json 会被浏览器拦截）
        self._json({"ok": False, "error": "method not allowed"}, 405)

    def do_POST(self):
        if not self._require_admin():
            return
        if not self._same_origin_ok():
            self._json({"ok": False, "error": "跨站请求被拒绝（Origin 不匹配）"}, 403)
            return
        ctype = (self.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
        if ctype != "application/json":
            self._json({"ok": False, "error": "Content-Type 必须是 application/json"}, 415)
            return
        route = self._strip_prefix(self.path)
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except (TypeError, ValueError):
            self._json({"ok": False, "error": "Content-Length 非法"}, 400)
            return
        if length < 0:
            self._json({"ok": False, "error": "Content-Length 非法"}, 400)
            return
        if length > MAX_POST_BYTES:
            self._json({"ok": False, "error": "请求体过大"}, 413)
            return
        raw = self.rfile.read(length) if length else b""
        try:
            body = json.loads(raw.decode("utf-8")) if raw else {}
        except Exception:
            self._json({"ok": False, "error": "JSON 格式错误"}, 400)
            return
        if not isinstance(body, dict):
            self._json({"ok": False, "error": "请求体必须是 JSON 对象"}, 400)
            return

        if route == "/api/action":
            action = str(body.get("action") or "")
            ok, msg = start_action(action)
            if not ok:
                code = 409 if "正在进行" in msg else 400
                self._json({"ok": False, "error": msg}, code)
                return
            self._json({"ok": True, "action": action}, 202)
            return

        if route == "/api/model/select":
            target = str(body.get("model") or "").strip()[:200]
            cfg = load_config()
            if target:
                if not cfg["model"]["models_url"]:
                    self._json({"ok": False, "error": "请先配置模型列表地址后再指定模型（或选「自动」）"}, 400)
                    return
                res = fetch_models(cfg, timeout=2.0)
                if not res.get("ok"):
                    self._json({"ok": False, "error": "暂时无法读取模型服务列表（%s），请稍后再试或选「自动」。" % (res.get("error") or "连接失败")}, 409)
                    return
                ids = [x["id"] for x in res.get("models", [])]
                if target not in ids:
                    self._json({"ok": False, "error": "模型 %s 不在模型服务列表里（可用：%s）" % (target, "、".join(ids))}, 400)
                    return
            cfg["model"]["selected"] = target
            try:
                save_config(cfg)
            except Exception as exc:
                self._json({"ok": False, "error": "保存失败：%s" % exc}, 500)
                return
            self._json({"ok": True, "selected": target})
            return

        if route == "/api/config":
            # 兼容未携带 model.selected 的旧版请求体：未显式提供时保留当前已选模型，避免被清空
            merged_body = copy.deepcopy(body)
            if not isinstance(merged_body.get("model"), dict) or "selected" not in merged_body.get("model", {}):
                cur = load_config()
                mb = merged_body.get("model") if isinstance(merged_body.get("model"), dict) else {}
                mb = dict(mb)
                mb["selected"] = cur["model"].get("selected") or ""
                merged_body["model"] = mb
            try:
                saved = save_config(merged_body)
            except ValueError as exc:
                self._json({"ok": False, "error": str(exc)}, 400)
                return
            except Exception as exc:
                self._json({"ok": False, "error": "保存失败：%s" % exc}, 500)
                return
            self._json({"ok": True, "config": saved})
            return

        if route == "/api/probe":
            with STATE_LOCK:
                if STATE["busy"]:
                    self._json({"ok": False, "error": "有操作正在进行，请稍后再试"}, 409)
                    return
            cfg = load_config()
            ok, msg = _ssh_ready(cfg)
            if not ok:
                self._json({"ok": False, "error": msg}, 400)
                return
            result = probe_pc_info(cfg)
            if result.get("ok"):
                info = result.get("info") or {}
                changed = False
                # 自动补全 MAC（选 IP 对应的网卡，其次第一块有 MAC 的网卡）
                if not cfg["pc"]["mac"]:
                    mac = ""
                    want_ip = cfg["pc"]["ip"]
                    iface = ""
                    for item in (info.get("ips") or []):
                        if isinstance(item, dict) and item.get("ip") == want_ip:
                            iface = str(item.get("iface") or "")
                            break
                    adapters = info.get("adapters") or []
                    if isinstance(adapters, dict):
                        adapters = [adapters]
                    for a in adapters:
                        if not isinstance(a, dict):
                            continue
                        if iface and str(a.get("name") or "") == iface:
                            mac = str(a.get("mac") or "")
                            break
                    if not mac:
                        for a in adapters:
                            if isinstance(a, dict) and a.get("mac"):
                                mac = str(a.get("mac"))
                                break
                    try:
                        mac = norm_mac(mac)
                    except ValueError:
                        mac = ""
                    if mac:
                        cfg["pc"]["mac"] = mac
                        changed = True
                if not cfg["ssh"]["user"] and info.get("user"):
                    u_cand = str(info.get("user"))
                    try:
                        norm_u = deep_merge(cfg, {"ssh": {"user": u_cand}})["ssh"]["user"]
                        tmp_test = copy.deepcopy(cfg)
                        tmp_test["ssh"]["user"] = u_cand
                        normalize_config(tmp_test)
                        cfg["ssh"]["user"] = norm_u
                        changed = True
                    except ValueError:
                        pass
                # 自动补全 Basalt 的 API Key 文件路径（从运行中 basalt.exe 的命令行找 --api-key-file）
                if not cfg["model"].get("api_key_file"):
                    procs = info.get("basalt") or []
                    if isinstance(procs, dict):
                        procs = [procs]
                    for b in procs:
                        if not isinstance(b, dict):
                            continue
                        cmdline = str(b.get("cmd") or "")
                        mk = re.search(r'--api-key-file\s+"?([^"\s]+)"?', cmdline)
                        if mk and mk.group(1):
                            cfg["model"]["api_key_file"] = mk.group(1)
                            changed = True
                            break
                if changed:
                    try:
                        save_config(cfg)
                    except Exception:
                        pass
                result["auto_filled"] = changed
            self._json(result)
            return

        self._json({"ok": False, "error": "not found"}, 404)


class ThreadingUnixServer(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True
    allow_reuse_address = True
    request_queue_size = 64


def main():
    os.makedirs(DATA_DIR, exist_ok=True)
    ensure_key()

    if os.path.exists(SOCKET_PATH):
        try:
            os.unlink(SOCKET_PATH)
        except OSError as exc:
            sys.stderr.write("cannot remove stale socket %s: %s\n" % (SOCKET_PATH, exc))
            return 1

    # 首次启动写默认配置（不覆盖已有配置）
    if not os.path.exists(CONFIG_PATH):
        try:
            save_config(copy.deepcopy(DEFAULT_CONFIG))
        except Exception as exc:
            sys.stderr.write("write default config failed: %s\n" % exc)

    # 恢复历史
    hist = load_history()
    with STATE_LOCK:
        STATE["history"] = hist[-30:]
        STATE["last"] = hist[-1] if hist else None

    server = ThreadingUnixServer(SOCKET_PATH, Handler)
    try:
        # 对齐已上架应用（Harness / ClaudeCode 等 run-as=package 应用）：0660，仅属主与属组（及 root 网关）可连
        os.chmod(SOCKET_PATH, 0o660)
    except OSError:
        pass

    def _stop(signum, _frame):
        sys.stdout.write("%s received signal %d, shutting down\n" % (
            time.strftime("%Y-%m-%d %H:%M:%S"), signum))
        sys.stdout.flush()
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)

    sys.stdout.write("%s pcwake listening on %s (app=%s version=%s data=%s)\n" % (
        time.strftime("%Y-%m-%d %H:%M:%S"), SOCKET_PATH, APPNAME, VERSION, DATA_DIR))
    sys.stdout.flush()

    try:
        server.serve_forever(poll_interval=0.5)
    finally:
        server.server_close()
        if os.path.exists(SOCKET_PATH):
            try:
                os.unlink(SOCKET_PATH)
            except OSError:
                pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
