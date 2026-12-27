# Open work

Each of these changes when the robot is made to move, so each is a decision for the owner, not a cleanup.

- **The stall dwell survives an outage.** `stuck_since` is not reset when the robot goes offline or the
  connection fails, so the first snapshot back can already satisfy `STALL_CONFIRM_SECONDS` and be pressed. The
  lockout and scale episodes are reset when it goes offline for exactly this reason.
- **A clean that is refused or never starts is reported and not fired again** until the next visit
  (`drive_clean_error`, `clean_not_started_error`). Firing it once more after `CLEAN_START_S` would cover it.

## Decided against

- **Holding a clean while the cat-sensor lockout shows.** The sensor's false triggers are what the watcher
  exists to get past, so a lockout never holds cleaning up: `check_lockout` presses Reset after 2 minutes and
  an owed clean still fires. `maybe_clean` ignores the display code on purpose. Of 461 cleans, two fired while
  `DC_CAT_DETECT_30M` was up (2026-11-02 19:04Z and 2026-11-16 19:49Z); both stalled on
  `CAT_SENSOR_INTERRUPTED` and were pressed. None fired within 800 s of a plain `DC_CAT_DETECT`.

## Found while checking the watchlist

- A cat spun on would be reported by nothing: the cloud's weight reads 0 with a cat on the scale.
  `catDetectPending` in a cycle is the field to judge by.
- A visit the robot never registers starts no clean, and nothing says so.
