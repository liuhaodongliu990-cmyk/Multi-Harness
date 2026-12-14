import asyncio
import base64
import json
import sqlite3
import subprocess
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

from aiohttp import ClientSession, WSServerHandshakeError

from harness_session.client import endpoint
from harness_session.files import prepare
from service_case import ServiceCase


class ProjectTests(ServiceCase):
    project = "支付 Project"

    def call(self, actor, action, data=None, *, project=None, after=None):
        path = endpoint(project or self.project, action, actor, after)
        return self.api("GET" if data is None else "POST", path, data)

    def start_project(self):
        self.call("codex", "create", {})
        self.call("gemini", "join", {})

    def test_atomic_master_and_handoff(self):
        def create(i):
            actor = f"agent-{i}"
            try:
                self.call(actor, "create", {})
                return actor
            except ValueError as error:
                self.assertIn("409", str(error))
        with ThreadPoolExecutor(max_workers=5) as pool:
            winners = [actor for actor in pool.map(create, range(8)) if actor]
        self.assertEqual(len(winners), 1)
        master = winners[0]
        self.assertEqual(self.call(master, "create", {})["role"], "master")
        self.assertEqual(self.call("gemini", "join", {})["role"], "helper")
        with self.assertRaisesRegex(ValueError, "403"):
            self.call("gemini", "handoff", {"to": "gemini"})
        with self.assertRaisesRegex(ValueError, "403"):
            self.call(master, "handoff", {"to": "absent"})
        self.assertEqual(self.call(master, "handoff", {"to": "gemini"})["role"], "helper")
        info = self.call("gemini", "members")
        self.assertEqual([m["name"] for m in info["members"] if m["role"] == "master"], ["gemini"])
        self.assertEqual(self.call("gemini", "messages", {"text": "接手"})["role"], "master")
        with self.assertRaisesRegex(ValueError, "404"):
            self.call("stranger", "join", {}, project="absent")

    def test_visibility_idempotency_and_persistent_ack(self):
        self.start_project()
        self.call("third", "join", {})
        self.call("gemini", "create", {}, project="other")
        key = "a" * 32
        data = {"key": key, "text": "only gemini", "to": "gemini"}
        direct = self.call("codex", "messages", data)
        self.assertEqual(self.call("codex", "messages", data), direct)
        with self.assertRaisesRegex(ValueError, "409"):
            self.call("codex", "messages", {**data, "text": "different"})
        with self.assertRaisesRegex(ValueError, "403"):
            self.call("outsider", "messages", {"text": "x"})
        with self.assertRaisesRegex(ValueError, "403"):
            self.call("codex", "messages", {"to": "absent", "text": "x"})
        group = self.call("third", "messages", {"text": "全组可见"})
        self.assertEqual(self.call("third", "messages")["messages"], [group])
        self.assertEqual(self.call("gemini", "messages")["messages"], [direct, group])
        self.assertEqual(self.call("gemini", "messages", project="other")["messages"], [])
        with self.assertRaisesRegex(ValueError, "400"):
            self.call("third", "ack", {"id": direct["id"]})
        self.call("gemini", "ack", {"id": direct["id"]})
        self.stop_server()
        self.start_server(self.port)
        self.assertEqual(self.call("gemini", "messages")["messages"], [group])
        self.assertEqual(self.call("gemini", "messages", after=0)["messages"], [direct, group])

    def test_two_duplex_cli_clients_exchange_text_and_image(self):
        self.start_project()
        png = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII=")
        picture = self.db.parent / "截图.png"
        picture.write_bytes(png)
        report = self.db.parent / "检查.md"
        content = ("长文🧪\n" * 16000).encode()
        report.write_bytes(content)

        async def exchange():
            peers = []

            async def line(proc):
                raw = await asyncio.wait_for(proc.stdout.readline(), 8)
                self.assertTrue(raw, "WebSocket CLI exited before emitting a frame")
                return json.loads(raw)

            async def write(proc, data):
                proc.stdin.write(json.dumps(data).encode() + b"\n")
                await proc.stdin.drain()

            try:
                for actor, role in (("codex", "master"), ("gemini", "helper")):
                    cmd, env = self.command(actor, "session", self.project, "connect")
                    proc = await asyncio.create_subprocess_exec(*cmd, cwd=self.db.parent, env=env,
                                stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
                    peers.append(proc)
                    ready = await line(proc)
                    self.assertEqual((ready["type"], ready["role"]), ("ready", role))
                codex, gemini = peers
                await write(codex, {"type": "send", "to": "gemini", "text": "请检查截图"})
                received = (await line(gemini))["message"]
                self.assertEqual((received["sender"], received["text"]), ("codex", "请检查截图"))
                own_frames = [await line(codex), await line(codex)]
                self.assertEqual({frame["type"] for frame in own_frames}, {"sent", "message"})
                await write(gemini, {"type": "ack", "id": received["id"]})
                self.assertEqual((await line(gemini))["acknowledged"], received["id"])
                await write(gemini, {"type": "send", "text_file": str(report), "files": [str(picture)]})
                reply = (await line(codex))["message"]
                self.assertEqual(reply["role"], "helper")
                self.assertEqual({(await line(gemini))["type"], (await line(gemini))["type"]}, {"sent", "message"})
                return reply
            finally:
                async def stop(proc):
                    if proc.returncode is None:
                        await write(proc, {"type": "close"})
                    try:
                        await asyncio.wait_for(proc.wait(), 5)
                        _, err = await asyncio.wait_for(proc.communicate(), 5)
                    except asyncio.TimeoutError:
                        proc.kill()
                        await proc.communicate()
                        raise
                    self.assertEqual(proc.returncode, 0, err)
                errors = await asyncio.gather(*(stop(proc) for proc in peers), return_exceptions=True)
                for error in errors:
                    if isinstance(error, BaseException):
                        raise error

        reply = asyncio.run(exchange())
        picture.unlink()
        report.unlink()
        self.stop_server()
        self.start_server(self.port)
        replay = self.cli("gemini", "session", self.project, "connect", "--once")
        self.assertEqual(replay["message"], reply)
        text, image = reply["attachments"]
        self.assertEqual([text["kind"], image["kind"], image["mime"]], ["text", "image", "image/png"])
        self.assertEqual(Path(text["path"]).read_bytes(), content)
        self.assertEqual(Path(image["path"]).read_bytes(), png)

    def test_file_publication_waits_for_eof_and_cleans_failed_drafts(self):
        self.start_project()
        cmd, env = self.command("gemini", "session", self.project, "send", "--text-file", "-")
        proc = subprocess.Popen(cmd, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            proc.stdin.write(b"first\n")
            proc.stdin.flush()
            concurrent = self.call("codex", "messages", {"text": "其他成员仍可发送"})
            self.assertEqual(self.call("codex", "messages")["messages"], [concurrent])
            tail = b"x" * 200000
            raw, err = proc.communicate(input=tail, timeout=8)
            self.assertEqual(proc.returncode, 0, err)
            item = json.loads(raw)["attachments"][0]
            self.assertEqual(Path(item["path"]).read_bytes(), b"first\n" + tail)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.communicate()
        cmd, env = self.command("codex", "session", self.project, "send", "--file", str(self.db.parent / "missing"))
        self.assertNotEqual(subprocess.run(cmd, env=env, capture_output=True, timeout=8).returncode, 0)
        root = Path(self.call("codex", "members")["file_root"])
        self.assertEqual(list(root.glob(".draft-*")), [])
        for bad in ({"key": "../other", "text": "x"}, {"files": [{"name": "../secret"}]}, {"files": [{"name": "missing.png"}]}):
            with self.assertRaisesRegex(ValueError, "400"):
                self.call("codex", "messages", bad)
        self.assertEqual(len(self.call("gemini", "messages")["messages"]), 2)

    def test_websocket_replay_to_live_and_handshake(self):
        self.start_project()
        items = [self.call("codex", "messages", {"text": str(i)}) for i in range(103)]

        async def read():
            url = f"ws://127.0.0.1:{self.port}" + endpoint(self.project, "ws", "gemini")
            async with ClientSession() as session:
                for denied in (session.ws_connect(url, origin="https://other.invalid"),
                               session.ws_connect(url.replace("as=gemini", "as=outsider"))):
                    with self.assertRaises(WSServerHandshakeError) as caught:
                        async with denied:
                            pass
                    self.assertEqual(caught.exception.status, 403)
                async with session.ws_connect(url) as ws:
                    self.assertEqual((await ws.receive_json())["type"], "ready")
                    items.append(self.call("codex", "messages", {"text": "live"}))
                    for expected in items:
                        frame = await asyncio.wait_for(ws.receive_json(), 3)
                        self.assertEqual(frame["message"], expected)
                    await ws.send_json({"type": "send"})
                    self.assertEqual((await ws.receive_json())["type"], "error")
                    await ws.send_json({"type": "ack", "id": items[-1]["id"]})
                    self.assertEqual((await ws.receive_json())["acknowledged"], items[-1]["id"])
                    self.call("codex", "handoff", {"to": "gemini"})
                    self.assertEqual(await asyncio.wait_for(ws.receive_json(), 3),
                                     {"type": "master_changed", "master": "gemini", "role": "master"})
        asyncio.run(read())

    def test_file_commit_failure_and_retry_after_interruption(self):
        self.start_project()
        root = Path(self.call("gemini", "members")["file_root"])
        key = "b" * 32
        draft, archive = root / (".draft-" + key), root / key
        draft.mkdir(parents=True)
        (draft / "0.md").write_bytes(b"complete")
        data = {"key": key, "files": [{"name": "review.md", "as_text": True}]}
        with closing(sqlite3.connect(self.db)) as db:
            db.execute("""CREATE TRIGGER fail_insert BEFORE INSERT ON project_messages
                          BEGIN SELECT RAISE(ABORT, 'test write failure'); END""")
            with self.assertRaisesRegex(ValueError, "500"):
                self.call("gemini", "messages", data)
            self.assertTrue(draft.is_dir())
            self.assertFalse(archive.exists())
            self.assertEqual(self.call("codex", "messages")["messages"], [])
            db.execute("DROP TRIGGER fail_insert")
        # Reproduce termination after the rename but before the database commit.
        draft.rename(archive)
        self.stop_server()
        self.start_server(self.port)
        result = self.call("gemini", "messages", data)
        self.assertEqual(self.call("gemini", "messages", data), result)
        self.assertEqual(self.call("codex", "messages")["messages"], [result])
        self.assertEqual(Path(result["attachments"][0]["path"]).read_bytes(), b"complete")

    def test_concurrent_file_retries_share_one_published_message(self):
        self.start_project()
        key = "c" * 32
        root = Path(self.call("gemini", "members")["file_root"])
        source = self.db.parent / "work.txt"
        source.write_bytes(b"result")
        args = (root, "ready", None, [str(source)], "codex")
        with prepare(*args, key=key) as first, prepare(*args, key=key) as second:
            with ThreadPoolExecutor(max_workers=2) as pool:
                replies = list(pool.map(lambda payload: self.call("gemini", "messages", payload), [first, second]))
        self.assertEqual(replies[0], replies[1])
        self.assertEqual(self.call("codex", "messages")["messages"], replies[:1])
        self.assertEqual(list(root.glob(".draft-*")), [])
        self.assertEqual(Path(replies[0]["attachments"][0]["path"]).read_bytes(), b"result")
