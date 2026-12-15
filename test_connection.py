"""What a failed Whisker connection reports: the first in a row is an occurrence, the next an error."""
import asyncio
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path

HERE = Path(__file__).parent
os.environ["LOG_DIR"] = tempfile.mkdtemp(prefix="conn-test-")
calls = []
for name, attrs in (("httpx", {"AsyncClient": object, "Timeout": object}),
                    ("dotenv", {"load_dotenv": lambda *a, **k: None}),
                    ("pylitterbot", {"Account": object}),
                    ("ops_report", {"install": lambda *a, **k: None, "beat": lambda *a, **k: None,
                                    "report": lambda m, **k: calls.append(("error", m)),
                                    "occurrence": lambda m, **k: calls.append(("occurrence", m))})):
    mod = types.ModuleType(name)
    for k, v in attrs.items():
        setattr(mod, k, v)
    sys.modules[name] = mod

sys.path.insert(0, str(HERE))
import litter_watcher as lw   # noqa: E402


class ConnectionFailure(unittest.TestCase):
    def setUp(self):
        calls.clear()

    def test_first_failure_is_an_occurrence(self):
        lw.report_connection_failure(TimeoutError(), 1)
        self.assertEqual(calls, [("occurrence", "connection_error: TimeoutError")])

    def test_second_in_a_row_is_an_error(self):
        lw.report_connection_failure(TimeoutError(), 2)
        self.assertEqual(calls, [("error", "connection_error: TimeoutError")])


class ConnectTimeoutClosesSession(unittest.TestCase):
    def test_disconnect_runs_when_connect_times_out(self):
        closed = []

        class HangingAccount:
            async def connect(self, **k):
                await asyncio.sleep(10)

            async def disconnect(self):
                closed.append(True)

        lw.Account, lw.REFRESH_TIMEOUT = HangingAccount, 0.01
        os.environ.setdefault("LITTER_USER", "u")
        os.environ.setdefault("LITTER_PASS", "p")
        with self.assertRaises(asyncio.TimeoutError):
            asyncio.run(lw.run_once(None))
        self.assertEqual(closed, [True])
        self.assertFalse(lw._connected)


if __name__ == "__main__":
    unittest.main()
