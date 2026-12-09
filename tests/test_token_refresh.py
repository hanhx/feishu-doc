import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS_DIR = os.path.join(ROOT_DIR, "scripts")
sys.path.insert(0, SCRIPTS_DIR)

import index


class _FakeResponse:
    def __init__(self, payload):
        self._raw = json.dumps(payload).encode("utf-8")

    def read(self):
        return self._raw

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


class TokenRefreshTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.cache_path = Path(self._tmp.name) / ".user_token_cache"

    def tearDown(self):
        self._tmp.cleanup()

    def write_cache(self, payload):
        self.cache_path.write_text(json.dumps(payload), encoding="utf-8")
        return self.cache_path.read_text(encoding="utf-8")

    def test_valid_cached_token_returns_without_network(self):
        self.write_cache({
            "access_token": "cached-access",
            "refresh_token": "cached-refresh",
            "expires_at": int(time.time()) + 3600,
        })
        with patch.object(index, "USER_TOKEN_CACHE", str(self.cache_path)), \
             patch.object(index.urllib.request, "urlopen") as urlopen:
            token = index.get_user_access_token("cli_test", "secret_test")
        self.assertEqual(token, "cached-access")
        urlopen.assert_not_called()

    def test_app_token_urlerror_preserves_cache_and_main_exits_without_login(self):
        original = self.write_cache({
            "access_token": "expired-access",
            "refresh_token": "valid-refresh",
            "expires_at": int(time.time()) - 10,
        })
        args = ["index.py", "read", "https://example.feishu.cn/docx/doc123"]
        stderr = io.StringIO()
        with patch.object(index, "USER_TOKEN_CACHE", str(self.cache_path)), \
             patch.object(sys, "argv", args), \
             patch.object(index, "get_config", return_value="placeholder"), \
             patch.object(index.urllib.request, "urlopen", side_effect=urllib.error.URLError("sandbox blocked")), \
             patch.object(subprocess, "run") as sub_run, \
             contextlib.redirect_stderr(stderr):
            with self.assertRaises(SystemExit) as ctx:
                index.main()
        self.assertEqual(ctx.exception.code, 1)
        self.assertEqual(self.cache_path.read_text(encoding="utf-8"), original)
        sub_run.assert_not_called()

    def test_refresh_transient_errors_preserve_cache(self):
        original = self.write_cache({
            "access_token": "expired-access",
            "refresh_token": "valid-refresh",
            "expires_at": int(time.time()) - 10,
        })

        def http_error(status, payload):
            fp = io.BytesIO(json.dumps(payload).encode("utf-8"))
            return urllib.error.HTTPError("https://open.feishu.cn", status, "err", {}, fp)

        scenarios = [
            urllib.error.URLError("network unreachable"),
            http_error(502, {"code": -1, "msg": "bad gateway"}),
            http_error(429, {"code": 429, "msg": "rate limited"}),
        ]
        for err in scenarios:
            with self.subTest(err=type(err).__name__):
                with patch.object(index, "USER_TOKEN_CACHE", str(self.cache_path)), \
                     patch.object(index.urllib.request, "urlopen", side_effect=[
                         _FakeResponse({"app_access_token": "app-tok"}),
                         err,
                     ]):
                    with self.assertRaises(index.TokenRefreshTransientError):
                        index.get_user_access_token("cli_test", "secret_test")
                self.assertEqual(self.cache_path.read_text(encoding="utf-8"), original)

    def test_expired_refresh_token_triggers_login_without_logout(self):
        original = self.write_cache({
            "access_token": "expired-access",
            "refresh_token": "expired-refresh",
            "expires_at": int(time.time()) - 10,
        })
        fp = io.BytesIO(json.dumps({"code": 20037, "msg": "refresh token expired"}).encode("utf-8"))
        responses = [
            _FakeResponse({"app_access_token": "app-tok"}),
            _FakeResponse({"code": 20037, "msg": "refresh token expired"}),
            _FakeResponse({"app_access_token": "app-tok"}),
            urllib.error.HTTPError("https://open.feishu.cn", 400, "Bad Request", {}, fp),
        ]

        # Direct API check for both HTTP 200 and HTTP 400 with code 20037
        for pair_idx in range(2):
            with self.subTest(variant=pair_idx), \
                 patch.object(index, "USER_TOKEN_CACHE", str(self.cache_path)), \
                 patch.object(index.urllib.request, "urlopen", side_effect=responses[pair_idx * 2:pair_idx * 2 + 2]), \
                 contextlib.redirect_stderr(io.StringIO()):
                token = index.get_user_access_token("cli_test", "secret_test")
                self.assertEqual(token, "")

        # main() launches login.py directly without calling `login.py logout`
        args = ["index.py", "read", "https://example.feishu.cn/docx/doc123"]
        with patch.object(index, "USER_TOKEN_CACHE", str(self.cache_path)), \
             patch.object(sys, "argv", args), \
             patch.object(index, "get_config", return_value="placeholder"), \
             patch.object(index.urllib.request, "urlopen", side_effect=[
                 _FakeResponse({"app_access_token": "app-tok"}),
                 _FakeResponse({"code": 20037, "msg": "refresh token expired"}),
             ]), \
             patch.object(subprocess, "run", return_value=subprocess.CompletedProcess(["python3"], 0)) as sub_run, \
             contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as ctx:
                index.main()
        self.assertEqual(ctx.exception.code, 0)
        self.assertEqual(sub_run.call_count, 1)
        cmd = sub_run.call_args.args[0]
        self.assertTrue(cmd[1].endswith("login.py"))
        self.assertNotIn("logout", cmd)
        self.assertEqual(self.cache_path.read_text(encoding="utf-8"), original)

    def test_refresh_success_atomically_updates_cache(self):
        self.write_cache({
            "access_token": "old-access",
            "refresh_token": "old-refresh",
            "expires_at": int(time.time()) - 10,
            "app_id": "cli_test",
            "app_secret": "secret_test",
        })
        with patch.object(index, "USER_TOKEN_CACHE", str(self.cache_path)), \
             patch.object(index.urllib.request, "urlopen", side_effect=[
                 _FakeResponse({"app_access_token": "app-tok"}),
                 _FakeResponse({
                     "code": 0,
                     "data": {
                         "access_token": "new-access",
                         "refresh_token": "new-refresh",
                         "expires_in": 7200,
                         "refresh_expires_in": 2592000,
                     },
                 }),
             ]):
            token = index.get_user_access_token("cli_test", "secret_test")

        self.assertEqual(token, "new-access")
        updated = json.loads(self.cache_path.read_text(encoding="utf-8"))
        self.assertEqual(updated["access_token"], "new-access")
        self.assertEqual(updated["refresh_token"], "new-refresh")
        self.assertGreater(updated["expires_at"], int(time.time()) + 7000)
        self.assertGreater(updated["refresh_expires_at"], int(time.time()) + 2500000)

    def test_lock_second_check_reuses_token_refreshed_by_peer(self):
        self.write_cache({
            "access_token": "expired-access",
            "refresh_token": "old-refresh",
            "expires_at": int(time.time()) - 10,
        })

        @contextlib.contextmanager
        def simulate_peer_refresh_before_lock():
            self.write_cache({
                "access_token": "peer-new-access",
                "refresh_token": "peer-new-refresh",
                "expires_at": int(time.time()) + 7200,
            })
            yield

        with patch.object(index, "USER_TOKEN_CACHE", str(self.cache_path)), \
             patch.object(index, "_token_cache_lock", simulate_peer_refresh_before_lock), \
             patch.object(index.urllib.request, "urlopen") as urlopen:
            token = index.get_user_access_token("cli_test", "secret_test")

        self.assertEqual(token, "peer-new-access")
        urlopen.assert_not_called()


if __name__ == "__main__":
    unittest.main()
