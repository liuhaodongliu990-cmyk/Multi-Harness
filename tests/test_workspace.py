import json
import os
import shutil
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from queue import Queue
from unittest.mock import patch

import psutil

from harness_session.workspace import workspace_location
from service_case import SCRIPT, ServiceCase


class WorkspaceTests(ServiceCase):
    def setUp(self):
        super().setUp()
        self.root = self.db.parent / "购物 Project"
        (self.root / ".git").mkdir(parents=True)
        self.child = self.root / "src"
        self.child.mkdir()
        self.codex = {"CODEX_THREAD_ID": "codex-thread-one"}
        self.gemini = {"GEMINI_SESSION_ID": "gemini-chat-one"}

    def environment(self, identity):
        keys = {"CODEX_THREAD_ID", "CODEX_SESSION_ID", "GEMINI_SESSION_ID", "GEMINI_CLI",
                "MULTI_HARNESS_NAME", "MULTI_HARNESS_INSTANCE"}
        env = {k: v for k, v in os.environ.items() if k not in keys}
        env.update(MULTI_HARNESS_STATE_DIR=str(self.db.parent / "client"), MULTI_HARNESS_PORT=str(self.port))
        env.update(identity)
        if env["MULTI_HARNESS_PORT"] is None:
            del env["MULTI_HARNESS_PORT"]
        return env

    def here(self, identity, *args, cwd=None, error=None):
        proc = subprocess.run([sys.executable, "-B", str(SCRIPT), "here", *args],
                              cwd=cwd or self.child, env=self.environment(identity), capture_output=True, timeout=10)
        stderr = proc.stderr.decode("utf-8")
        if error:
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn(error, stderr)
            return
        self.assertEqual(proc.returncode, 0, stderr)
        return json.loads(proc.stdout)

    def listen(self, identity, *args):
        proc = subprocess.Popen([sys.executable, "-B", str(SCRIPT), "here", "start", *args],
                                cwd=self.child, env=self.environment(identity), stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        frames = Queue()

        def pump():
            for raw in proc.stdout:
                frames.put(json.loads(raw))
            frames.put(None)

        def close():
            if proc.poll() is None:
                proc.terminate()
            proc.wait(timeout=8)
            proc.stdout.close()
            proc.stderr.close()

        def receive():
            event = frames.get(timeout=12)
            if event is None:
                self.fail(proc.stderr.read().decode("utf-8"))
            return event

        self.addCleanup(close)
        threading.Thread(target=pump, daemon=True).start()
        return proc, receive

    def test_start_stream_status_stop_resume_and_nested_workspace(self):
        self.here(self.gemini, "create")
        past = self.here(self.gemini, "send", "historical")
        auto = {**self.codex, "MULTI_HARNESS_PORT": None}
        proc, receive = self.listen(auto)
        ready = receive()
        self.assertEqual((ready["type"], ready["as"], ready["port"]), ("ready", "codex", self.port))
        self.assertEqual(receive()["message"], past)
        self.assertEqual(self.here(auto, "start", cwd=self.root)["type"], "already_running")
        self.here(auto, "join", "--as", "other", error="here stop")
        self.here(self.gemini, "start", "--as", "codex", error="另一个实例")
        self.assertEqual(self.here(auto, "status")["pending_count"], 1)
        other_terminal = self.here(self.gemini, "status", "--as", "codex")
        self.assertEqual((other_terminal["as"], other_terminal["listening"]), ("codex", True))
        self.here(auto, "ack", str(past["id"]))
        own = self.here(auto, "send", "--to", "gemini", "own echo")
        self.assertEqual(receive()["message"], own)
        self.assertEqual(self.here(auto, "status")["pending_count"], 0)
        live = self.here(self.gemini, "send", "--to", "codex", "live")
        self.assertEqual(receive()["message"], live)
        self.here(self.gemini, "handoff", "codex")
        self.assertEqual(receive()["type"], "master_changed")
        status = self.here(auto, "status", cwd=self.root)
        self.assertTrue(status["listening"])
        self.assertEqual((status["role"], status["pending_count"], status["last_message_id"]),
                         ("master", 1, live["id"]))
        self.assertTrue(self.here(auto, "stop")["stopped"])
        self.assertEqual(proc.wait(timeout=6), 0)
        self.assertFalse(self.here(auto, "stop")["stopped"])
        self.assertFalse(self.here(auto, "status")["listening"])
        self.assertEqual(self.here(auto, "members")["acknowledged"], past["id"])
        resumed, receive = self.listen(auto)
        self.assertEqual(receive()["as"], "codex")
        self.assertEqual([receive()["message"], receive()["message"]], [own, live])
        self.assertTrue(self.here(auto, "stop")["stopped"])
        self.assertEqual(resumed.wait(timeout=6), 0)

    def test_stop_is_scoped_and_abandoned_listener_is_reclaimable(self):
        self.here(self.gemini, "create")
        second = {"CODEX_THREAD_ID": "another-codex"}
        first_proc, first = self.listen(self.codex)
        self.assertEqual(first()["as"], "codex")
        second_proc, other = self.listen(second)
        self.assertEqual(other()["as"], "codex-2")
        self.assertFalse(self.here(self.gemini, "stop")["stopped"])
        first_proc.kill()
        first_proc.wait(timeout=6)
        self.assertFalse(self.here(self.codex, "status")["listening"])
        restarted, ready = self.listen(self.codex)
        self.assertEqual(ready()["as"], "codex")
        self.assertTrue(self.here(self.codex, "stop")["stopped"])
        self.assertEqual(restarted.wait(timeout=5), 0)
        self.assertTrue(self.here(second, "status")["listening"])
        self.assertTrue(self.here(self.gemini, "stop", "--as", "codex-2")["stopped"])
        self.assertEqual(second_proc.wait(timeout=6), 0)

    def test_recover_same_service_and_keep_listener_cursor(self):
        self.here(self.gemini, "create")
        auto = {**self.codex, "MULTI_HARNESS_PORT": None}
        proc, receive = self.listen(auto)
        self.assertEqual(receive()["type"], "ready")
        sent = self.here(self.gemini, "send", "before restart")
        self.assertEqual(receive()["message"], sent)
        self.stop_server()
        self.addCleanup(self.stop_restored_server)
        self.assertEqual(receive()["type"], "reconnecting")
        self.assertEqual(receive()["type"], "ready")
        following = self.here(self.gemini, "send", "after restart")
        self.assertEqual(receive()["message"], following)
        self.assertTrue(self.here(auto, "stop")["stopped"])
        self.assertEqual(proc.wait(timeout=6), 0)
        self.assertEqual(self.here(auto, "read")["messages"], [sent, following])

    def stop_restored_server(self):
        # Only this test's auto-started process, pinned to its temporary database.
        for proc in psutil.process_iter(["name"]):
            if not (proc.info["name"] or "").lower().startswith("python"):
                continue
            try:
                if proc.cmdline()[1:] == ["-B", str(SCRIPT), "serve", "--port", str(self.port),
                                          "--db", str(self.db)]:
                    proc.terminate()
                    proc.wait(5)
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue

    def test_status_never_joins_or_creates_a_project(self):
        self.assertEqual(self.here(self.codex, "status")["state"], "not_joined")
        self.here(self.codex, "start", error="404")
        self.here(self.gemini, "create")
        self.assertEqual(self.here(self.codex, "status")["state"], "not_joined")
        self.assertEqual(len(self.here(self.gemini, "members")["members"]), 1)
        self.stop_server()
        self.assertEqual(self.here(self.gemini, "status")["service"], "offline")

    def test_rediscover_same_database_on_another_port(self):
        self.here(self.gemini, "create")
        self.here(self.codex, "join")
        self.stop_server()
        self.start_server()
        auto = {**self.codex, "MULTI_HARNESS_PORT": None}
        status = self.here(auto, "status")
        self.assertEqual((status["service"], status["port"]), ("online", self.port))
        self.assertEqual(self.here(auto, "members")["as"], "codex")

    def test_cold_start_recovers_custom_database(self):
        self.here(self.gemini, "create")
        item = self.here(self.gemini, "send", "on disk")
        self.stop_server()
        self.addCleanup(self.stop_restored_server)
        auto = {**self.codex, "MULTI_HARNESS_PORT": None}
        proc, receive = self.listen(auto)
        self.assertEqual(receive()["port"], self.port)
        self.assertEqual(receive()["message"], item)
        self.assertTrue(self.here(auto, "stop")["stopped"])
        self.assertEqual(proc.wait(timeout=5), 0)

    def test_install_skill_preserves_custom_instructions(self):
        args = [sys.executable, "-B", str(SCRIPT), "install-skill", "--dir", str(self.root)]
        installed = Path(json.loads(subprocess.check_output(args))["path"])
        installed.write_text("custom instructions", encoding="utf-8")
        proc = subprocess.run(args, capture_output=True, timeout=10)
        self.assertNotEqual(proc.returncode, 0)
        self.assertEqual(installed.read_text(encoding="utf-8"), "custom instructions")

    def test_delegate_before_helper_joins_then_reply_with_file(self):
        owner = self.here(self.codex, "create")
        self.assertEqual((owner["project"], owner["as"], owner["role"]), (self.root.name, "codex", "master"))
        self.assertEqual(Path(owner["workspace"]), self.root)
        task = self.here(self.codex, "send", "给 gemini：复查结算页")
        self.here(self.gemini, "read", error="403")
        helper = self.here(self.gemini, "join", cwd=self.root)
        self.assertEqual((helper["as"], helper["role"]), ("gemini", "helper"))
        self.assertEqual(self.here(self.gemini, "connect", "--once")["message"], task)
        self.here(self.gemini, "ack", str(task["id"]))
        (self.child / "报告.md").write_bytes(b"completed")
        reply = self.here(self.gemini, "send", "--to", "codex", "--text-file", "报告.md")
        self.assertEqual((reply["sender"], reply["to"]), ("gemini", "codex"))
        self.assertEqual(Path(reply["attachments"][0]["path"]).read_bytes(), b"completed")
        self.stop_server()
        self.start_server(self.port)
        self.assertEqual(self.here(self.codex, "connect", "--once", "--after", str(task["id"]))["message"], reply)
        self.assertEqual(self.here(self.gemini, "read")["messages"], [reply])
        self.here(self.codex, "handoff", "gemini")
        self.assertEqual(self.here(self.codex, "members")["role"], "helper")

    def test_nested_worktree_separate_checkout_and_remembered_alias(self):
        self.here(self.codex, "create", "--project", "shop", "--as", "lead")
        other = self.child / "checkout"
        other.mkdir()
        (other / ".git").write_text("gitdir: ../worktrees/checkout", encoding="utf-8")
        self.here(self.codex, "read", cwd=other, error="404")
        self.here(self.codex, "create", "--project", "docs", "--as", "editor", cwd=other)
        self.assertEqual(self.here(self.codex, "members", cwd=other)["as"], "editor")
        self.assertEqual(self.here(self.codex, "members")["as"], "lead")
        self.here(self.codex, "join", "--project", "docs", error="409")
        peer_root = self.db.parent / "另一份检出"
        peer_root.mkdir()
        self.here(self.gemini, "join", "--project", "shop", cwd=peer_root)
        (peer_root / "lib").mkdir()
        self.assertEqual(self.here(self.gemini, "members", cwd=peer_root / "lib")["project"], "shop")
        self.assertEqual(self.here(self.gemini, "members")["as"], "gemini")

    def test_concurrent_instances_reserve_unique_names_and_retry(self):
        self.here(self.codex, "create")
        identities = [{"GEMINI_SESSION_ID": f"parallel-{i}"} for i in range(3)]
        with ThreadPoolExecutor(max_workers=3) as pool:
            joined = list(pool.map(lambda identity: self.here(identity, "join"), identities))
        names = [value["as"] for value in joined]
        self.assertEqual(set(names), {"gemini", "gemini-2", "gemini-3"})
        for identity, name in zip(identities, names):
            self.assertEqual(self.here(identity, "join")["as"], name)
        inherited = {**identities[0], "MULTI_HARNESS_NAME": "codex"}
        self.assertEqual(self.here(inherited, "join")["as"], names[0])
        fresh = {"GEMINI_SESSION_ID": "new-chat", "MULTI_HARNESS_NAME": "codex"}
        self.assertEqual(self.here(fresh, "join")["role"], "helper")
        self.here({"CODEX_THREAD_ID": "parallel-codex"}, "create", error="409")
        self.assertEqual(self.here({"CODEX_THREAD_ID": "parallel-codex"}, "join")["role"], "helper")

    def test_explicit_instance_and_skill_root_without_git(self):
        work = self.db.parent / "non-git"
        skill_dir = work / ".agents/skills/multi-harness"
        skill_dir.mkdir(parents=True)
        (skill_dir / "SKILL.md").touch()
        child = work / "src"
        child.mkdir()
        identity = {"MULTI_HARNESS_INSTANCE": "custom-agent-process"}
        self.here(identity, "join", "--as", "helper", cwd=child, error="404")
        self.here(identity, "create", cwd=child, error="--as")
        owner = self.here({**identity, "MULTI_HARNESS_NAME": "lead"}, "create", cwd=child)
        self.assertEqual(Path(owner["workspace"]), work)
        self.assertEqual(self.here(identity, "members", cwd=work)["as"], "lead")
        cmd, env = self.command("old-agent", "session", work.name, "join")
        subprocess.run(cmd, env=env, capture_output=True, check=True)
        old = self.here(self.gemini, "join", "--as", "old-agent", cwd=work)
        self.assertEqual(old["as"], "old-agent")

    def test_gemini_process_identity_is_stable_across_child_shells(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("Node.js is required to exercise the Gemini CLI process layout")
        self.here(self.codex, "create")
        script = self.db.parent / "node_modules/@google/gemini-cli/bundle/gemini.js"
        script.parent.mkdir(parents=True)
        script.write_text("""
const { execFileSync } = require("node:child_process");
const [python, cli] = process.argv.slice(2);
function call(action) {
    const raw = execFileSync(python, ["-B", cli, "here", action], {encoding: "utf8"});
    return JSON.parse(raw).as;
}
console.log(JSON.stringify([call("join"), call("members")]));
""", encoding="utf-8")
        env = self.environment({"GEMINI_CLI": "1", "CODEX_THREAD_ID": "inherited-outer-chat"})

        def run_agent(_):
            output = subprocess.check_output([node, str(script), sys.executable, str(SCRIPT)], env=env,
                                             cwd=self.child, timeout=15)
            joined, remembered = json.loads(output)
            self.assertEqual(joined, remembered)
            return joined

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(set(pool.map(run_agent, range(2))), {"gemini", "gemini-2"})

    def test_conflicting_concurrent_workspace_setup_leaves_one_project(self):
        def claim(index):
            label = f"project-{index}"
            payload = {"cwd": str(self.root), "project": label, "as": f"master-{index}", "instance": str(index) * 64}
            try:
                return self.api("POST", "/workspace/create", payload)["project"]
            except ValueError as error:
                self.assertIn("409", str(error))
                return None
        with ThreadPoolExecutor(max_workers=2) as pool:
            projects = list(pool.map(claim, (1, 2)))
        self.assertEqual(projects.count(None), 1)
        rejected = projects.index(None) + 1
        with self.assertRaisesRegex(ValueError, "404"):
            self.api("POST", f"/sessions/project-{rejected}/join?as=helper", {})
        with self.assertRaisesRegex(ValueError, "400"):
            self.api("POST", "/workspace/resolve",
                     {"cwd": str(self.root), "root": str(self.child), "instance": "0" * 64})

    def test_user_level_skill_is_not_a_workspace_root(self):
        home = self.db.parent / "user"
        global_skill = home / ".agents/skills/multi-harness/SKILL.md"
        global_skill.parent.mkdir(parents=True)
        global_skill.touch()
        cwd = home / "code" / "project"
        cwd.mkdir(parents=True)
        with patch.object(Path, "home", return_value=home), patch.object(Path, "cwd", return_value=cwd):
            self.assertEqual(workspace_location(), {"cwd": str(cwd)})
