# Open work

Each of these changes when the robot is made to move, so each is a decision for the owner, not a cleanup.

- **`maybe_clean` never looks at the display code.** A clean can fire while the light bar shows
  `DC_CAT_DETECT` (a cat on the scale) or the 30-minute lockout. In 461 cleans none fired within 800 s of a
  `DC_CAT_DETECT`, and two fired while `DC_CAT_DETECT_30M` was up (2026-11-02 19:04Z, 6 s after a lockout
  press, and 2026-11-16 19:49Z, as the drawer was emptied). Both then stalled on `CAT_SENSOR_INTERRUPTED` and
  were pressed twice. Holding the clean while either code shows would have stopped both.
- **The stall dwell survives an outage.** `stuck_since` is not reset when the robot goes offline or the
  connection fails, so the first snapshot back can already satisfy `STALL_CONFIRM_SECONDS` and be pressed. The
  lockout and scale episodes are reset when it goes offline for exactly this reason.
- **A clean that is refused or never starts is reported and not fired again** until the next visit
  (`drive_clean_error`, `clean_not_started_error`). Firing it once more after `CLEAN_START_S` would cover it.
