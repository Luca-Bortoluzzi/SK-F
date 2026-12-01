"""The zombie agent copied into the lab containers (configs/*/zombie.py) and the host helpers that start and stop it."""

import importlib.util
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

from . import ROOT
from skf.agents import start, stop

AGENT = ROOT / "configs" / "attacker" / "zombie.py"


def load_agent():
    spec = importlib.util.spec_from_file_location("zombie_agent", AGENT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Target:
    """A local TCP server that accepts connections and keeps them open."""

    def __init__(self):
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(200)
        self.port = self.sock.getsockname()[1]
        self.open = []
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self):
        while True:
            try:
                conn, _ = self.sock.accept()
            except OSError:
                return
            self.open.append(conn)

    def close(self):
        self.sock.close()
        for conn in self.open:
            conn.close()


def wait_until(condition, timeout=3.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(0.05)
    return condition()


class ZombieAgentTest(unittest.TestCase):
    def setUp(self):
        self.agent = load_agent()
        self.target = Target()
        self.addCleanup(self.target.close)
        self.addCleanup(lambda: self.agent.handle_command("STOP"))

    def workers(self):
        return [thread for thread in threading.enumerate() if thread.name.startswith("zombie-worker")]

    def test_ping_answers_pong(self):
        self.assertEqual(self.agent.handle_command("PING\n"), "PONG\n")

    def test_attack_replies_started(self):
        self.assertEqual(self.agent.handle_command(f"ATTACK 127.0.0.1 {self.target.port} 2 30\n"), "STARTED\n")

    def test_stop_ends_the_running_load(self):
        self.agent.handle_command(f"ATTACK 127.0.0.1 {self.target.port} 3 60\n")
        self.assertTrue(wait_until(lambda: len(self.workers()) == 3), "the load did not start")

        self.assertEqual(self.agent.handle_command("STOP\n"), "OK stop\n")
        self.assertTrue(wait_until(lambda: not self.workers()), "workers still running after STOP")

    def test_new_attack_replaces_the_previous_load(self):
        self.agent.handle_command(f"ATTACK 127.0.0.1 {self.target.port} 3 60\n")
        self.agent.handle_command(f"ATTACK 127.0.0.1 {self.target.port} 2 60\n")
        self.assertTrue(wait_until(lambda: len(self.workers()) == 2), f"{len(self.workers())} workers, expected 2")

    def test_invalid_command_is_an_error_reply(self):
        self.assertTrue(self.agent.handle_command("HELLO\n").startswith("ERROR"))


class ZombieCopiesTest(unittest.TestCase):
    def test_every_copy_matches_the_attacker_one(self):
        reference = AGENT.read_bytes()
        for copy in sorted((ROOT / "configs").glob("*/zombie.py")):
            with self.subTest(copy=str(copy.relative_to(ROOT))):
                self.assertEqual(copy.read_bytes(), reference)


class ZombiesStopTest(unittest.TestCase):
    """The STOP sender that stop.py runs on the attacker node, against a fake zombie."""

    def run_sender(self, reply: bytes) -> subprocess.CompletedProcess:
        zombie = socket.socket()
        zombie.bind(("127.0.0.1", 0))
        zombie.listen(1)
        self.addCleanup(zombie.close)

        def answer():
            conn, _ = zombie.accept()
            with conn:
                conn.recv(1024)
                conn.sendall(reply)

        threading.Thread(target=answer, daemon=True).start()
        script = stop.stop_command("attacker")
        sender = script.split("<<'PY'\n", 1)[1].split("\nPY\n", 1)[0]
        sender = sender.replace("ZOMBIE_PORT = 9999", f"ZOMBIE_PORT = {zombie.getsockname()[1]}")
        with tempfile.TemporaryDirectory() as workdir:
            (Path(workdir) / "zombies.txt").write_text("127.0.0.1\n")
            return subprocess.run(
                [sys.executable, "-c", sender], cwd=workdir, capture_output=True, text=True, timeout=20
            )

    def test_acknowledged_stop_succeeds(self):
        result = self.run_sender(b"OK stop\n")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("[OK] Zombie 127.0.0.1", result.stdout)

    def test_rejected_stop_is_an_error(self):
        result = self.run_sender(b"ERROR invalid command\n")
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertIn("[ERROR] Zombie 127.0.0.1", result.stdout)
        self.assertNotIn("[OK] Zombie", result.stdout)


class ZombiesStartTest(unittest.TestCase):
    def test_default_source_is_the_lab_agent(self):
        self.assertEqual(start.DEFAULT_SOURCE, AGENT)


if __name__ == "__main__":
    unittest.main()
