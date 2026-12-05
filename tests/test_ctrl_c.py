"""Sprint 5: Ctrl+C is an abrupt drop, not a resignation.

The assignment's reconnect demo terminates a client with Ctrl+C and expects
the server to hold the seat.  So Ctrl+C must NOT send DISCONNECT (that is
what typing q does); it must just drop the connection.
"""
import socket
import threading
import unittest
from unittest import mock

import client


class CtrlCDropTests(unittest.TestCase):
    def run_interrupted_client(self):
        """Run client.main() with run() raising KeyboardInterrupt.

        Returns (exit_code, bytes_the_server_received, messages_printed).
        """
        listener = socket.socket()
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        port = listener.getsockname()[1]
        received = bytearray()

        def server_side():
            conn, _ = listener.accept()
            conn.settimeout(5)
            try:
                while True:
                    chunk = conn.recv(4096)
                    if not chunk:
                        break
                    received.extend(chunk)
            except OSError:  # a reset is exactly what we expect
                pass
            finally:
                conn.close()

        thread = threading.Thread(target=server_side, daemon=True)
        thread.start()

        def fake_run(self):
            self.my_id = "Player_1"  # as if we were mid-game
            raise KeyboardInterrupt

        printed = []
        with mock.patch.object(client.GameClient, "run", fake_run), \
                mock.patch.object(client, "say", printed.append):
            code = client.main(["-i", "127.0.0.1", "-p", str(port),
                                "-a", "Alice"])
        thread.join(5)
        listener.close()
        return code, bytes(received), printed

    def test_ctrl_c_sends_no_disconnect_frame(self):
        code, received, _ = self.run_interrupted_client()
        self.assertEqual(code, 130)
        self.assertNotIn(b"DISCONNECT", received)

    def test_ctrl_c_prints_the_rejoin_command(self):
        _, _, printed = self.run_interrupted_client()
        text = "\n".join(printed)
        self.assertIn("python3 client.py -i 127.0.0.1", text)
        self.assertIn("-a Alice", text)


if __name__ == "__main__":
    unittest.main()
