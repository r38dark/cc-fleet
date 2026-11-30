"""Own-quota pause of the existing native Codex process; profiles and sessions stay intact."""
import datetime
import json
import os
from pathlib import Path
import signal
import tempfile
import threading
import time

import cc_quota_alerts


def atomic(path, value):
    path=Path(path);path.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    fd,name=tempfile.mkstemp(dir=path.parent,prefix='.'+path.name+'.')
    try:
        with os.fdopen(fd,'w') as stream:
            json.dump(value,stream,ensure_ascii=False);stream.flush();os.fsync(stream.fileno())
        os.chmod(name,0o600);os.replace(name,path)
    finally:
        if os.path.exists(name):os.unlink(name)


def read(path, default=None):
    try:return json.loads(Path(path).read_text())
    except (OSError,ValueError):return default


def identity(pid):
    try:
        fields=Path('/proc/'+str(int(pid))+'/stat').read_text().rsplit(')',1)[1].split()
        return dict(pid=int(pid),start=fields[19],state=fields[0])
    except (OSError,ValueError,TypeError,IndexError):return None


def same(row):
    current=identity(row.get('pid'))
    return bool(current and current['start']==str(row.get('start')))


def processes(root):
    level=[str(root)];result=[]
    for _ in range(8):
        next_level=[]
        for pid in level:
            try:
                if Path('/proc/'+pid+'/comm').read_text().strip()=='codex':
                    row=identity(pid)
                    if row:result.append(dict(pid=row['pid'],start=row['start']))
                next_level+=Path('/proc/'+pid+'/task/'+pid+'/children').read_text().split()
            except OSError:continue
        level=next_level
    return result


def local_reset_time(ts):
    """Метка времени → «02:00» (сегодня) или «06.11 02:00»."""
    try:
        d = datetime.datetime.fromtimestamp(float(ts)).astimezone()
    except Exception:
        return ""
    return d.strftime("%H:%M") if d.date() == datetime.datetime.now().astimezone().date() else d.strftime("%d.%m %H:%M")


def limit_hold_text(lp, queued):
    """Одно сообщение на эпизод паузы Codex по лимитам: что исчерпано, когда сброс, что с очередью."""
    wins = ", ".join("окно " + n for n in lp.get("window_names") or []) or "сервис сообщил о лимите"
    at = local_reset_time(lp["resume_at"]) if lp.get("resume_at") else ""
    return (f"⏸ Codex на паузе по лимитам: {wins}" + (f", сброс в {at}" if at else "") + ". "
            + (f"сообщения ждут в очереди ({queued}) и уйдут сами после сброса." if queued else "новые сообщения подождут в очереди и уйдут сами после сброса.")
            + " /stop — очистить очередь.")


class Guard:
    def __init__(self, base, rotation, console, bridge):
        self.base=Path(base);self.rotation=rotation;self.console=console;self.bridge=bridge
        self.path=self.base/'codex_quota_runtime.json'
        self.marker=self.base/'profile_runtime/codex-quota-paused.json'
        self.grace=self.base/'profile_runtime/codex-quota-grace.json'
        self.state=read(self.path,{}) or {};self.lock=threading.RLock();self.finishing=False
    def active_windows(self):
        with self.lock:
            return list((self.state.get('last_pause') or {}).get('windows') or []) if self.state.get('notified') else []

    def input_pause(self, pause):
        with self.lock:
            return cc_quota_alerts.input_pause(pause, self.state)

    def fallback(self, value, override=False):
        with self.lock:
            previous=self.state.get('last_pause') or {}
        if previous.get('resume_at') and time.time()>previous['resume_at']+120:
            return dict(active=False,expired=True)
        if previous.get('active') and (not override or previous.get('hard')):
            return dict(previous,unknown=True)
        return value

    def _save(self):atomic(self.path,self.state)

    def _grace(self):
        value=read(self.grace,{}) or {}
        point=self.console.mark() if value else None
        if (point and point.get('turn') and point.get('turn')==value.get('turn')
                and str(self.console._pid())==str(value.get('screen_pid'))):return True
        self.grace.unlink(missing_ok=True);return False

    def tick(self):
        with self.lock:
            pause=self.rotation.limit_pause();rows=[r for r in read(self.marker,[]) or [] if same(r)]
            was=bool(self.state.get('notified'))
            self.finishing=False
            if pause.get('active'):
                self.state.pop('resume_pending_since', None)
                if pause.get('hard'):
                    self.state['hard_seen'] = True
                self.state['last_pause']={k:v for k,v in pause.items() if k not in ('label','resume_label','accounts')}
                if self._grace():
                    self.finishing=True;self._save();return
                if not rows:rows=processes(self.console._pid()) if self.console._pid() else []
                if rows:
                    atomic(self.marker,rows)
                    for row in rows:
                        try:
                            if same(row):os.kill(row['pid'],signal.SIGSTOP)
                        except ProcessLookupError:pass
                now = time.time()
                last_notice = self.state.get('last_pause_notice_at') or 0
                self.state['notified'] = True
                if not was and not pause.get('hard') and now - last_notice >= cc_quota_alerts.PAUSE_NOTICE_COOLDOWN:
                    self.state.update(pause_notice_sent=True, last_pause_notice_at=now)
                    self._save()
                    self.bridge._notice_async(limit_hold_text(pause, len(self.bridge.inputs)))
                else:
                    self._save()
                return
            if pause.get('unknown'):return
            override = bool(getattr(self.rotation, 'state', {}).get('pause_override'))
            if was and not (override or pause.get('disconnected')):
                now = time.time()
                if 'resume_pending_since' not in self.state:
                    self.state['resume_pending_since'] = now
                    self._save()
                    return
                if now - self.state['resume_pending_since'] < cc_quota_alerts.RESUME_DELAY:
                    return
            # Another owner can still hold the same process (the profile pause).
            profile_rows=read(self.base/'profile_runtime/codex-paused.json',[]) or []
            for row in rows:
                owned_elsewhere=any(r.get('pid')==row.get('pid') and str(r.get('start'))==str(row.get('start')) for r in profile_rows)
                try:
                    if same(row) and not owned_elsewhere and not self.console.PAUSED():os.kill(row['pid'],signal.SIGCONT)
                except ProcessLookupError:pass
            self.marker.unlink(missing_ok=True);self.grace.unlink(missing_ok=True)
            announce = self.state.get('pause_notice_sent') and not self.state.get('hard_seen')
            last_notice = self.state.get('last_pause_notice_at')
            retained = {'last_pause_notice_at': last_notice} if last_notice else {}
            if self.state != retained:
                self.state = retained
                self._save()
            if was and announce and not pause.get('disconnected'):
                self.bridge._notice_async('▶ Codex: пауза по лимитам снята. Работа и очередь продолжаются в той же беседе.')

    def public(self):
        rows=read(self.marker,[]) or []
        return dict(frozen=any(same(r) and (identity(r['pid']) or {}).get('state')=='T' for r in rows),
                    finishing_current=self.finishing,queued=len(self.bridge.inputs))
