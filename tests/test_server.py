#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""pcwake 后端单元测试（纯标准库，无第三方依赖）。

运行方式：
    python3 -m unittest discover -s tests -v
"""
import base64
import importlib.util
import json
import os
import shutil
import socket
import socketserver
import stat
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SERVER_PY = os.path.join(ROOT, "src", "app", "server", "pcwake_server.py")


class _UnixHTTPClient:
    def __init__(self, socket_path):
        self.socket_path = socket_path

    def request(self, method, path, body=None, headers=None):
        hdrs = dict(headers or {})
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8") if isinstance(body, (dict, list)) else body
            hdrs.setdefault("Content-Type", "application/json")
        hdrs.setdefault("Connection", "close")
        if data is not None:
            hdrs.setdefault("Content-Length", str(len(data)))
        lines = ["%s %s HTTP/1.1" % (method, path)]
        if not any(k.lower() == "host" for k in hdrs):
            lines.append("Host: localhost")
        for k, v in hdrs.items():
            lines.append("%s: %s" % (k, v))
        raw = ("\r\n".join(lines) + "\r\n\r\n").encode("utf-8") + (data or b"")

        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(10)
        s.connect(self.socket_path)
        s.sendall(raw)
        resp = b""
        while True:
            chunk = s.recv(65536)
            if not chunk:
                break
            resp += chunk
        s.close()
        head, _, rbody = resp.partition(b"\r\n\r\n")
        status_line = head.split(b"\r\n", 1)[0].decode("latin1")
        code = int(status_line.split(" ")[1])
        return code, rbody


def load_module(data_dir):
    env_backup = dict(os.environ)
    for k in list(os.environ.keys()):
        if k.startswith("TRIM_") or k.startswith("FN_"):
            os.environ.pop(k, None)
    os.environ["FN_APPNAME"] = "pcwake"
    os.environ["FN_PREFIX"] = "/app/pcwake"
    os.environ["FN_DATA"] = data_dir
    os.environ["TRIM_APPVER"] = "1.0.0"
    try:
        name = "pcwake_test_%d" % int(time.time() * 1000)
        spec = importlib.util.spec_from_file_location(name, SERVER_PY)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    finally:
        os.environ.clear()
        os.environ.update(env_backup)


class BackendTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="pcwake-ut-")
        self.m = load_module(self.tmp)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_ssh_user_validation(self):
        ok_cases = ["admin", "PX", "user.name", "中文用户", "user-name_1", ""]
        for u in ok_cases:
            cfg = self.m.normalize_config({"ssh": {"user": u}})
            self.assertEqual(cfg["ssh"]["user"], u)
        bad_cases = ["-oProxyCommand=x", "-v", "a'b", 'a"b', "a@b", "a\nb", "a b$(x)", "x" * 65]
        for u in bad_cases:
            with self.assertRaises(ValueError, msg=u):
                self.m.normalize_config({"ssh": {"user": u}})

    def test_defaults_are_generic(self):
        cfg = self.m.load_config()
        self.assertEqual(cfg["pc"]["ip"], "")
        self.assertEqual(cfg["pc"]["mac"], "")
        self.assertEqual(cfg["ssh"]["user"], "")
        self.assertEqual(cfg["commands"]["start"], "")
        self.assertEqual(cfg["commands"]["shutdown"], "shutdown /s /t 0")

    def test_save_config_preserves_selected(self):
        cfg = self.m.load_config()
        cfg["model"]["selected"] = "my-model"
        self.m.save_config(cfg)
        self.assertEqual(self.m.load_config()["model"]["selected"], "my-model")

    def test_data_files_permissions(self):
        self.m.append_history({"time": "2026-01-01 00:00:00", "action": "wake", "ok": True, "message": "ok"})
        self.m.save_models_cache([{"id": "m1", "status": "loaded", "asleep": False, "context": None}])
        for f in (self.m.HISTORY_PATH, self.m.ACTION_LOG_PATH, self.m.MODELS_CACHE_PATH):
            mode = stat.S_IMODE(os.stat(f).st_mode)
            self.assertEqual(mode, 0o600, (f, oct(mode)))

    def test_probe_model_states(self):
        body_box = {"code": 200, "json": {"status": "ok", "loaded": False}}

        class H(BaseHTTPRequestHandler):
            def do_GET(self):
                if self.path.startswith("/v1/models"):
                    self.send_response(401)
                    self.end_headers()
                    return
                b = json.dumps(body_box["json"]).encode()
                self.send_response(body_box["code"])
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(b)))
                self.end_headers()
                self.wfile.write(b)

            def log_message(self, *a):
                pass

        srv = socketserver.ThreadingTCPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            port = srv.server_address[1]
            cfg = self.m.load_config()
            cfg["model"]["health_url"] = "http://127.0.0.1:%d/health" % port
            cfg["model"]["models_url"] = "http://127.0.0.1:%d/v1/models" % port

            # 1) 服务在线但未加载模型 -> stopped
            body_box.update(code=200, json={"status": "ok", "loaded": False})
            st = self.m.probe_model(cfg)
            self.assertEqual(st["state"], "stopped")

            # 2) loading=true -> loading
            body_box.update(code=200, json={"status": "ok", "loaded": False, "loading": True, "percent": 42})
            st = self.m.probe_model(cfg)
            self.assertEqual(st["state"], "loading")
            self.assertEqual(st["percent"], 42)

            # 3) HTTP 503 -> loading
            body_box.update(code=503, json={"status": "loading", "message": "busy"})
            st = self.m.probe_model(cfg)
            self.assertEqual(st["state"], "loading")

            # 4) loaded=true -> ready with loaded_model
            body_box.update(code=200, json={"status": "ok", "loaded": True, "model": "m-real"})
            st = self.m.probe_model(cfg)
            self.assertEqual(st["state"], "ready")
            self.assertEqual(st["loaded_model"], "m-real")
        finally:
            srv.shutdown()
            srv.server_close()

    def test_cross_origin_redirect_blocks_authorization(self):
        seen = []

        class H2(BaseHTTPRequestHandler):
            def do_GET(self):
                seen.append(self.path)
                self.send_response(200)
                self.send_header("Content-Length", "2")
                self.end_headers()
                self.wfile.write(b"{}")

            def log_message(self, *a):
                pass

        srv2 = socketserver.ThreadingTCPServer(("127.0.0.1", 0), H2)
        threading.Thread(target=srv2.serve_forever, daemon=True).start()
        port2 = srv2.server_address[1]

        class H1(BaseHTTPRequestHandler):
            def do_GET(self):
                seen.append("first:" + self.path)
                self.send_response(302)
                # 跳转到 127.0.0.2（同源不同 IP 即跨源）以测试拦截
                self.send_header("Location", "http://127.0.0.2:%d/land" % port2)
                self.send_header("Content-Length", "0")
                self.end_headers()

            def log_message(self, *a):
                pass

        srv1 = socketserver.ThreadingTCPServer(("127.0.0.1", 0), H1)
        threading.Thread(target=srv1.serve_forever, daemon=True).start()
        try:
            p1 = srv1.server_address[1]
            code, body, err = self.m.http_request("http://127.0.0.1:%d/start" % p1, token="SECRETKEY", timeout=2)
            # 跨源重定向被拦截（不允许直接跳到 127.0.0.2）
            self.assertNotIn("http://127.0.0.2:%d/land" % port2, seen)
            self.assertEqual(code, 302)
        finally:
            srv1.shutdown(); srv1.server_close()
            srv2.shutdown(); srv2.server_close()

    def test_remote_text_strips_bom(self):
        self.m.ssh_run = lambda cfg, cmd, timeout=10: (0, "\ufeffSECRET-123\nsecondline", "")
        cfg = self.m.load_config()
        self.assertEqual(self.m._remote_text(cfg, r"C:\key.txt"), "SECRET-123")

    def test_ensure_api_key_cache_scoped_by_path(self):
        calls = []
        mapping = {r"C:\k1.txt": "KEY-1", r"C:\k2.txt": "KEY-2"}

        def fake_remote(cfg, path):
            calls.append(path)
            return mapping.get(path, "")

        self.m._remote_text = fake_remote
        cfg = self.m.load_config()
        cfg["model"]["api_key_file"] = r"C:\k1.txt"
        self.assertEqual(self.m.ensure_api_key(cfg), "KEY-1")
        # 切到新路径必须立即重新读取新 key
        cfg["model"]["api_key_file"] = r"C:\k2.txt"
        self.assertEqual(self.m.ensure_api_key(cfg), "KEY-2")
        self.assertEqual(len(calls), 2)


class HttpServerTests(unittest.TestCase):
    ADMIN = {"X-Trim-Userid": "1000", "X-Trim-Isadmin": "true"}

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="pcwake-http-")
        self.m = load_module(self.tmp)
        sock_path = os.path.join(self.tmp, "app.sock")
        self.m.SOCKET_PATH = sock_path
        self.srv = self.m.ThreadingUnixServer(sock_path, self.m.Handler)
        self.t = threading.Thread(target=self.srv.serve_forever, daemon=True)
        self.t.start()
        self.client = _UnixHTTPClient(sock_path)

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_unauthenticated_and_non_admin_denied(self):
        code, _ = self.client.request("GET", "/app/pcwake/api/status")
        self.assertEqual(code, 401)
        code, _ = self.client.request("GET", "/app/pcwake/api/config", headers={"X-Trim-Userid": "1001", "X-Trim-Isadmin": "false"})
        self.assertEqual(code, 403)
        code, _ = self.client.request("GET", "/app/pcwake/api/health")
        self.assertEqual(code, 200)  # 健康检查本身不泄露隐私

    def test_csrf_and_content_type(self):
        # text/plain CSRF 简单请求被拒
        code, _ = self.client.request("POST", "/api/action", body=b'{"action":"wake"}',
                                      headers=dict(self.ADMIN, **{"Content-Type": "text/plain"}))
        self.assertEqual(code, 415)
        # 跨源 Origin 被拒
        code, _ = self.client.request("POST", "/api/action", body={"action": "wake"},
                                      headers=dict(self.ADMIN, **{"Content-Type": "application/json", "Origin": "https://evil.example"}))
        self.assertEqual(code, 403)
        # 飞牛网关场景：Host 被 nginx 剥掉端口（$host），Origin 带端口，或带 X-Forwarded-Host → 应放行
        code, _ = self.client.request("POST", "/api/action", body={"action": "invalid_probe_only"},
                                      headers=dict(self.ADMIN, **{
                                          "Host": "192.168.31.100",
                                          "Origin": "https://192.168.31.100:56667",
                                          "Content-Type": "application/json",
                                      }))
        self.assertNotEqual(code, 403)
        code, _ = self.client.request("POST", "/api/action", body={"action": "invalid_probe_only"},
                                      headers=dict(self.ADMIN, **{
                                          "Host": "mynas.example.com",
                                          "X-Forwarded-Host": "mynas.example.com:56667",
                                          "X-Forwarded-Proto": "https",
                                          "Origin": "https://mynas.example.com:56667",
                                          "Content-Type": "application/json",
                                      }))
        self.assertNotEqual(code, 403)
        # 伪造 Origin 域名为攻击者域名时仍拒绝（即便带了 X-Forwarded-Host）
        code, _ = self.client.request("POST", "/api/action", body={"action": "wake"},
                                      headers=dict(self.ADMIN, **{
                                          "Host": "mynas.example.com",
                                          "X-Forwarded-Host": "mynas.example.com:56667",
                                          "Origin": "https://evil.example:56667",
                                          "Content-Type": "application/json",
                                      }))
        self.assertEqual(code, 403)
        # OPTIONS 不允许
        code, _ = self.client.request("OPTIONS", "/api/action")
        self.assertEqual(code, 405)

    def test_invalid_content_length_returns_400_not_disconnect(self):
        sock_path = os.path.join(self.tmp, "app.sock")
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.connect(sock_path)
        s.sendall(b"POST /api/config HTTP/1.1\r\nHost: localhost\r\nX-Trim-Userid: 1000\r\nX-Trim-Isadmin: true\r\nContent-Type: application/json\r\nContent-Length: abc\r\nConnection: close\r\n\r\n")
        resp = s.recv(1024)
        s.close()
        self.assertIn(b"400", resp.split(b"\r\n", 1)[0])

    def test_config_save_keeps_selected_model(self):
        cfg = self.m.load_config()
        cfg["model"]["selected"] = "keep-me"
        self.m.save_config(cfg)
        body = {
            "pc": {"ip": "192.168.1.20", "mac": "AA:BB:CC:DD:EE:FF", "broadcast": "192.168.1.255", "ssh_port": 22},
            "ssh": {"user": "tester"},
            "model": {"name": "Label", "health_url": "http://192.168.1.20:8081/health",
                      "models_url": "http://192.168.1.20:8081/v1/models", "api_key_file": ""},
            "commands": {"start": "", "stop": "", "shutdown": "shutdown /s /t 0"},
            "timeouts": {"boot": 120, "model_start": 180, "model_stop": 25},
        }
        code, resp = self.client.request("POST", "/api/config", body=body, headers=self.ADMIN)
        self.assertEqual(code, 200)
        saved = json.loads(resp)["config"]
        self.assertEqual(saved["model"]["selected"], "keep-me")

    def test_invalid_ssh_user_rejected(self):
        body = self.m.load_config()
        body["ssh"]["user"] = "-oProxyCommand=whoami"
        code, resp = self.client.request("POST", "/api/config", body=body, headers=self.ADMIN)
        self.assertEqual(code, 400)

    def test_setup_script_has_bom_and_pubkey(self):
        self.m.ensure_key()
        cfg = self.m.load_config()
        s = self.m.build_setup_script(cfg)
        self.assertTrue(s.startswith("\ufeff"))
        self.assertIn(self.m.read_pubkey(), s)


if __name__ == "__main__":
    unittest.main(verbosity=2)


class PromoteDefaultModelTests(unittest.TestCase):
    def test_promote_calls_ssh_and_handles_result(self):
        tmp = tempfile.mkdtemp()
        try:
            mod = load_module(tmp)
            cfg = {"model": {"api_key_file": r"G:\basalt-v0.7.1-windows-x64\basalt.apikey"}, "ssh": {"user": "PX"}, "pc": {"ip": "1.2.3.4", "ssh_port": 22}}
            called = []
            mod.ssh_run = lambda c, cmd, timeout=20: (called.append(cmd) or (0, "PROMOTED\n", ""))
            ok, _ = mod.promote_basalt_default_model(cfg, "model-b")
            self.assertTrue(ok)
            self.assertTrue(called and "EncodedCommand" in called[0])
            # 不在配置中时应返回 False 阻止误启动
            mod.ssh_run = lambda c, cmd, timeout=20: (3, "NOT_IN_CONFIG: model-a, model-c", "")
            ok2, msg2 = mod.promote_basalt_default_model(cfg, "missing-model")
            self.assertFalse(ok2)
            self.assertIn("basalt_config.json", msg2)
            # 配置目录不存在时不阻塞启动
            mod.ssh_run = lambda c, cmd, timeout=20: (1, "NO_CONFIG", "")
            ok3, _ = mod.promote_basalt_default_model(cfg, "model-b")
            self.assertTrue(ok3)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class SwitchModelTests(unittest.TestCase):
    def test_switch_model_flow(self):
        tmp = tempfile.mkdtemp()
        try:
            mod = load_module(tmp)
            cfg = mod.load_config()
            cfg["model"]["selected"] = "target-m"
            # 未指定模型报错
            cfg["model"]["selected"] = ""
            ok, msg = mod._do_switch_model(cfg)
            self.assertFalse(ok)
            self.assertIn("下拉框", msg)
            # 服务未运行报错并提示用启动模型
            cfg["model"]["selected"] = "target-m"
            orig_probe = mod.probe_model
            mod.probe_model = lambda c: {"state": "unreachable", "loaded": False}
            mod.probe_pc_online = lambda c: {"any": True}
            ok2, msg2 = mod._do_switch_model(cfg)
            self.assertFalse(ok2)
            self.assertIn("启动模型", msg2)
            # 正常热切换：请求后连续两次 ready 确认
            seq = [
                {"state": "ready", "loaded": True, "loaded_model": "old-m"},
                {"state": "loading", "loaded": False, "loaded_model": "target-m", "percent": 50},
                {"state": "ready", "loaded": True, "loaded_model": "target-m"},
                {"state": "ready", "loaded": True, "loaded_model": "target-m"},
            ]
            mod.probe_model = lambda c: seq.pop(0) if seq else {"state": "ready", "loaded": True, "loaded_model": "target-m"}
            mod.fetch_models = lambda c, timeout=3.0: {"ok": True, "models": [{"id": "target-m"}, {"id": "old-m"}]}
            mod.post_load = lambda c, name: (True, "")
            mod.set_progress = lambda s: None
            orig_sleep = mod.time.sleep
            mod.time.sleep = lambda s: None
            ok3, msg3 = mod._do_switch_model(cfg)
            mod.time.sleep = orig_sleep
            mod.probe_model = orig_probe
            self.assertTrue(ok3, msg3)
            self.assertIn("target-m", msg3)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
