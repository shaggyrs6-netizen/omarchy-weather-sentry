"""Offline CAP replay, using fictional events and a split county cancellation."""
import tempfile
import unittest
from pathlib import Path

from test_worker import FakeFeed, HOME, NOON
from worker import bulletins as cap
from worker.net import FeedError
from worker.sentry import refresh

REGION = {"county": "TNC189", "office": "KOHX"}
NOW = NOON + 660


def bulletin(action="NEW", county="TNC189", polygon="", minute="10", batch="a", part="001"):
    sig = "W" if polygon else "A"
    ident = "urn:oid:2.49.0.1.840.0." + batch * 40 + "." + part + ".1"
    filename = f"T_XOUS54_C_KWBC_2026120614{minute}00_{ident}-O-{action}-KOHX-TO-{sig}-0742.xml"
    stamp = f"2026-12-06T14:{minute}:00Z"
    xml = f"""<alert xmlns="{cap.NS[1:-1]}"><identifier>{ident}</identifier>
    <sender>w-nws.webmaster@noaa.gov</sender><sent>{stamp}</sent><scope>Public</scope>
    <status>Actual</status><msgType>Update</msgType><info><language>en-US</language>
    <event>{cap.EVENTS['TO-'+sig]}</event><effective>{stamp}</effective>
    <expires>2026-12-06T16:00:00Z</expires>
    <parameter><valueName>VTEC</valueName><value>/O.{action}.KOHX.TO.{sig}.0742.000000T0000Z-261206T1500Z/</value></parameter>
    <area><geocode><valueName>UGC</valueName><value>{county}</value></geocode>{polygon}</area>
    </info></alert>"""
    return filename, xml.encode()


class Archive(FakeFeed):
    def __init__(self, *files):
        super().__init__()
        self.files = dict(files)

    def __call__(self, url, **kwargs):
        if "/points/" in url:
            return {"properties": {"county": "https://api.weather.gov/zones/county/TNC189", "cwa": "OHX"}}
        if url.startswith(cap.BASE):
            self.calls.append(url)
            if url.endswith("ls-lt"):
                return ("total 50\n" + "".join("file " + f + "\n" for f in self.files)).encode()
            return self.files[url.split("/")[-1]]
        return super().__call__(url, **kwargs)


class Bulletins(unittest.TestCase):
    def test_split_cancellation_rebuilt_after_restart(self):
        feed = Archive(bulletin(minute="08"), bulletin("CAN", batch="b"),
                       bulletin("CON", "TNC037", batch="b", part="002"))
        self.assertFalse(cap.recent(feed, HOME, REGION, NOW)["items"])
        items = cap.recent(feed, HOME, dict(REGION, county="TNC037"), NOW)["items"]
        self.assertEqual([i["event"] for i in items], ["Tornado Watch"])
        self.assertEqual(items[0]["until"], NOON + 3600)

    def test_polygon_takes_precedence(self):
        feed = Archive(bulletin(polygon="<polygon>36,-87 37,-87 37,-86 36,-86 36,-87</polygon>"))
        self.assertEqual(cap.recent(feed, HOME, REGION, NOW)["items"][0]["event"], "Tornado Warning")
        self.assertFalse(cap.recent(feed, dict(HOME, lat=40), REGION, NOW)["items"])

    def test_stale_future_or_invalid(self):
        name, raw = bulletin()
        for at in (NOW + 301, NOW - 100):
            with self.assertRaises(FeedError):
                cap.recent(Archive(bulletin()), HOME, REGION, at)
        for bad in (b"<!DOCTYPE x>", b"<broken>", raw.replace(b"Actual", b"Test"),
                    raw.replace(b"Update", b"Cancel"), raw.replace(b"Public", b"Private")):
            with self.assertRaises(FeedError):
                cap.recent(Archive((name, bad)), HOME, REGION, NOW)
        self.assertFalse(cap.recent(Archive((name, raw.replace(b"T16:", b"T14:"))), HOME, REGION, NOW)["items"])

    def test_budget_and_archive_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            feed = Archive(bulletin())
            feed.alerts = {"features": []}
            def run(seconds):
                return refresh(Path(directory), [HOME], now=NOON + seconds, fetch=feed)
            run(0)
            run(90)
            feed.fail = {"/alerts": FeedError(502, 1200)}
            run(300)
            run(660)
            calls = len(feed.calls)
            run(690)
            self.assertEqual(len(feed.calls), calls)
            feed.files = {}
            layer = run(841)["locations"][0]["alerts"]
            self.assertNotIn("bulletins", layer["issue"])
            self.assertIsNone(layer["data"])

    def test_outage_then_recovery(self):
        with tempfile.TemporaryDirectory() as directory:
            feed = Archive(bulletin())
            feed.alerts = {"features": []}

            def run(seconds, loc=HOME):
                return refresh(Path(directory), [loc], now=NOON + seconds, fetch=feed)

            run(0)
            run(90)
            feed.fail = {"/alerts": FeedError(502)}
            run(300)
            self.assertFalse(any(url.startswith(cap.BASE) for url in feed.calls))
            snap = run(660)
            self.assertEqual(snap["pill"]["kind"], "nodata")
            layer = snap["locations"][0]["alerts"]
            self.assertIsNone(layer["data"])
            self.assertEqual(len(layer["issue"]["bulletins"]["items"]), 1)
            self.assertFalse(snap["notify"])
            self.assertNotIn("bulletins", run(670, dict(HOME, lat=40))["locations"][0]["alerts"].get("issue", {}))
            feed.fail = {}
            self.assertNotIn("issue", run(800)["locations"][0]["alerts"])
