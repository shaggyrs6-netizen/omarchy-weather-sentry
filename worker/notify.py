"""Desktop notifications for official NWS warnings and watches (safety rule 5).

- Only an NWS warning or watch for a saved location may notify. Never an advisory,
  statement, outlook, ingredient or cancellation, never from stale or demo data.
- Each NWS message notifies once: a new alert, and again for each NWS update
  (an update is a new message with its own id). Sent ids are saved in
  notified.json, so a restart sends nothing again.
- The id is saved only after the helper exits 0. If sending fails it is retried
  on later passes, up to MAX_ATTEMPTS, because a missed warning is worse than a
  rare duplicate.
- Warnings are critical and get through Do Not Disturb and fullscreen windows;
  watches are normal and respect them.
- Text goes to omarchy-notification-send as separate arguments, never through a
  shell. The body is notification markup, so &, < and > are escaped and the
  daemon shows NWS wording exactly as sent.
"""

import subprocess
import time
from datetime import datetime
from pathlib import Path

from .state import read_local, write_local

APP_NAME = "Omarchy Weather Sentry"
# Warnings get through Do Not Disturb and fullscreen windows (Lee, 7 Dec 2026). Omarchy's
# daemon lets through critical alerts whose app name is "notify-send" (Delivery.js
# bypassesQuiet); tests/test_notify.py fails if that rule changes. Watches keep APP_NAME
# and so respect Do Not Disturb.
BREAKTHROUGH_APP_NAME = "notify-send"
HELPER = "omarchy-notification-send"
GLYPH = "\U000F0026"        # md-alert
# Fixed local assets only. Omarchy gives image-path priority over app icon lookup.
ICON_DIR = Path(__file__).resolve().parent / "icons"
EVENT_ICONS = {
    "Tornado Watch": "tornado-watch.png",
    "Tornado Warning": "tornado-warning.png",
    "Severe Thunderstorm Watch": "severe-thunderstorm-watch.png",
    "Severe Thunderstorm Warning": "severe-thunderstorm-warning.png",
}
MAX_ATTEMPTS = 3
KEEP_SECONDS = 14 * 86400
MAX_TEXT = 400


def _plain(text, limit=MAX_TEXT):
    """One line, no control characters, bounded."""
    text = "".join(" " if ord(c) < 32 or ord(c) == 127 else c for c in str(text or ""))
    return " ".join(text.split())[:limit]


def _escape_markup(text):
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def expires_at(alert):
    deadlines = []
    for key in ("ends", "expires"):
        value = alert.get(key)
        if value:
            try:
                deadlines.append(datetime.fromisoformat(value).timestamp())
            except (TypeError, ValueError, OverflowError):
                return 0
    return min(deadlines, default=None)


def is_active(alert, now):
    deadline = expires_at(alert)
    return alert.get("messageType") != "Cancel" and (deadline is None or deadline > now)


def candidates(snapshot, now, warnings=True, watches=True):
    """(alert, location) pairs that may notify, in location then NWS order."""
    if snapshot.get("demo"):
        return []
    out, seen = [], set()
    for loc in snapshot.get("locations") or []:
        layer = loc.get("alerts") or {}
        if layer.get("status") != "ok":
            continue
        for a in (layer.get("data") or {}).get("alerts") or []:
            aid = a.get("id")
            if not aid or aid in seen or not is_active(a, now):
                continue
            if (a.get("isWarning") and warnings) or (a.get("isWatch") and watches):
                seen.add(aid)
                out.append((a, loc))
    return out


def message(alert, loc, location_count):
    """argv for the helper. Headline: event (and place, when there are several)."""
    event = _plain(alert.get("event"), 120).lstrip("-") or "NWS alert"
    headline = f"{event} · {_plain(loc.get('name'), 40)}" if location_count > 1 else event
    body = _escape_markup(_plain(alert.get("headline") or alert.get("event")))
    if alert.get("isWarning"):
        app, urgency = BREAKTHROUGH_APP_NAME, "critical"
    else:
        app, urgency = APP_NAME, "normal"
    args = [HELPER, "--app-name", app, "-u", urgency, "-g", GLYPH]
    icon = EVENT_ICONS.get(alert.get("event"))
    if icon and (ICON_DIR / icon).is_file():
        args.extend(["--image", str(ICON_DIR / icon)])
    return args + [headline, body]


def send(argv):
    try:
        return subprocess.run(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, timeout=10, check=False).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def notify_new(directory, snapshot, now=None, warnings=True, watches=True, sender=send):
    """Send what has not been sent yet. Returns the ids sent this pass."""
    now = time.time() if now is None else now
    path = directory / "notified.json"
    record = read_local(path, {})
    sent = record.get("sent") if isinstance(record, dict) and isinstance(record.get("sent"), dict) else {}
    attempts = record.get("attempts") if isinstance(record, dict) and isinstance(record.get("attempts"), dict) else {}
    count = len(snapshot.get("locations") or [])
    done, changed = [], False
    current = candidates(snapshot, now, warnings, watches)
    live_ids = {a["id"] for a, _ in current}
    for aid in [k for k in attempts if k not in live_ids]:   # alert gone: stop retrying
        del attempts[aid]
        changed = True
    for alert, loc in current:
        aid = alert["id"]
        if aid in sent or attempts.get(aid, 0) >= MAX_ATTEMPTS:
            continue
        if sender(message(alert, loc, count)):
            sent[aid] = {"at": now, "event": _plain(alert.get("event"), 120), "location": loc.get("id")}
            attempts.pop(aid, None)
            done.append(aid)
        else:
            attempts[aid] = attempts.get(aid, 0) + 1
        changed = True
    # Forget ids after two weeks: NWS never reuses them, and the file stays small.
    for aid in [k for k, v in sent.items() if not isinstance(v, dict) or now - v.get("at", 0) > KEEP_SECONDS]:
        del sent[aid]
        changed = True
    if changed or not path.exists():
        write_local(path, {"schema": 1, "sent": sent, "attempts": attempts})
    return done
