import asyncio
import json
import os
import socket
import subprocess
import sys
import unittest
from http.client import HTTPConnection
from unittest.mock import patch

from aiohttp import ClientSession, WSServerHandshakeError

from harness_session.client import client_host
from harness_session.here import choose_port
from service_case import SCRIPT, ServiceCase


class ListenTests(ServiceCase):
    def test_default_and_invalid_bind_address(self):
        self.assertIn(f"http://127.0.0.1:{self.port}", self.banner)
        self.assertNotIn("未启用身份验证", self.banner)
        cmd, env = self.command("lead", "serve", "--host", "127.0.0.1:8765", "--port", "0", "--db", str(self.db))
        result = subprocess.run(cmd, env=env, capture_output=True, timeout=5)
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn(b"Traceback", result.stderr)

    def test_cli_requires_a_concrete_local_address(self):
        for address in ("0.0.0.0", "::", "192.0.2.1"):
            with self.subTest(address=address), patch.dict(os.environ, MULTI_HARNESS_CONNECT_HOST=address):
                with patch("psutil.net_if_addrs", return_value={}), self.assertRaisesRegex(ValueError, "本机"):
                    client_host()

    def test_wildcard_matches_destination_and_preserves_origin_checks(self):
        self.stop_server()
        self.start_server(host="0.0.0.0")
        self.assertIn(f"http://0.0.0.0:{self.port}", self.banner)
        self.assertIn("未启用身份验证", self.banner)
        self.assertEqual(choose_port(None, {"port": 1, "db_path": str(self.db.resolve())}), self.port)
        self.cli("lead", "session", "demo", "create")

        async def check():
            host = f"127.0.0.2:{self.port}"
            origin = f"http://{host}"
            async with ClientSession() as client:
                async with client.get(origin + "/", headers={"Origin": origin}) as r:
                    self.assertEqual(r.status, 200)
                    self.assertIn("ws://" + host, r.headers["Content-Security-Policy"])
                for headers in ({"Host": f"other.invalid:{self.port}"}, {"Host": f"127.0.0.1:{self.port}"},
                                {"Origin": "http://other.invalid"}, {"Host": "127.0.0.2:1"}):
                    async with client.get(origin + "/api/projects", headers=headers) as r:
                        self.assertEqual(r.status, 403)
                url = f"ws://{host}/sessions/demo/ws?as=lead"
                async with client.ws_connect(url, origin=origin) as ws:
                    self.assertEqual((await ws.receive_json())["type"], "ready")
                    await ws.send_json({"type": "send", "text": "hello"})
                    frames = [await ws.receive_json(), await ws.receive_json()]
                    self.assertEqual({f["type"] for f in frames}, {"sent", "message"})
                with self.assertRaises(WSServerHandshakeError) as caught:
                    async with client.ws_connect(url, origin="http://other.invalid"):
                        pass
                self.assertEqual(caught.exception.status, 403)

        asyncio.run(asyncio.wait_for(check(), timeout=10))
        self.assertEqual(self.cli("lead", "session", "demo", "read")["messages"][0]["text"], "hello")

    def check_specific_host(self, host, authority):
        self.stop_server()
        self.start_server(host=host)
        self.assertIn(f"http://{authority}:{self.port}", self.banner)
        env = {**os.environ, "MULTI_HARNESS_CONNECT_HOST": host, "MULTI_HARNESS_PORT": str(self.port),
               "MULTI_HARNESS_INSTANCE": "test", "MULTI_HARNESS_STATE_DIR": str(self.db.parent)}

        def here(*args):
            return json.loads(subprocess.check_output([sys.executable, "-B", str(SCRIPT), "here", *args],
                                                       cwd=self.db.parent, env=env, timeout=10))

        here("create", "--project", "demo", "--as", "lead")
        self.assertEqual(here("dashboard")["url"], f"http://{authority}:{self.port}/?project=demo&as=lead")
        item = here("send", "local")
        self.assertEqual(here("connect", "--once")["message"], item)

    def test_specific_ipv4(self):
        self.check_specific_host("127.0.0.2", "127.0.0.2")

    @unittest.skipUnless(socket.has_ipv6, "IPv6 is unavailable")
    def test_ipv6_loopback(self):
        self.check_specific_host("::1", "[::1]")
        conn = HTTPConnection("::1", self.port, timeout=5)
        self.addCleanup(conn.close)
        conn.request("GET", "/")
        policy = conn.getresponse().getheader("Content-Security-Policy")
        self.assertIn("connect-src 'self';", policy)
        self.assertNotIn("ws://[", policy)
