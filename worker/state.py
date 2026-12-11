"""Private state, the worker lock, and the persisted request budget.

Patterns copied from Nearest Aircraft (nearest.py): state dir 0700 owned by us,
files 0600 written atomically, single-worker flock, the budget written to disk
*before* each request so reloads and crashes cannot cause a burst, backoff
20 s -> 10 min, and Retry-After always honoured.
"""

import fcntl
import json
import os
import stat
import tempfile
import time
from pathlib import Path

DEFAULT_STATE = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "weather-sentry"
BACKOFF_SECONDS = (20, 40, 80, 160, 320, 600)
MAX_STATE_BYTES = 25_000_000


def private_directory(directory):
    directory = Path(directory)
    if directory.is_symlink():
        raise ValueError("unsafe_state")
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    if directory.stat().st_uid != os.getuid():
        raise ValueError("unsafe_state")
    directory.chmod(0o700)
    return directory


def read_local(path, default=None, *, max_bytes=MAX_STATE_BYTES):
    """Read JSON we wrote ourselves. Anything odd (symlink, other owner, too big) -> default."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    except OSError:
        return default
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_size > max_bytes:
            return default
        chunks, size = [], 0
        while True:
            chunk = os.read(fd, 1 << 16)
            if not chunk:
                break
            size += len(chunk)
            if size > max_bytes:
                return default
            chunks.append(chunk)
        return json.loads(b"".join(chunks).decode("utf-8"))
    except (OSError, ValueError):
        return default
    finally:
        os.close(fd)


def write_local(path, data):
    path = Path(path)
    if path.is_symlink():
        raise ValueError("unsafe_state")
    fd, temp = tempfile.mkstemp(prefix=".write-", dir=path.parent)
    with os.fdopen(fd, "w") as f:
        os.fchmod(f.fileno(), 0o600)
        json.dump(data, f, allow_nan=False)
        f.write("\n")
        f.flush()
        os.fsync(f.fileno())
    os.replace(temp, path)


class WorkerLock:
    """Only one worker per state dir. acquire() returns False if another holds it."""

    def __init__(self, directory, filename="worker.lock"):
        self.path = Path(directory) / filename
        self.fd = None

    def acquire(self):
        self.fd = os.open(self.path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        try:
            fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except BlockingIOError:
            os.close(self.fd)
            self.fd = None
            return False

    def release(self):
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None


class Budget:
    """Per-source request budget persisted in budget.json.

    Each source has: nextAllowedAt, failures, httpStatus, day, count.
    `daily_caps` bounds requests per UTC day per source, as a last line of defence.
    """

    def __init__(self, directory, daily_caps):
        self.path = Path(directory) / "budget.json"
        self.daily_caps = daily_caps
        data = read_local(self.path, {})
        self.data = data if isinstance(data, dict) else {}

    def _entry(self, source):
        e = self.data.get(source)
        if not isinstance(e, dict):
            e = self.data[source] = {}
        return e

    def save(self):
        write_local(self.path, self.data)

    def allowed(self, source, now):
        return now >= self.next_allowed_at(source, now)

    def next_allowed_at(self, source, now):
        e = self._entry(source)
        next_at = float(e.get("nextAllowedAt", 0) or 0)
        day = time.strftime("%Y-%m-%d", time.gmtime(now))
        if e.get("day") == day and int(e.get("count", 0)) >= self.daily_caps.get(source, 1000):
            next_at = max(next_at, (int(now) // 86400 + 1) * 86400)
        return next_at

    def spend(self, source, now, interval, requests=1):
        """Book `requests` requests and the next normal refresh time. Saved before the request."""
        e = self._entry(source)
        day = time.strftime("%Y-%m-%d", time.gmtime(now))
        if e.get("day") != day:
            e["day"], e["count"] = day, 0
        e["count"] = int(e.get("count", 0)) + requests
        e["nextAllowedAt"] = max(float(e.get("nextAllowedAt", 0) or 0), now + interval)
        self.save()

    def success(self, source, next_allowed_at=None):
        e = self._entry(source)
        if next_allowed_at is not None:
            e["nextAllowedAt"] = next_allowed_at
        e["failures"] = 0
        e.pop("httpStatus", None)
        self.save()

    def failure(self, source, now, code, retry_after=0.0):
        """Back off 20 s, 40 s ... 10 min; never sooner than Retry-After."""
        e = self._entry(source)
        prev = e.get("failures")
        failures = min(len(BACKOFF_SECONDS), prev + 1) if isinstance(prev, int) and prev > 0 else 1
        delay = max(float(retry_after or 0), BACKOFF_SECONDS[failures - 1])
        e.update(failures=failures, httpStatus=code, nextAllowedAt=now + delay)
        self.save()
        return delay
