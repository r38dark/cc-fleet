"""Remote quota protection and pause notifications, independent of auto handoff."""
import time
import threading

import cc_remote as R
import cc_avail
import cc_quota_alerts as quota_alerts

STATE_FILE = R.BASE + "/remote_limit_guard.json"
_deployed = {}
_policy_lock=threading.Lock()


def public():
    return R.jload(STATE_FILE, {})


def agent_limits(local, snapshot, remote, remote_pause=None, now=None):
    """Quota state for the single connected Claude, without account identifiers."""
    now = time.time() if now is None else now
    remote = remote or {}
    engine = "prod" if remote or local.get("remote") else "claude"
    pause = local.get("pause") or {}
    state = (remote_pause or {}) if engine == "prod" else pause
    threshold, cap = local.get("threshold", 90), local.get("weekly_cap", 99)
    if engine == "prod":
        row = next(iter(remote.values()), {})
        try:
            fresh = bool(row.get("online")) and 0 <= now - float(row.get("ts") or 0) <= 900
        except (ValueError, TypeError):
            fresh = False
        confirmed = all(state.get(k) for k in ("enabled", "applied", "blocked"))
    else:
        row = (snapshot.get("accounts") or {}).get(snapshot.get("active") or local.get("active"), {})
        fresh = not local.get("stale")
        confirmed = bool(state.get("active") and not state.get("override"))

    known_row = {}
    if fresh and not row.get("error") and row.get("plan") != "free":
        for key in ("five_hour", "seven_day"):
            window = row.get(key) or {}
            reset = cc_avail._ts(window.get("resets_at") or "")
            if quota_alerts.valid_pct(window.get("pct")) and (reset is None or now <= reset + 120):
                known_row[key] = window

    weekly_pause = bool(local.get("weekly_pause"))
    overridden = bool(pause.get("override_prod" if engine == "prod" else "override"))
    warning_cap = cap if weekly_pause else 100
    available, _, _ = cc_avail.availability(known_row, threshold, cap, now)
    if available:
        if not confirmed:
            return {}
        return {engine: dict(window="pause", pct=None, threshold=None, resume_at=state.get("resume_at") or 0,
                             waiting=True, override=False, can_override=False, hard=False)}

    hard = cc_avail.dead(known_row)
    windows = []
    for key, label, limit in (("five_hour", "5h", threshold), ("seven_day", "week", warning_cap)):
        window = known_row.get(key, {})
        value = window.get("pct")
        if value is not None and value >= (100 if overridden else limit):
            windows.append(dict(window=label, resume_at=cc_avail._ts(window.get("resets_at") or "") or 0))
    waiting = bool(windows)
    _, until, _ = cc_avail.availability(known_row, 100 if overridden else threshold,
                                        100 if overridden else warning_cap, now)
    if not waiting:
        _, until, _ = cc_avail.availability(known_row, threshold, warning_cap, now)
    week = (known_row.get("seven_day") or {}).get("pct")
    week_holds = week is not None and week >= (100 if overridden and hard else warning_cap)
    if not waiting and week is not None and week >= cap:
        week_holds = True
    return {engine: dict(window="week" if week_holds else "5h",
                         pct=week if week_holds else (known_row.get("five_hour") or {}).get("pct"),
                         threshold=cap if week_holds else threshold, resume_at=until or 0,
                         waiting=waiting, override=overridden, can_override=not hard, hard=hard, windows=windows)}


def policy(ns, row, enabled):
    cfg = ns["cfg"]()
    pause = R.jload(R.BASE + "/pause_state.json", {})
    return dict(enabled=bool(enabled), threshold=cfg.get("threshold", 90), weekly_cap=cfg.get("weekly_cap", 99),
                weekly_pause=bool(cfg.get("weekly_pause")), override=bool(pause.get("override_prod")),
                row={k: row[k] for k in ("five_hour", "seven_day", "ts", "error", "online") if k in row})


def tick(ns):
    import cc_remote_mode as M
    mode = M.mode()
    state = public()
    for mid, member in R.members().items():
        enabled = bool(mode.get("active") and mode.get("member") == mid)
        if not enabled and not (state.get(mid) or {}).get("enabled"):
            continue
        if M.busy():
            continue
        if mid not in _deployed:
            if not M.deploy_tools(member):
                continue
            _deployed[mid] = True
        row = R.cached().get(mid) or {}
        import json
        with _policy_lock:
            result = R.ctl(mid, "guard-config", inp=json.dumps(policy(ns, row, enabled)))
        if not result or not result.get("ok"):
            continue
        info = R.ctl(mid, "guard-status") or {}
        if enabled and info.get("running") and not info.get("applied"):
            # Only an idle, empty prompt and a verified session ID may be
            # reloaded. Busy sessions keep running until their next idle point.
            result = R.ctl(mid, "guard-reload", timeout=300) or {}
            info = R.ctl(mid, "guard-status") or {}
        if not info.get("ok"):
            continue
        previous = state.get(mid) or {}
        held = bool(enabled and info.get("applied") and info.get("ready", True) and info.get("blocked"))
        current = {k: info[k] for k in ("configured", "applied", "ready", "waiting", "reasons", "resume_at", "running") if k in info}
        now = time.time()
        fresh = info.get("sample_fresh",
                         row.get("online") and quota_alerts.valid_sample(row, now, max_age=900))
        hard = info.get("hard", any(
            quota_alerts.valid_pct((row.get(key) or {}).get("pct")) and row[key]["pct"] >= 100
            for key in ("five_hour", "seven_day")))
        numeric_alerts = ns["cfg"]().get("limit_alerts") is not False
        current.update(enabled=enabled, blocked=held, ts=now,
                       notified_blocked=bool(previous.get("notified_blocked")),
                       last_pause_notice_at=previous.get("last_pause_notice_at", 0))
        hard_seen = bool(previous.get("hard_seen") or (held and hard and numeric_alerts))
        current["hard_seen"] = hard_seen
        state[mid] = current
        # Let the common window monitor report hard exhaustion.
        if enabled and ns["cfg"]().get("pause_notify", True):
            label = member.get("label") or mid
            if held and fresh and not hard_seen and not current["notified_blocked"] and (
                    now - current["last_pause_notice_at"] >= quota_alerts.PAUSE_NOTICE_COOLDOWN):
                reasons = "; ".join(info.get("reasons") or [])
                delivered = ns["tg_notify"]("⏸ Claude (%s): пауза по лимитам. %s. Новые действия ждут сброса; беседа сохранена." % (label, reasons))
                current["notified_blocked"] = delivered is not False
                if current["notified_blocked"]:
                    current["last_pause_notice_at"] = now
            elif not held and info.get("applied") and info.get("ready", True) and fresh and (hard_seen or current["notified_blocked"]):
                pending = previous.get("resume_pending_since", now)
                current["resume_pending_since"] = pending
                if now - pending >= quota_alerts.RESUME_DELAY:
                    delivered = True
                    if current["notified_blocked"] and not hard_seen:
                        delivered = ns["tg_notify"]("▶ Claude (%s): лимит снова доступен, пауза снята. Ожидавшие действия могут продолжиться в той же беседе." % label)
                    if delivered is not False:
                        current.update(notified_blocked=False, hard_seen=False)
                        current.pop("resume_pending_since")
        if not enabled:
            current.update(notified_blocked=False, hard_seen=False)
    R.jsave(STATE_FILE, state)


def sync_policy(ns):
    """Apply a panel toggle to an already active remote guard without waking local Claude."""
    import cc_remote_mode as M
    import json
    mode=M.mode();mid=mode.get('member')
    if not mode.get('active') or mid not in R.members():return
    with _policy_lock:
        R.ctl(mid,'guard-config',inp=json.dumps(policy(ns,R.cached().get(mid) or {},True)))
