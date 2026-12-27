"""What happens when a command does not do its job: a press or clean the robot refuses, a clean that never
becomes a cycle, and an outside service that answers with an error. Each must reach the ops responder.

Run: python3 test_commands.py. Third-party imports are stubbed; nothing reaches a robot or the network."""
import asyncio
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path

HERE = Path(__file__).parent
os.environ["LOG_DIR"] = tempfile.mkdtemp(prefix="cmd-test-")
reports, requests = [], []
answer = {}   # what the stubbed HTTP client answers: status, body


class Resp:
    def __init__(self):
        self.status_code, self._body = answer.get("status", 200), answer.get("body", {})
        self.text = str(self._body)

    def json(self):
        return self._body

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


class Client:
    def __init__(self, **_k): pass
    async def __aenter__(self): return self
    async def __aexit__(self, *_a): return False

    async def post(self, url, json=None, **_k):
        requests.append((url, json))
        return Resp()

    async def get(self, url, **_k):
        requests.append((url, None))
        return Resp()


for name, attrs in (("httpx", {"AsyncClient": Client, "Timeout": object}),
                    ("dotenv", {"load_dotenv": lambda *a, **k: None}),
                    ("pylitterbot", {"Account": object}),
                    ("ops_report", {"install": lambda *a, **k: None, "beat": lambda *a, **k: None,
                                    "occurrence": lambda *a, **k: None,
                                    "report": lambda m, **k: reports.append(m)})):
    mod = types.ModuleType(name)
    for k, v in attrs.items():
        setattr(mod, k, v)
    sys.modules[name] = mod
sys.path.insert(0, str(HERE))
import litter_watcher as lw   # noqa: E402

DWELL = int(lw.CLEAN_DWELL_S)


class Robot:
    def __init__(self, accepts=True):
        self.accepts, self.cleans, self.resets = accepts, 0, 0

    async def start_cleaning(self):
        self.cleans += 1
        return self.accepts

    async def reset(self):
        self.resets += 1
        return self.accepts


def snap(status="READY", pending=True, display="DC_MODE_IDLE"):
    return {"status": status, "cycleState": None, "cycleStatus": None, "weight": 0.0, "catDetect": None,
            "drawerPct": 20, "litterPct": 0.9, "online": True, "is_sleeping": True, "catWeight": 12.0,
            "catDetectPending": pending, "displayCode": display}


class Case(unittest.TestCase):
    def setUp(self):
        reports.clear(), requests.clear(), answer.clear()

    def reported(self, event):
        return [r for r in reports if r.startswith(event + ":")]


class Cleans(Case):
    def drive(self, robot, after):
        """A visit, its dwell, then `after`: (seconds since the clean fired, snapshot) pairs."""
        w = lw.Watcher(robot)

        async def go():
            await w.maybe_clean(snap(pending=False), 0)
            await w.maybe_clean(snap(), 1)
            await w.maybe_clean(snap(), 1 + DWELL)
            for t, s in after:
                await w.maybe_clean(s, 1 + DWELL + t)
        asyncio.run(go())
        return w

    def test_a_refused_clean_is_reported(self):
        r = Robot(accepts=False)
        self.drive(r, [(20, snap()), (400, snap())])
        self.assertEqual(r.cleans, 1)
        self.assertEqual(len(self.reported("drive_clean_error")), 1)
        self.assertEqual(self.reported("clean_not_started_error"), [])

    def test_a_clean_that_never_starts_is_reported_once_and_not_fired_again(self):
        r = Robot()
        self.drive(r, [(t, snap()) for t in range(20, 2000, 20)])
        self.assertEqual(r.cleans, 1)
        self.assertEqual(len(self.reported("clean_not_started_error")), 1)

    def test_a_cycle_that_starts_reports_nothing(self):
        for started in (snap("CLEAN_CYCLE"), snap("CAT_SENSOR_INTERRUPTED"), snap(pending=False)):
            self.drive(Robot(), [(90, started), (400, snap(pending=False)), (800, snap(pending=False))])
            self.assertEqual(reports, [])


class Presses(Case):
    def test_a_refused_press_is_reported_on_every_path(self):
        async def stall(w):
            for t in (0, lw.STALL_CONFIRM_SECONDS + 1):
                await w.check_stall(snap("PAUSED", pending=False), t)

        async def lockout(w):
            for t in (0, lw.LOCKOUT_CONFIRM_SECONDS + 1):
                await w.check_lockout(snap(display="DC_CAT_DETECT_30M"), t)

        async def tare(w):
            for t in (0, lw.SCALE_STUCK_SECONDS + 1):
                await w.check_scale({**snap(), "weight": 4.0}, t)
        for path, event in ((stall, "reset_error"), (lockout, "lockout_reset_error"), (tare, "scale_tare_error")):
            for accepts in (False, True):
                reports.clear()
                r = Robot(accepts)
                asyncio.run(path(lw.Watcher(r)))
                self.assertEqual(r.resets, 1, event)
                self.assertEqual(len(self.reported(event)), 0 if accepts else 1, event)


class OutsideServices(Case):
    def setUp(self):
        super().setUp()
        for k, v in {"GOVEE_API_KEY": "k", "GOVEE_LIGHT_SKU": "s", "GOVEE_LIGHT_DEVICE": "d",
                     "HUB_NOTIFY_URL": "http://hub.invalid", "HUB_NOTIFY_TOKEN": "t",
                     "HEALTHCHECKS_URL": "http://hc.invalid"}.items():
            old = getattr(lw, k)
            setattr(lw, k, v)
            self.addCleanup(setattr, lw, k, old)
        lw._DIY_SCENES.clear()
        lw._DIY_SCENES.update({"Cycling": 1})

    def test_a_light_command_govee_refuses_is_reported(self):
        for a in ({"status": 429}, {"body": {"code": 400, "message": "device offline"}}):
            reports.clear(), answer.clear(), answer.update(a)
            asyncio.run(lw.set_closet_light("Cycling"))
            self.assertEqual(len(self.reported("light_error")), 1)

    def test_a_failed_light_read_never_turns_the_light_off_afterwards(self):
        for a in ({"status": 500}, {"body": {"code": 200, "payload": {"capabilities": []}}}):
            reports.clear(), answer.clear(), answer.update(a)
            state = asyncio.run(lw.get_light_state())
            self.assertIsNone(state)
            self.assertEqual(len(self.reported("light_read_error")), 1)
            requests.clear()
            asyncio.run(lw.apply_light_state(state))
            self.assertEqual(requests, [])

    def test_a_scene_renamed_in_the_app_is_reported(self):
        asyncio.run(lw.set_closet_light("Stuck"))
        self.assertEqual(len(self.reported("scene_missing_error")), 1)
        self.assertEqual(requests, [])

    def test_a_push_the_hub_refuses_is_reported_with_its_answer(self):
        answer.update(status=503, body="hub down")
        asyncio.run(lw.push_app("t", "b"))
        self.assertIn("503 hub down", self.reported("app_push_error")[0])

    def test_a_refused_dead_man_ping_is_reported(self):
        answer.update(status=404)
        asyncio.run(lw.heartbeat())
        self.assertEqual(len(self.reported("heartbeat_error")), 1)


if __name__ == "__main__":
    unittest.main()
