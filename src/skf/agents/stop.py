#!/usr/bin/env python3

import argparse
import sys
from pathlib import Path

from skf.agents.start import DEFAULT_LAB, attacker_node, kathara_connect, project_root


def die(message):
    print(f"[ERROR] {message}", file=sys.stderr)
    sys.exit(1)


def stop_command(node):
    return r"""
set -u

if [ -f /zombies_stop.py ]; then
    python3 /zombies_stop.py
elif [ -f /hostlab/__NODE__/zombies_stop.py ]; then
    python3 /hostlab/__NODE__/zombies_stop.py
else
    python3 - <<'PY'
import os
import socket
import threading

ZOMBIE_PORT = 9999
ZOMBIES_PATHS = (
    "/hostlab/__NODE__/zombies.txt",
    "/hostlab/zombies.txt",
    "/zombies.txt",
    "zombies.txt",
)

def find_zombies_file():
    for path in ZOMBIES_PATHS:
        if os.path.exists(path):
            return path
    return None

failed = []

def send_stop(ip):
    try:
        with socket.create_connection((ip, ZOMBIE_PORT), timeout=4) as sock:
            sock.sendall(b"STOP\n")
            reply = sock.recv(1024).decode(errors="ignore").strip()
    except Exception as exc:
        print(f"[ERROR] Zombie {ip} is unreachable: {exc}")
        failed.append(ip)
        return
    if reply.startswith("OK"):
        print(f"[OK] Zombie {ip}: {reply}")
    else:
        print(f"[ERROR] Zombie {ip} did not stop: {reply or 'no reply'}")
        failed.append(ip)

zombies_file = find_zombies_file()
if not zombies_file:
    print("[ERROR] zombies.txt not found")
    raise SystemExit(1)

with open(zombies_file, "r", encoding="utf-8") as file:
    zombies = [
        line.strip()
        for line in file
        if line.strip() and not line.strip().startswith("#")
    ]

if not zombies:
    print(f"[ERROR] {zombies_file} contains no zombie IP addresses")
    raise SystemExit(1)

print(f"[INFO] Sending STOP to zombies: {', '.join(zombies)}")

threads = []
for ip in zombies:
    thread = threading.Thread(target=send_stop, args=(ip,), daemon=True)
    thread.start()
    threads.append(thread)

for thread in threads:
    thread.join()

if failed:
    print(f"[ERROR] Stop failed on: {', '.join(failed)}")
    raise SystemExit(1)
print("[OK] Stop complete.")
PY
fi
""".replace("__NODE__", node)


def main():
    parser = argparse.ArgumentParser(description="Stop the Kathara zombie load.")
    parser.add_argument("--lab", default=DEFAULT_LAB)
    parser.add_argument("--attacker-node", help="controller node (default: the node with role attacker, else attacker)")
    args = parser.parse_args()

    root = project_root()
    lab_dir = root / "labs" / args.lab

    if not lab_dir.exists():
        die(f"Lab not found: {lab_dir}")

    attacker = args.attacker_node or attacker_node(lab_dir)
    rc, output = kathara_connect(lab_dir, attacker, stop_command(attacker))
    print(output)

    if rc != 0:
        sys.exit(rc)


if __name__ == "__main__":
    main()
