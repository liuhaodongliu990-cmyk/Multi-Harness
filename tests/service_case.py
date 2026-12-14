import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from harness_session.client import request


SCRIPT = Path(__file__).resolve().parents[1] / "multi_harness.py"


class ServiceCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db = Path(folder.name) / "messages.sqlite3"
        self.start_server()
        self.addCleanup(self.stop_server)

    def start_server(self, port=0):
        self.server = subprocess.Popen([sys.executable, "-B", str(SCRIPT), "serve", "--port", str(port),
                                        "--db", str(self.db)], stderr=subprocess.PIPE)
        banner = self.server.stderr.readline()
        match = re.search(rb"127\.0\.0\.1:(\d+)", banner)
        if not match:
            self.stop_server()
            self.fail(f"Service startup failed: {banner!r}")
        self.port = int(match.group(1))

    def stop_server(self):
        self.server.terminate()
        self.server.communicate(timeout=10)

    def command(self, name, *args):
        env = {**os.environ, "MULTI_HARNESS_PORT": str(self.port), "MULTI_HARNESS_NAME": name,
               "PYTHONDONTWRITEBYTECODE": "1"}
        return [sys.executable, "-B", str(SCRIPT), *args], env

    def cli(self, name, *args, stdin=None):
        cmd, env = self.command(name, *args)
        proc = subprocess.run(cmd, cwd=self.db.parent, env=env, input=stdin, capture_output=True, timeout=10)
        self.assertEqual(proc.returncode, 0, proc.stderr.decode("utf-8"))
        return json.loads(proc.stdout)

    def api(self, method, path, data=None):
        return request(self.port, method, path, data)
