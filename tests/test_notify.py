#!/usr/bin/env python3
"""Phase 3: notifications. Only NWS warnings and watches, once per NWS message, never
repeated on restart, never from stale or demo data, markup-safe."""

import copy
import json
import os
import stat
import sys
import tempfile
import unittest
from unittest.mock import patch
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
from test_worker import HOME, FakeFeed  # noqa: E402
from worker import notify, sentry  # noqa: E402
from worker import locations as saved  # noqa: E402

FIX = ROOT / "tests" / "fixtures" / "2026-12-06"
ONE_PM = datetime.fromisoformat("2026-12-06T13:00:00-06:00").timestamp()


def alert(aid, event, message_type="Alert", ends="2026-12-06T23:00:00-06:00", headline=None):
    return {"id": aid, "event": event, "messageType": message_type, "ends": ends,
            "headline": headline or f"{event} issued by NWS Nashville TN",
            "isWarning": event.endswith(" Warning"), "isWatch": event.endswith(" Watch")}


def snap(alerts, status="ok", name="Mount Juliet", extra_locations=0, demo=False):
    loc = {"id": "home", "name": name,
           "alerts": {"status": status, "data": {"alerts": alerts} if status == "ok" else None}}
    others = [{"id": f"p{i}", "name": f"Place {i}", "alerts": {"status": "ok", "data": {"alerts": []}}}
              for i in range(extra_locations)]
    s = {"schema": 2, "locations": [loc] + others}
    if demo:
        s["demo"] = {"label": "replay"}
    return s


class Recorder:
    def __init__(self, ok=True):
        self.calls, self.ok = [], ok

    def __call__(self, argv):
        self.calls.append(argv)
        return self.ok


class Tmp(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name) / "weather-sentry"
        self.dir.mkdir(mode=0o700)

    def tearDown(self):
        self.tmp.cleanup()


class OncePerMessage(Tmp):
    def test_warning_once_and_restart_sends_nothing(self):
        s = snap([alert("w1", "Flash Flood Warning")])
        first = Recorder()
        self.assertEqual(notify.notify_new(self.dir, s, ONE_PM, sender=first), ["w1"])
        self.assertEqual(len(first.calls), 1)
        # Restart: a new process reads notified.json from disk.
        again = Recorder()
        self.assertEqual(notify.notify_new(self.dir, s, ONE_PM + 300, sender=again), [])
        self.assertEqual(again.calls, [])
        self.assertEqual(stat.S_IMODE(os.stat(self.dir / "notified.json").st_mode), 0o600)

    def test_update_is_a_new_message_and_notifies_again(self):
        notify.notify_new(self.dir, snap([alert("w1", "Flash Flood Warning")]), ONE_PM, sender=Recorder())
        rec = Recorder()
        upd = alert("w2", "Flash Flood Warning", message_type="Update")
        self.assertEqual(notify.notify_new(self.dir, snap([upd]), ONE_PM + 600, sender=rec), ["w2"])

    def test_same_alert_at_two_places_notifies_once(self):
        a = alert("w1", "Tornado Warning")
        s = snap([a], extra_locations=1)
        s["locations"][1]["alerts"]["data"]["alerts"] = [a]
        rec = Recorder()
        notify.notify_new(self.dir, s, ONE_PM, sender=rec)
        self.assertEqual(len(rec.calls), 1)


class OnlyOfficialWarningsAndWatches(Tmp):
    def test_what_may_notify(self):
        alerts = [alert("a", "Flood Advisory"), alert("b", "Special Weather Statement"),
                  alert("c", "Hazardous Weather Outlook"), alert("d", "Tornado Warning", "Cancel"),
                  alert("e", "Flood Watch"), alert("f", "Severe Thunderstorm Warning")]
        rec = Recorder()
        self.assertEqual(notify.notify_new(self.dir, snap(alerts), ONE_PM, sender=rec), ["e", "f"])

    def test_urgency_follows_type(self):
        rec = Recorder()
        notify.notify_new(self.dir, snap([alert("w", "Tornado Warning"), alert("v", "Tornado Watch")]),
                          ONE_PM, sender=rec)
        urg = [c[c.index("-u") + 1] for c in rec.calls]
        self.assertEqual(urg, ["critical", "normal"])

    def test_stale_missing_demo_and_expired_never_notify(self):
        a = [alert("w1", "Tornado Warning")]
        for s in (snap(a, status="stale"), snap(a, status="missing"), snap(a, demo=True)):
            rec = Recorder()
            self.assertEqual(notify.notify_new(self.dir, s, ONE_PM, sender=rec), [])
            self.assertEqual(rec.calls, [])
        old = alert("w2", "Tornado Warning", ends="2026-12-06T12:00:00-06:00")
        self.assertEqual(notify.notify_new(self.dir, snap([old]), ONE_PM, sender=Recorder()), [])

    def test_settings_can_turn_types_off(self):
        s = snap([alert("w", "Tornado Warning"), alert("v", "Tornado Watch")])
        self.assertEqual(notify.notify_new(self.dir, s, ONE_PM, warnings=False, sender=Recorder()), ["v"])
        self.assertEqual(notify.notify_new(self.dir, s, ONE_PM, watches=False, sender=Recorder()), ["w"])


class Delivery(Tmp):
    def test_failed_send_retried_then_given_up(self):
        s = snap([alert("w1", "Tornado Warning")])
        bad = Recorder(ok=False)
        for _ in range(5):
            notify.notify_new(self.dir, s, ONE_PM, sender=bad)
        self.assertEqual(len(bad.calls), notify.MAX_ATTEMPTS)
        rec = json.loads((self.dir / "notified.json").read_text())
        self.assertNotIn("w1", rec["sent"])

    def test_failure_then_success_sends_once(self):
        s = snap([alert("w1", "Tornado Warning")])
        notify.notify_new(self.dir, s, ONE_PM, sender=Recorder(ok=False))
        ok = Recorder()
        notify.notify_new(self.dir, s, ONE_PM + 30, sender=ok)
        notify.notify_new(self.dir, s, ONE_PM + 60, sender=ok)
        self.assertEqual(len(ok.calls), 1)

    def test_old_ids_forgotten_after_two_weeks(self):
        notify.notify_new(self.dir, snap([alert("w1", "Tornado Warning", ends=None)]), ONE_PM, sender=Recorder())
        notify.notify_new(self.dir, snap([]), ONE_PM + 15 * 86400, sender=Recorder())
        self.assertEqual(json.loads((self.dir / "notified.json").read_text())["sent"], {})


class MessageText(unittest.TestCase):
    def test_argv_shape_and_verbatim_headline(self):
        a = alert("w", "Flash Flood Warning",
                  headline="Flash Flood Warning issued December 6 at 11:41AM CST until December 6 at 1:45PM CST by NWS Nashville TN")
        argv = notify.message(a, {"name": "Mount Juliet"}, 1)
        self.assertEqual(argv[:7], ["omarchy-notification-send", "--app-name", "notify-send",
                                    "-u", "critical", "-g", notify.GLYPH])
        self.assertEqual(argv[7], "Flash Flood Warning")
        self.assertEqual(argv[8], a["headline"])

    def test_four_bloodhound_images_preserve_delivery(self):
        for hazard in ("Tornado", "Severe Thunderstorm"):
            for kind in ("Watch", "Warning"):
                event = hazard + " " + kind
                with self.subTest(event=event):
                    a = alert("a", event, headline="Official text & timing")
                    argv = notify.message(a, HOME, 1)
                    name = event.lower().replace(" ", "-") + ".png"
                    icon = ROOT / "worker" / "icons" / name
                    self.assertEqual(argv[7:], ["--image", str(icon), event, "Official text &amp; timing"])
                    self.assertEqual(icon.read_bytes()[:8], b"\x89PNG\r\n\x1a\n")
                    app, urgency = (("notify-send", "critical") if kind == "Warning"
                                    else ("Omarchy Weather Sentry", "normal"))
                    self.assertEqual(argv[1:7], ["--app-name", app, "-u", urgency, "-g", notify.GLYPH])

    def test_missing_icon_keeps_warning_and_glyph(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(notify, "ICON_DIR", Path(tmp)):
            argv = notify.message(alert("a", "Tornado Warning"), HOME, 1)
        self.assertNotIn("--image", argv)
        self.assertEqual(argv[4:8], ["critical", "-g", notify.GLYPH, "Tornado Warning"])

    def test_only_exact_event_names_get_images(self):
        for event in ("Tornado Watch Update", "Flood Watch", "../Tornado Warning", "Tornado Warning "):
            self.assertNotIn("--image", notify.message(alert("a", event), HOME, 1))

    def test_watch_uses_own_name_and_respects_quiet(self):
        argv = notify.message(alert("v", "Tornado Watch"), {"name": "Home"}, 1)
        self.assertEqual(argv[1:5], ["--app-name", "Omarchy Weather Sentry", "-u", "normal"])

    def test_omarchy_still_lets_critical_notify_send_through_quiet(self):
        # Warnings rely on this rule in Omarchy's notification daemon. If Omarchy changes
        # it, warnings would be held silently under Do Not Disturb: fail loudly instead.
        delivery = Path("/usr/share/omarchy/shell/plugins/notifications/Delivery.js")
        if not delivery.exists():
            self.skipTest("Omarchy notification daemon not installed here")
        src = delivery.read_text()
        self.assertIn('return app === "notify-send" && Number(row.urgency) === CRITICAL', src)
        self.assertIn("if (bypassesQuiet(row)) return \"\"", src)
        self.assertEqual(notify.BREAKTHROUGH_APP_NAME, "notify-send")

    def test_place_named_when_several(self):
        argv = notify.message(alert("w", "Tornado Watch"), {"name": "Office"}, 2)
        self.assertEqual(argv[-2], "Tornado Watch · Office")

    def test_markup_and_option_injection_neutralised(self):
        a = alert("w", "--exec Tornado Warning", headline="<img src='https://example.invalid/x'> & <b>hi</b>\nline")
        argv = notify.message(a, {"name": "Home"}, 1)
        self.assertFalse(argv[7].startswith("-"))
        self.assertEqual(argv[8], "&lt;img src='https://example.invalid/x'&gt; &amp; &lt;b&gt;hi&lt;/b&gt; line")


class GateWithRealWorkerLoop(Tmp):
    """Plan doc Phase 3 gate: a simulated warning fires one notification; restart fires none."""

    def run_worker_once(self, sender, fetch):
        emitted = []
        self.snapshots = emitted

        def fake_emit(data):
            emitted.append(data)
            sentry.stopping = True        # stop after the first pass
        saved_emit, saved_now = sentry.emit, sentry.time.time
        sentry.emit, sentry.stopping = fake_emit, False
        sentry.time.time = lambda: ONE_PM
        try:
            self.assertEqual(sentry.worker(self.dir, sender=sender, fetch=fetch), 0)
        finally:
            sentry.emit, sentry.stopping, sentry.time.time = saved_emit, False, saved_now
        return emitted

    def test_gate(self):
        saved.set_slot(self.dir, 1, "Mount Juliet", HOME["lat"], HOME["lon"])
        warning = {"type": "FeatureCollection", "features": [{"properties": {
            "id": "urn:test:ffw-1", "status": "Actual", "messageType": "Alert", "event": "Flash Flood Warning",
            "headline": "Flash Flood Warning issued December 6 at 11:41AM CST by NWS Nashville TN",
            "severity": "Severe", "onset": "2026-12-06T11:41:00-06:00", "ends": "2026-12-06T13:45:00-06:00"}}]}
        first = Recorder()
        outlook_checks = []
        feed = FakeFeed()
        feed.alerts = warning

        def check_delivery_order(url, **kwargs):
            if "api.weather.gov" not in url and not outlook_checks:
                self.assertEqual(len(first.calls), 1, "warning must be sent before any outlook fetch")
                self.assertEqual(self.snapshots[0]["pill"]["text"], "Flash Flood Warning")
                self.assertEqual(self.snapshots[0]["locations"][0]["alerts"]["status"], "ok")
                outlook_checks.append(url)
            return feed(url, **kwargs)

        self.assertTrue(self.run_worker_once(first, check_delivery_order))
        self.assertTrue(outlook_checks)
        self.assertEqual(len(first.calls), 1)
        self.assertEqual(first.calls[0][7], "Flash Flood Warning")
        second = Recorder()                                  # the restart
        self.run_worker_once(second, feed)
        self.assertEqual(second.calls, [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
