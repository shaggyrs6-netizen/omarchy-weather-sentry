"""HTTP GET through curl, with the limits proven in Nearest Aircraft.

- Fixed HTTPS hosts only (ALLOWED_HOSTS); the URL goes to curl on stdin, never argv.
- Response and header size caps, connect and total timeouts, no redirects.
- Retry-After is read (seconds or HTTP date) and returned on failure.
- curl dies with the worker (PR_SET_PDEATHSIG).
"""

import ctypes
import email.utils
import json
import os
import re
import signal
import subprocess
import time
from pathlib import Path
from urllib.parse import urlsplit

def _manifest_version():
    """The plugin's own version, so the User-Agent never drifts from manifest.json."""
    try:
        doc = json.loads((Path(__file__).resolve().parent.parent / "manifest.json").read_text())
        v = doc.get("version")
        return v if isinstance(v, str) and re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", v) else "0"
    except (OSError, ValueError):
        return "0"


VERSION = _manifest_version()
USER_AGENT = f"OmarchyWeatherSentry/{VERSION} (https://github.com/shaggyrs6-netizen)"
ALLOWED_HOSTS = {
    "api.weather.gov",
    "tgftp.nws.noaa.gov",
    "opengeo.ncep.noaa.gov",
    "basemap.nationalmap.gov",
    "www.spc.noaa.gov",
    "www.wpc.ncep.noaa.gov",
    "api.open-meteo.com",
    "mapservices.weather.noaa.gov",   # NWS HeatRisk (experimental), v2.3
}
MAX_BODY = 20_000_000   # SPC outlook GeoJSON can reach several MB
MAX_HEADERS = 65_536
PR_SET_PDEATHSIG = 1


class FeedError(Exception):
    """code: HTTP status, 0 = network/timeout, -1 = bad or oversized response."""

    def __init__(self, code, retry_after=0.0):
        super().__init__(f"feed error {code}")
        self.code = code
        self.retry_after = retry_after


def _arm_parent_death(worker_pid):
    def arm():
        libc = ctypes.CDLL(None, use_errno=True)
        if libc.prctl(PR_SET_PDEATHSIG, signal.SIGKILL, 0, 0, 0) != 0:
            os._exit(127)
        if os.getppid() != worker_pid:
            os._exit(127)
    return arm


def parse_retry_after(raw, now=None):
    """Seconds to wait from a Retry-After header value; 0 when absent or unreadable."""
    raw = (raw or "").strip()[:128]
    if not raw:
        return 0.0
    if raw.isdecimal():
        return float(raw)
    try:
        when = email.utils.parsedate_to_datetime(raw).timestamp()
    except (ValueError, TypeError, OverflowError):
        return 0.0
    return max(0.0, when - (time.time() if now is None else now))


def parse_response(raw):
    """Split curl --include output into (status, headers, body). Raises FeedError(-1)."""
    # Redirects are off and proxy CONNECT headers suppressed, so there is one header block.
    head_end = raw.find(b"\r\n\r\n")
    if head_end < 0 or head_end > MAX_HEADERS:
        raise FeedError(-1)
    header, body = raw[:head_end], raw[head_end + 4:]
    lines = header.split(b"\r\n")
    try:
        status = int(lines[0].split()[1])
    except (IndexError, ValueError):
        raise FeedError(-1) from None
    headers = {}
    for line in lines[1:]:
        if b":" in line:
            k, v = line.split(b":", 1)
            headers[k.strip().lower().decode("ascii", "ignore")] = v.strip().decode("latin-1")
    if len(body) > MAX_BODY:
        raise FeedError(-1)
    return status, headers, body


def get_json(url, accept=None, timeout=30, binary=False, prefix=None):
    """GET url and return parsed JSON, or the raw bytes when binary=True (KMZ files).
    Raises FeedError on any failure."""
    parts = urlsplit(url)
    if parts.scheme != "https" or parts.hostname not in ALLOWED_HOSTS:
        raise ValueError(f"host not allowed: {parts.hostname}")
    if any(c in url for c in '"\\\n\r'):
        raise ValueError("unsafe url")
    cmd = ["curl", "-q", "--silent", "--include", "--suppress-connect-headers",
           "--max-time", str(timeout), "--connect-timeout", "10",
           "--max-filesize", str(MAX_BODY), "--max-redirs", "0",
           "--user-agent", USER_AGENT, "--config", "-"]
    if prefix:
        cmd += ["--range", f"0-{prefix - 1}"]
    if accept:
        cmd += ["--header", f"Accept: {accept}"]
    try:
        proc = subprocess.run(cmd, input=f'url = "{url}"\n'.encode("ascii"),
                              capture_output=True, timeout=timeout + 5, check=False,
                              preexec_fn=_arm_parent_death(os.getpid()))
    except (OSError, subprocess.TimeoutExpired, UnicodeError):
        raise FeedError(0) from None
    if proc.returncode != 0 or not proc.stdout:
        raise FeedError(-1 if proc.returncode == 63 else 0)  # 63 = max-filesize exceeded
    status, headers, body = parse_response(proc.stdout)
    if prefix and len(body) > prefix:
        raise FeedError(-1)
    if prefix and status == 206:
        if (len(body) != prefix or not re.fullmatch(
                rf"bytes 0-{prefix - 1}/[0-9]+", headers.get("content-range", ""))):
            raise FeedError(-1)
    elif status != 200:
        raise FeedError(status, parse_retry_after(headers.get("retry-after")))
    if binary:
        return body
    try:
        return json.loads(body)
    except (ValueError, UnicodeError):
        raise FeedError(-1) from None
