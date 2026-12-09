"""Supabase request headers for the watcher.

It signs in as the `litter` service user (data-layer README § Service logins), which reaches only
litter_events and the Litter-Robot's own device_status row, rather than holding the service key. Its Fly
secrets hold SUPABASE_URL, SUPABASE_PUBLISHABLE_KEY, SUPABASE_SVC_EMAIL and SUPABASE_SVC_PASSWORD. The
access token lasts an hour; headers() signs in again five minutes before it ends, so the always-on
watcher keeps working.
"""
import os
import time

import httpx

_token = {"value": None, "until": 0.0}


def configured() -> bool:
    return bool(os.environ.get("SUPABASE_SVC_EMAIL") and os.environ.get("SUPABASE_SVC_PASSWORD"))


def headers(extra: dict | None = None) -> dict:
    url = os.environ["SUPABASE_URL"].rstrip("/")
    pub = os.environ["SUPABASE_PUBLISHABLE_KEY"]
    if time.time() > _token["until"]:
        r = httpx.post(f"{url}/auth/v1/token", params={"grant_type": "password"},
                       headers={"apikey": pub, "Content-Type": "application/json"},
                       json={"email": os.environ["SUPABASE_SVC_EMAIL"],
                             "password": os.environ["SUPABASE_SVC_PASSWORD"]}, timeout=15)
        r.raise_for_status()
        body = r.json()
        _token["value"] = body["access_token"]
        _token["until"] = time.time() + int(body.get("expires_in", 3600)) - 300
    return {"apikey": pub, "Authorization": f"Bearer {_token['value']}", **(extra or {})}
