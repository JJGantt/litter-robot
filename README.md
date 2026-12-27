# litter-robot

Auto-resume watcher for the Litter-Robot 4 (Whisker), built on the unofficial
[`pylitterbot`](https://github.com/natekspencer/pylitterbot) API. It runs as an always-on
Fly worker and drives the box: it keeps the robot in Sleep Mode so the robot never cycles on
its own, fires the clean cycle itself after a visit, rescues the three ways the box gets stuck,
mirrors status to Supabase for the status hub, and colours a Govee closet light with what it
is doing.

## The three failures it fixes

All three come from the same flaky part — the LR4's weight scale, and they fail in opposite
directions, which is why each needs its own detector and why none of them can cover another.

**1. A stall mid-cycle.** The robot throws a false `CAT_SENSOR_INTERRUPTED` partway through a
clean cycle and the globe halts, open. The watcher waits `STALL_CONFIRM_SECONDS`, then sends
`shortResetPress` to resume, retrying on a spaced cadence until the cycle moves again. This happens
*a lot* — 70+ presses in a recent 9-day window.

The same halt is also what the robot does when a cat really walks in on a cycle, and the cloud's
scale reading cannot tell the two apart (it reads 0.0 with a cat on it). The one difference that
reaches the cloud is `isCatDetectPending`: the robot clears it as a cycle starts and raises it again
within seconds when a cat arrives. If it is up at any point during a stall, the watcher never presses
for that stall — the robot resumes on its own once the cat has left, and if it does not, the phone
gets the stuck alert instead. Across ~390 stalls since late August it rose in about a dozen, so the
false trips keep their rescue.

**2. A phantom weight on an idle box (loaded scale).** The scale drifts off zero — a nudge, a
foot caught on the mat, litter added, the drawer emptied — and the robot then believes a cat
is standing in it. `robotStatus` stays `ROBOT_IDLE`, so *nothing in `status` ever says
anything is wrong*. After 30 minutes the robot gives up and locks itself out — **blue light bar
with partial yellow flashing — and it stops cycling until someone presses Reset.** Whisker's own
fix for that light code is a short reset press, which re-zeroes the scale.

Detector 2 is built to tare it: on an idle box whose cloud weight has read non-zero continuously for
`SCALE_STUCK_SECONDS` (default 1800, the robot's own 30 minutes) and essentially **static** across
that window, it presses; if the reading wanders, it alerts instead. **It has never fired.** The cloud
weight (`weightSensor`) has read exactly 0 in every snapshot the watcher has logged — 4,967 from
2026-08-16 to 2026-11-02, 1,262 of them while the light bar showed a cat on the scale — so no episode
has ever begun, and in practice the lockout this failure ends in is caught by detector 3.

**3. The 30-minute lockout itself.** Whatever caused it, the robot shows `DC_CAT_DETECT_30M` and will
not cycle. Detector 2 cannot see it (the weight reads 0), and detector 1 wants a stalled mid-cycle
status where this one is `READY`. Without a third detector the box stays locked until a human
notices the light bar.

The watcher presses Reset once `DC_CAT_DETECT_30M` has held for `LOCKOUT_CONFIRM_SECONDS`
(default 120) on an idle box. The suffix carries the whole meaning: `DC_CAT_DETECT_30M` is the
lockout, while plain `DC_CAT_DETECT` is an ordinary cat standing on the scale and is never acted on.

The press is **not** made on evidence that the box is empty — nothing in the cloud gives that, and
the lockout means the robot sensed something for 30 minutes (on 2026-11-02 it flagged a visit while
locked out, and four presses did not clear it). What makes it safe is what a short reset does to a
parked globe: it clears the latch and does not start a cycle. Every one of the 71 presses logged
from 2026-08-27 to 2026-11-02 was followed within 5-83 s by `DCX_CONFIRM` / `DC_MODE_IDLE`, with the
status still `READY` or `DRAWER_FULL` and no cycle begun; two landed with `isCatDetectPending` up and
it stayed up, which it would not if a cycle had started. Clearing the latch does let a clean that is
owed (see "Drives cleaning" below) run afterwards. `test_lockout.py` states the lockout gates as
cases, and the deploy workflow runs it before it ships; `test_stall.py` does the same for failure 1.

## Litter-Robot 4 light codes worth knowing

The panel is the only place some of these states are ever reported. The full list is in
Whisker's [light codes guide](https://www.litter-robot.com/support/article/litter-robot-4-light-codes-guide/).

| Light bar | Means | Notes |
|---|---|---|
| **Solid purple** | Sleep Mode active | This is the normal resting colour here — the watcher deliberately keeps the robot asleep and fires cleans itself |
| **Blue, partial yellow flashing** | Scale triggered 30+ min (`DC_CAT_DETECT_30M`) | Failures 2 and 3 above. The box will not cycle. Reset zeroes the scale |
| **Blue flashing** | Waste drawer full | Empty it, then press Cycle — the reading only updates during a clean |
| **Blue with one yellow blink by the Connect button** | Wi-Fi lost / onboarding | Not a reset fix — re-run Update Network in the Whisker app |
| **Solid yellow** | Paused | |
| **Yellow round-robin** | Clean or Empty cycle running | |
| **Solid red** | Cat detected in the globe | |
| **Red, flashing yellow** | Globe jammed or overloaded | Motor stops |
| **Red and blue alternating** | The three laser curtain sensors need cleaning | |

## What else it does

- **Drives cleaning.** The robot is held in Sleep Mode (set once in the Whisker app) so it
  never auto-cycles. The robot's own cat-detect-pending flag marks the box dirty; `CLEAN_DWELL_S`
  after the last visit the watcher starts the cycle itself, and the cycle clears the flag. The
  live scale is never published to the cloud and the recorded pet weight covers only some visits,
  so the flag is the trigger and the weight record only refreshes the dwell. It refuses to cycle
  into a genuinely full drawer, and resumes once a clean measures the drawer below 80%.
  **After emptying a full drawer, press Cycle.** The robot measures the drawer only during the
  dump of a full clean cycle — emptying it, pressing Reset, or a cat-release motion (which the
  Whisker app also logs as "Clean Cycle Complete") leaves the old reading in place. While that
  reading is 90%+ the watcher will not start the clean that would correct it, so without a manual
  cycle the box sits uncleaned indefinitely.
- **Failsafes.** Alerts to the phone (APNs via the status hub) if the robot
  goes unreachable, drops out of sleep mode, fills its drawer, or gets a scale it cannot
  zero. A healthchecks.io ping, fed once per connection cycle, catches a dead watcher.
- **Reports to the ops responder** (health/responder). Every `*_error` event, and every failed write
  to `litter_events`, is reported there as an error (a stale DIY-scene reload, which keeps the last good
mapping, as an occurrence; so is a failed Whisker connection that is the first in a row, which the
  retry 10 s later heals: `connection_retry`, and only a second failure in a row is a `connection_error`),
  and the polling loop beats once per pass, so a hung
  `refresh()` goes quiet like a dead watcher. The reporter is the `ops-report` package
  (github.com/JJGantt/ops-report), pinned in `requirements.txt`; it needs the `OPS_TOKEN` and `OPS_URLS`
  Fly secrets.
- **Survives a half-open socket.** `refresh()` can return stale data with no error, so the whole Whisker connection is recycled
  every `RECONNECT_EVERY_S` and every call has a timeout.
- **Publishes status** to Supabase `device_status` for the hub's litter card, on any change and
  at least every `PUBLISH_SECONDS` (a timer alone left the card reading hours stale through a
  quiet stretch). The row's `data` carries what the WATCHER is doing — `driving`, `sleeping`,
  `clean_pending`, `clean_due_at`, `last_visit_at`, `last_clean_at`, `blocked`, `locked_out`,
  `scale_stuck`, `resetting`, `display_code` — because the robot's own `status` reads `READY`
  through a queued clean, a phantom weight and a lockout alike, and a card painting `status`
  alone shows an idle robot in every one of them. The two timestamps are seeded from
  `litter_events` on connect: episode state is memory-only, so a redeploy would otherwise blank
  them until the next cat.
- **Durable log.** Every meaningful event is mirrored to Supabase `litter_events` (the
  on-disk log is wiped by each Fly redeploy). The robot's raw `displayCode` — the light bar —
  is carried in the snapshot and logged on change, so what the panel was showing is
  recoverable after the fact.

## Camera gate — decided, not built yet

The pending flag (failure 1) only covers a cat that arrives *during* a stall. It cannot see a second
cat that walks in during the 15-minute dwell after a first one, because the flag is already up and
nothing changes. No robot command clears the flag without starting
a cycle (the LR4 command set is cleanCycle, shortResetPress, power, night light, panel lock,
brightness, clump time), so the robot alone cannot close it.

Decision: before every `drive_clean` and every stall `shortResetPress`, take a still
from a camera facing the box and have an LLM judge whether a cat is in or on it. If it sees a cat, or
the camera cannot be reached, the watcher refuses. About 10–20 checks a day, so no model training is
needed.

- **Camera:** a Tapo C100 (1080p, amazon.com/dp/B0866S3D82), replacing the Kasa camera below. It
  serves RTSP locally once a "camera account" is created in the Tapo app (Advanced settings);
  `rtsp://<user>:<pass>@<ip>:554/stream1` (main) or `/stream2` (sub), and
  `ffmpeg -rtsp_transport tcp -i <url> -frames:v 1 still.jpg` grabs one frame. Turn its firmware
  auto-update off once it works, because a firmware update is what closed the Kasa camera's stream.
- **Where the grab runs is open.** The watcher runs on Fly and the camera is on the home LAN, so Fly
  cannot reach it directly. Either something on the LAN (the Pi) grabs the still and serves it to the
  watcher, or the camera's RTSP is reached over a tunnel. Decide when building.
- **To start building:** the camera's LAN address and the camera-account username and password, supplied by the owner once it is set up.

Still open and separate from the camera: the cat-held stuck alert body is values only, pending
final wording (`TODO(copy)` in `litter_watcher.py`), and an untested idea is whether a powerOff/
powerOn clears `isCatDetectPending` without moving the globe — try it only with the flag up, the box
empty and someone watching.

## The Kasa camera on the box cannot be read locally

A Kasa camera on the home LAN faces the robot. It looks like the
camera gate a stall or clean could check, and the stream path every guide gives —
`https://<ip>:19443/https/stream/mixed`, Kasa email plus base64 password, the go2rtc `kasa://` source —
does not work on its firmware. Port 19443 (and 18443) accepts only TLS-PSK: every certificate cipher
is refused with a handshake failure by both OpenSSL and GnuTLS (ffmpeg), and a PSK offer gets
"unknown psk identity". 10443 speaks TP-Link's TPAP (`tpap request lack paramters`). Neither has a
public client, there is no RTSP (554) or ONVIF, and the legacy 9999 query gets no answer. Other owners
see the same on EC71 firmware 2.4.x (go2rtc issue #2521), likely from TP-Link's CVE-2026-9770 fix.
No project has published the PSK derivation or a Kasa cloud snapshot API; python-kasa PR #1592 (TPAP)
is the nearest lead and untested on cameras. The camera gate above uses a Tapo with RTSP instead.

## Config

Environment variables (see `.env-litter`, not committed). The safety-critical ones are documented in
[CLAUDE.md](CLAUDE.md); `SCALE_STUCK_SECONDS`, `STALL_CONFIRM_SECONDS` and `SCALE_STATIC_TOL` can be set
stricter than their defaults but not looser (the watcher refuses to start).

| Var | Default | Meaning |
|-----|---------|---------|
| `LITTER_USER` / `LITTER_PASS` | — | Whisker account credentials (required) |
| `SLOW_POLL_SECONDS` | 20 | Idle baseline poll interval (5 in `fly.toml`) |
| `FAST_POLL_SECONDS` | 1 | Poll interval while a cycle is active |
| `MAX_FAST_SECONDS` | 600 | Stop fast-polling after this long |
| `WEIGHT_THRESHOLD_LB` | 3.0 | Max weight treated as "no cat" |
| `RESET_RETRY_SECONDS` | 30 | Min gap between reset presses on a stall |
| `STALL_CONFIRM_SECONDS` | 60 | Stall must hold this long, with no cat flagged, before the first press |
| `SCALE_ZERO_TOL` | 0.2 | \|lb\| below this counts as a zeroed scale |
| `SCALE_STUCK_SECONDS` | 1800 | Non-zero scale on an idle box this long → auto-tare |
| `SCALE_STATIC_TOL` | 0.25 | Max peak-to-peak lb across that window to still call it a drift |
| `SCALE_RETRY_SECONDS` | 120 | Min gap between tare presses |
| `SCALE_ALERT_AFTER` | 3 | Failed tare presses before alerting a human |
| `DRIVE_CLEANING` | 1 | Master switch for firing cleans ourselves; off leaves the box idle |
| `CLEAN_DWELL_S` | 900 | Quiet time after the last visit before we fire a clean |
| `CLEAN_MIN_GAP_S` | 120 | Never re-fire a clean within this of the last one |
| `STUCK_ALERT_SECONDS` / `STUCK_REALERT_SECONDS` | 600 / 1800 | First alert on a stall, then how often to remind |
| `OFFLINE_ALERT_SECONDS` | 180 | Robot unreachable this long → high-priority alert |
| `DRAWER_FULL_PCT` / `LITTER_LOW_PCT` | 90 / 75 | Thresholds behind the drawer-full and litter-low alerts |
| `PUBLISH_SECONDS` | 600 | Refresh `device_status` at least this often |
| `RECONNECT_EVERY_S` | 600 | Recycle the Whisker connection this often |
| `LOG_DIR` | ./logs | Log directory |
| `SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY`, `SUPABASE_SVC_EMAIL` / `SUPABASE_SVC_PASSWORD` | — | The `litter` service login (`sbauth.py`; data-layer README § Service logins): reaches only `litter_events` and the robot's own `device_status` row (serial `LR4…`). Never the service key |

## Run

```
pip install -r requirements.txt
python litter_watcher.py
```

## Deploy (Fly.io)

Runs as an always-on worker (no public ports). Credentials live in Fly secrets.

**Shipping is CI's job.** Pushing anything but docs (`*.md`) or tests (`test_*.py`) to `main` runs `.github/workflows/deploy-watcher.yml`, which deploys to Fly and then
checks the log for a `startup` line — a green deploy only proves Fly accepted the release, not that
the watcher reconnected to the Whisker API. Trigger it by hand with:

```
gh workflow run deploy-watcher.yml -R JJGantt/litter-robot
```

That exists so a fix does not wait on a particular laptop being awake: the Fly deploy token lives in
the repo's `FLY_API_TOKEN` secret (app-scoped, minted with `fly tokens create deploy`), so any machine
that can push can ship. Neither the Pi nor the Mac needs `flyctl` for a normal deploy.

Doc-only pushes deliberately do **not** deploy — a restart drops the watcher's in-memory episode
state (a pending clean, a stall it is part-way through rescuing).

Secrets are still set with flyctl from a logged-in machine:

```
fly secrets set LITTER_USER=... LITTER_PASS=...
fly logs
```
