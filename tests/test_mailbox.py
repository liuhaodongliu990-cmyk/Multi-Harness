import json
import subprocess
import time
import unittest
from concurrent.futures import ThreadPoolExecutor, TimeoutError
from contextlib import closing
from http.client import HTTPConnection
from harness_session import HOST, MAX_BODY
from harness_session.client import request
from service_case import ServiceCase


class MailboxTests(ServiceCase):

    def test_cli_conversation_survives_restart(self):
        message = self.cli("default", "send", "--as", "codex", "审阅工具", "请检查改动。")
        self.assertEqual(message["sender"], "codex")
        self.assertEqual(self.cli("unrelated", "inbox"), {"messages": [], "next_after": 0})
        inbox = self.cli("审阅工具", "inbox")
        self.assertEqual(inbox, {"messages": [message], "next_after": message["id"]})

        content = "已检查。\n第二行保留空格和表情 🧪  "
        reply = self.cli("审阅工具", "send", "codex", "-", stdin=content.encode("utf-8"))
        self.assertEqual(reply["text"], content)
        self.stop_server()
        self.start_server(self.port)
        self.assertEqual(self.cli("codex", "inbox")["messages"], [reply])
        self.assertEqual(self.cli("审阅工具", "inbox"), inbox)
        self.assertEqual(self.cli("审阅工具", "inbox", "--after", str(inbox["next_after"])),
                         {"messages": [], "next_after": message["id"]})

    def test_rejects_second_server_on_same_port(self):
        cmd, env = self.command("codex", "serve", "--db", str(self.db.with_name("other.sqlite3")))
        second = subprocess.run(cmd, env=env, capture_output=True, timeout=5)
        self.assertNotEqual(second.returncode, 0)

    def test_wait_wakes_for_recipient_and_preserves_concurrent_sends(self):
        def send(index):
            return request(self.port, "POST", "/messages", {
                "sender": f"tool-{index}", "recipient": "reviewer", "text": str(index),
            })

        with ThreadPoolExecutor(max_workers=5) as pool:
            waiting = pool.submit(request, self.port, "GET", "/messages?recipient=reviewer&wait=5", wait=5)
            request(self.port, "POST", "/messages", {"sender": "a", "recipient": "b", "text": "hello"})
            with self.assertRaises(TimeoutError):
                waiting.result(timeout=0.2)
            sent = list(pool.map(send, range(12)))
            first = waiting.result(timeout=2)["messages"]
        self.assertTrue(first)
        ordered = sorted(sent, key=lambda message: message["id"])
        self.assertEqual(len({message["id"] for message in ordered}), len(sent))
        self.assertEqual(first, ordered[:len(first)])
        self.assertEqual(self.cli("reviewer", "inbox")["messages"], ordered)

    def test_wait_timeout_preserves_cursor(self):
        start = time.monotonic()
        self.assertEqual(self.cli("idle", "inbox", "--wait", "1", "--after", "12"),
                         {"messages": [], "next_after": 12})
        self.assertGreaterEqual(time.monotonic() - start, 0.9)

    def test_cursor_continues_onto_next_page(self):
        sent = [self.api("POST", "/messages", {"sender": "a", "recipient": "b", "text": str(i)}) for i in range(101)]
        first = self.cli("b", "inbox")
        self.assertEqual(first["messages"], sent[:100])
        second = self.cli("b", "inbox", "--after", str(first["next_after"]))
        self.assertEqual(second, {"messages": sent[100:], "next_after": sent[-1]["id"]})

    def test_invalid_http_requests(self):
        for method, path, body, content_type, status in [
            ("GET", "/messages", None, "", 400),
            ("GET", "/messages?recipient=a&after=-1", None, "", 400),
            ("GET", "/messages?recipient=a&wait=61", None, "", 400),
            ("GET", "/unknown", None, "", 404),
            ("POST", "/messages", b"hello", "text/plain", 415),
            ("POST", "/messages", b"{", "application/json", 400),
            ("POST", "/messages", b'{"sender":"a","recipient":"b","text":" "}', "application/json", 400),
            ("POST", "/messages", b"x" * (MAX_BODY + 1), "application/json", 413),
        ]:
            with self.subTest(method=method, path=path, status=status):
                with closing(HTTPConnection(HOST, self.port, timeout=5)) as conn:
                    conn.request(method, path, body=body, headers={"Content-Type": content_type})
                    response = conn.getresponse()
                    self.assertEqual(response.status, status)
                    self.assertIn("error", json.loads(response.read()))
        self.assertEqual(self.cli("b", "inbox")["messages"], [])


if __name__ == "__main__":
    unittest.main()
