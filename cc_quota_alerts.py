"""Quota notification transitions shared by the providers."""

import math


WARN = 90
CLEAR = 80
SOFT_MARGIN = 2
RESUME_DELAY = 15
PAUSE_NOTICE_COOLDOWN = 300


def valid_pct(value):
    return type(value) in (int, float) and math.isfinite(value)


def valid_sample(account, now=None, max_age=None):
    if any(account.get(key) for key in ("error", "stale", "login_required", "loading")):
        return False
    if max_age is None:
        return True
    ts = account.get("ts")
    return valid_pct(ts) and 0 <= now - ts <= max_age


def window_event(pct, previous):
    """Retain the reported level until a genuine drop re-arms the window."""
    if not valid_pct(pct):
        return None, previous
    if pct >= 100 and previous < 100:
        return "exhausted", 100
    if pct < CLEAR:
        return ("recovered" if previous >= 100 else None), 0
    if WARN <= pct < 100 and previous < WARN:
        return "warning", WARN
    return None, previous


def input_pause(pause, runtime):
    """Keep queued work gated until the process guard has actually resumed it."""
    if not pause.get("active") and not (pause.get("override") or pause.get("disconnected")) and runtime.get("notified"):
        return runtime.get("last_pause") or pause
    return pause
