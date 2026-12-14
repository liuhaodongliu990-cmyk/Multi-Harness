import asyncio
import json
import os
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path

from aiohttp import ClientSession, FormData

from harness_session.client import endpoint
from service_case import SCRIPT, ServiceCase


class TaskTests(ServiceCase):
    project = "task-test"

    def setUp(self):
        super().setUp()
        self.call("lead", "create", {})
        for name in ("worker", "other"):
            self.call(name, "join", {})

    def call(self, name, action, data=None, suffix=""):
        return self.api("GET" if data is None else "POST", endpoint(self.project, action, name) + suffix, data)

    def step(self, name, action, task_id=None, text="", **options):
        task = {"action": action}
        if task_id is not None:
            task["id"] = task_id
        if action == "create":
            task["title"] = options.pop("title", "检查任务")
        for key in ("auto", "expected"):
            if key in options:
                task[key] = options.pop(key)
        return self.call(name, "tasks", {"task": task, "text": text, **options})

    def test_full_cycle_retry_handoff_attachments_and_restart(self):
        dispatch = self.step("lead", "create", to="worker", key="a"*32)
        tid = dispatch["id"]
        self.assertEqual(dispatch["task"]["id"], tid)
        receipt = self.step("worker", "claim", tid, key="b"*32)
        self.step("worker", "begin", tid)
        path = self.db.parent / "成果.md"
        path.write_text("test result", encoding="utf-8")
        first = self.cli("worker", "session", self.project, "task", "submit", str(tid),
                         "请验收", "--text-file", str(path))
        self.assertEqual(first["to"], "lead")
        self.assertEqual(first["text"], f"任务 #{tid} 已交付。请验收")
        self.assertEqual(Path(first["attachments"][0]["path"]).read_bytes(), path.read_bytes())
        self.assertEqual(self.step("worker", "claim", tid, key="b"*32), receipt)
        with self.assertRaisesRegex(ValueError, "409"):
            self.step("worker", "begin", tid, key="b"*32)
        self.step("lead", "rework", tid, "请补验证")
        self.step("worker", "claim", tid)
        self.step("worker", "comment", tid, "已定位")
        self.call("lead", "handoff", {"to": "other"})
        second = self.step("worker", "submit", tid, "已完成")
        self.assertEqual(second["to"], "other")
        with self.assertRaisesRegex(ValueError, "403"):
            self.step("lead", "accept", tid)
        with self.assertRaisesRegex(ValueError, "409"):
            self.step("other", "accept", tid, expected=first["id"])
        accepted = self.step("other", "accept", tid, expected=second["id"])
        self.stop_server()
        self.start_server(self.port)
        detail = self.call("other", "tasks", suffix=f"&id={tid}")
        self.assertEqual((detail["state"], detail["reworks"], detail["latest_id"], detail["submission_id"]),
                         ("accepted", 1, accepted["id"], second["id"]))
        self.assertEqual(len(detail["events"]), 9)
        self.assertEqual(self.call("worker", "members")["acknowledged"], 0)
        self.assertEqual(self.call("other", "tasks", suffix="&state=assigned")["tasks"], [])

    def test_permissions_and_invalid_transitions_leave_no_messages(self):
        tid = self.step("lead", "create", to="worker")["id"]
        with self.assertRaisesRegex(ValueError, "403"):
            self.step("other", "claim", tid)
        with self.assertRaisesRegex(ValueError, "403"):
            self.step("worker", "create", to="other")
        with self.assertRaisesRegex(ValueError, "409"):
            self.step("lead", "accept", tid)
        with self.assertRaisesRegex(ValueError, "409"):
            self.step("worker", "submit", tid, "bad")
        with self.assertRaisesRegex(ValueError, "404"):
            self.call("other", "tasks", suffix=f"&id={tid}")
        self.assertEqual(len(self.call("lead", "messages")["messages"]), 1)
        self.assertEqual(self.call("other", "tasks")["tasks"], [])
        self.step("worker", "claim", tid)
        with self.assertRaisesRegex(ValueError, "400"):
            self.step("worker", "submit", tid)
        self.assertEqual(self.call("worker", "tasks")["tasks"][0]["state"], "claimed")

    def test_handoff_does_not_authorize_self_review(self):
        tid = self.step("lead", "create", to="worker")["id"]
        self.step("worker", "claim", tid)
        self.step("worker", "submit", tid, "完成")
        self.call("lead", "handoff", {"to": "worker"})
        with self.assertRaisesRegex(ValueError, "403"):
            self.step("worker", "accept", tid)
        self.call("worker", "handoff", {"to": "other"})
        self.step("other", "accept", tid)

    def test_dashboard_receipts_and_live_updates(self):
        async def run():
            prefix = f"http://127.0.0.1:{self.port}"
            async with ClientSession() as session, session.get(prefix + "/api/updates") as events:
                async def refresh():
                    self.assertEqual(await asyncio.wait_for(events.content.readuntil(b"\n\n"), 3),
                                     b"data: refresh\n\n")
                await refresh()
                root = self.step("lead", "create", to="worker")
                await refresh()
                tid = root["id"]
                detail = self.call("lead", "tasks", suffix=f"&id={tid}")
                self.assertFalse(detail["events"][0]["recipient_acknowledged"])
                self.call("worker", "ack", {"id": tid})
                await refresh()
                detail = self.call("lead", "tasks", suffix=f"&id={tid}")
                self.assertTrue(detail["events"][0]["recipient_acknowledged"])
                self.assertEqual(detail["state"], "assigned")
                async with session.get(prefix + "/") as page:
                    self.assertIn("任务看板", await page.text())
                    self.assertIn("frame-ancestors 'none'", page.headers["Content-Security-Policy"])
                for path in ("/assets/app.js", "/assets/app.css", "/assets/studio.js"):
                    async with session.get(prefix + path) as asset:
                        self.assertEqual(asset.status, 200)
        asyncio.run(run())

    def test_board_previews_are_bounded_and_follow_task_visibility(self):
        dispatch = self.step("lead", "create", text="验证" * 120, to="worker")
        task_id = dispatch["id"]
        card = self.call("worker", "tasks")["tasks"][0]
        self.assertEqual(card["description"], "验证" * 90)
        self.assertFalse(card["has_attachments"])
        self.step("worker", "claim", task_id)
        note = self.db.parent / "review.md"
        note.write_text("done")
        self.cli("worker", "session", self.project, "task", "submit", str(task_id), "--file", str(note))
        self.assertTrue(self.call("lead", "tasks")["tasks"][0]["has_attachments"])
        self.assertEqual(self.call("other", "tasks")["tasks"], [])

    def test_legacy_receipts_import_once_and_manual_claim(self):
        root = self.call("lead", "messages", {"text": "旧任务", "to": "worker"})
        tid = root["id"]
        self.call("worker", "messages", {"text": f"已领取任务 #{tid}", "to": "lead"})
        self.call("worker", "messages", {"text": f"任务 #{tid} 已交付。", "to": "lead"})
        self.stop_server()
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("DELETE FROM migrations")
        self.start_server(self.port)
        item = self.call("lead", "tasks", suffix=f"&id={tid}")
        self.assertEqual((item["state"], len(item["events"])), ("submitted", 3))
        self.stop_server()
        self.start_server(self.port)
        self.assertEqual(self.call("lead", "tasks", suffix=f"&id={tid}"), item)
        ordinary = self.call("lead", "messages", {"text": "给 worker 的新任务"})
        claimed = self.step("worker", "claim", ordinary["id"])
        self.assertEqual(claimed["task"]["id"], ordinary["id"])
        with self.assertRaisesRegex(ValueError, "403"):
            self.step("other", "claim", ordinary["id"])

    def test_workspace_cli_and_automatic_assignment(self):
        def here(actor, *args):
            env = {**os.environ, "MULTI_HARNESS_INSTANCE": actor, "MULTI_HARNESS_STATE_DIR": str(self.db.parent / "cli"),
                   "MULTI_HARNESS_PORT": str(self.port)}
            return json.loads(subprocess.check_output([sys.executable, "-B", str(SCRIPT), "here", *args],
                                                       cwd=self.db.parent, env=env, timeout=10))
        here("lead", "join", "--as", "lead", "--project", self.project)
        here("worker", "join", "--as", "worker")
        self.assertEqual(here("lead", "dashboard")["url"],
                         f"http://127.0.0.1:{self.port}/?project={self.project}&as=lead")
        with self.assertRaisesRegex(ValueError, "409"):
            self.step("lead", "create", auto=True)

        async def run():
            url = f"ws://127.0.0.1:{self.port}" + endpoint(self.project, "ws", "worker")
            async with ClientSession() as session, session.ws_connect(url) as ws:
                await ws.receive_json()
                row = here("lead", "task", "create", "自动分配", "--auto")
                self.assertEqual(row["to"], "worker")
                self.assertEqual((await ws.receive_json())["message"], row)
                self.assertEqual(here("worker", "task", "list", "--mine")["tasks"][0]["title"], "自动分配")
                with self.assertRaisesRegex(ValueError, "409"):
                    self.step("lead", "create", auto=True)
                here("worker", "task", "claim", str(row["id"]))
                self.assertEqual(here("worker", "status")["task_counts"], {"claimed": 1})
                self.assertEqual(here("lead", "task", "show", str(row["id"]))["state"], "claimed")
        asyncio.run(run())

    def test_browser_upload_download_and_visibility(self):
        async def run():
            prefix = f"http://127.0.0.1:{self.port}"
            async with ClientSession() as session:
                data = FormData()
                data.add_field("payload", json.dumps({"task": {"action": "create", "title": "Test"}, "to": "worker"}))
                raw = b"1234" * 50000
                data.add_field("file", raw, filename="文件.txt")
                url = prefix + endpoint(self.project, "tasks", "lead")
                async with session.post(url, data=data, headers={"X-Multi-Harness": "console"}) as resp:
                    self.assertEqual(resp.status, 201, await resp.text())
                    item = await resp.json()
                self.assertEqual(item["attachments"][0]["name"], "文件.txt")
                for actor, status in (("worker", 200), ("other", 403)):
                    url = prefix + endpoint(self.project, "attachment", actor) + f"&message={item['id']}&index=0"
                    async with session.get(url) as resp:
                        self.assertEqual(resp.status, status)
                        if status == 200:
                            self.assertEqual(await resp.read(), raw)
                            self.assertIn("attachment", resp.headers["Content-Disposition"])
                async with session.get(prefix + "/api/projects", headers={"Origin":"https://elsewhere.test"}) as resp:
                    self.assertEqual(resp.status, 403)
        asyncio.run(run())
