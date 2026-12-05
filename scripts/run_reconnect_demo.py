#!/usr/bin/env python3
"""Demonstrate stateful disconnect and reconnect (Sprint 5, section 2.2).

Starts server.py and two client.py processes on localhost, plays a few
turns, KILLS Bob's client mid-game (no goodbye message, like closing the
terminal window or losing the network), then re-runs client.py with the
same alias.  The server holds the game, Bob resumes where he left off, and
the game finishes.  Everything each program printed is saved to a log.

Usage (from the repository root):
  python3 scripts/run_reconnect_demo.py
  python3 scripts/run_reconnect_demo.py --port 9090 \
      --out logs/reconnect_log.txt
"""
import argparse
import os
import subprocess
import sys
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class Program:
    """A child process whose output is collected line by line."""

    def __init__(self, label, args, stdin_lines=None, keep_stdin=False):
        self.label = label
        self.lines = []
        self.proc = subprocess.Popen(
            [sys.executable, "-u"] + args, cwd=ROOT, text=True,
            stdin=subprocess.PIPE if stdin_lines is not None
            else subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        threading.Thread(target=self._pump, daemon=True).start()
        if stdin_lines is not None:
            self.proc.stdin.write("".join(x + "\n" for x in stdin_lines))
            self.proc.stdin.flush()
            if not keep_stdin:
                self.proc.stdin.close()

    def _pump(self):
        for line in iter(self.proc.stdout.readline, ""):
            self.lines.append(line.rstrip("\n"))

    def wait_for(self, text, count=1, timeout=15.0):
        """Block until `text` has appeared `count` times in the output."""
        end = time.time() + timeout
        while time.time() < end:
            if sum(text in line for line in self.lines) >= count:
                return True
            time.sleep(0.05)
        return False


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--out", default="logs/reconnect_log.txt")
    args = parser.parse_args()

    server = Program("SERVER", ["server.py", "-p", str(args.port)])
    if not server.wait_for("Listening on"):
        print("Server did not start; is the port already in use?")
        server.proc.kill()
        return 1

    common = ["client.py", "-i", "localhost", "-p", str(args.port)]
    # Alice's four moves are all queued up; she only reads one per turn.
    alice = Program("ALICE", common + ["-a", "Alice"], ["4"] * 4)
    alice.wait_for("Waiting for Player 2 to connect")
    # Bob has ONE move queued and keeps stdin open, so after playing it he
    # waits at the prompt for his second turn.
    bob1 = Program("BOB (first run)", common + ["-a", "Bob"], ["5"],
                   keep_stdin=True)
    bob1.wait_for("Your Turn", count=2)

    print("*** Killing Bob's client now (no DISCONNECT message) ***")
    bob1.proc.kill()
    bob1.proc.wait()
    alice.wait_for("Waiting for reconnect")
    time.sleep(1.0)  # the game sits paused for a moment

    print("*** Re-running client.py with the same alias: Bob ***")
    bob2 = Program("BOB (re-run)", common + ["-a", "Bob"], ["5", "5"])
    codes = []
    for prog in (alice, bob2):
        try:
            codes.append(prog.proc.wait(timeout=30))
        except subprocess.TimeoutExpired:
            prog.proc.kill()
            codes.append(-1)
    time.sleep(0.3)
    server.proc.terminate()
    server.proc.wait(timeout=5)
    time.sleep(0.2)

    out_path = os.path.join(ROOT, args.out)
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    lines = [
        "Connect Four - Sprint 5 stateful reconnect demonstration",
        f"Generated: {time.strftime('%Y-%m-%d %H:%M:%S')} "
        f"(localhost, port {args.port})",
        "Python " + sys.version.split()[0],
        f"Exit codes: Alice={codes[0]} Bob(re-run)={codes[1]} "
        f"Bob(first run)={bob1.proc.returncode} (killed on purpose)",
        "Scenario: Alice and Bob play; Bob's client is killed at his second",
        "turn; Bob re-runs client.py with the same alias and the game",
        "resumes with the same board, turn and scores.",
    ]
    for prog, title in (
            (alice, "CLIENT 1 SESSION (Alice, Player_1) - never restarted"),
            (bob1, "CLIENT 2 SESSION, FIRST RUN (Bob) - killed mid-game"),
            (bob2, "CLIENT 2 SESSION, SECOND RUN (Bob) - same alias"),
            (server, "SERVER LOG (note T16 drop, T17 reconnect)")):
        lines += ["", "=" * 70, title, "=" * 70]
        lines += [x for x in prog.lines if x.strip()]
    with open(out_path, "w", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")
    print("\n".join(lines))
    print(f"\nSaved to {out_path}")
    return 0 if codes == [0, 0] else 1


if __name__ == "__main__":
    sys.exit(main())
