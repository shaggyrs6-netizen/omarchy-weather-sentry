"""Offline radar service tests. Requests never use real locations or live hosts."""
import math
from pathlib import Path
import struct
import sys
import tempfile
import time
import unittest
from unittest import mock
from urllib.parse import parse_qs, urlsplit
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from worker import radar, state, locations, net

POINT = dict(id="home", lat=39.74, lon=-104.99, name="Denver")


def png(rgb):
    def chunk(name, content):
        raw = name + content
        return struct.pack(">I", len(content)) + raw + struct.pack(">I", zlib.crc32(raw))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 840, 480, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress((b"\0" + bytes(rgb)*840)*480)) + chunk(b"IEND", b""))


def fake_get(url, **kwargs):
    if url == radar.CAPS:
        now = int(time.time()) - 15
        values = ",".join(time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now-i*120)) for i in range(60))
        return f'<WMS><Dimension name="time">{values}</Dimension></WMS>'.encode()
    return png([60, 110, 140] if url.startswith(radar.MAP) else [25, 90, 110])


def seed(directory):
    directory = state.private_directory(directory)
    locations.save(directory, [POINT])
    cache = state.private_directory(directory / "radar")
    with mock.patch.object(net, "get_json", fake_get):
        radar.run(cache, POINT, 140, 30, lambda data: None)
    # Even if a test takes longer than the catalog TTL or changes zoom, stay offline.
    budget = state.Budget(cache, radar.LIMITS)
    for key in radar.LIMITS:
        budget.spend(key, time.time(), 86400)


class Radar(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name)
        self.data = []

    def fetch(self, point=POINT):
        radar.run(self.directory, point, 140, 30, self.data.append)

    def test_pin_and_alignment(self):
        box, pin = radar.bounds(39.74, -104.99, 140)
        a,b,c,d = map(int, box.split(","))
        self.assertAlmostEqual(a+pin[0]*(c-a), 6378137*math.radians(-104.99))
        self.assertAlmostEqual(d-pin[1]*(d-b), 6378137*math.asinh(math.tan(math.radians(39.74))))
        self.assertAlmostEqual((c-a)/(d-b), 7/4)
        for url in radar.image_urls(box, "2026-12-17T00:00:00Z"):
            self.assertIn(urlsplit(url).hostname, net.ALLOWED_HOSTS)
            self.assertEqual(parse_qs(urlsplit(url).query)["bbox"], [box])
            self.assertNotIn(POINT["name"], url)

    def test_imagery_and_local_towns(self):
        box, _ = radar.bounds(36.19, -86.52, 140)
        self.assertIn("/USGSImageryOnly/", radar.image_urls(box, "")[0])
        towns = radar.towns(box)
        self.assertEqual(towns[0]["name"], "Nashville")
        self.assertTrue(all(0 < t["x"] < 1 and 0 < t["y"] < 1 for t in towns))

    def test_samples_are_ordered_bounded_and_include_latest(self):
        times = radar.catalog(fake_get(radar.CAPS), time.time())
        for minutes in (30, 60, 120):
            chosen = radar.samples(times, minutes)
            self.assertEqual(chosen[-1], times[-1])
            self.assertTrue(5 <= len(chosen) <= 13)
            self.assertLessEqual(chosen[-1][0]-chosen[0][0], minutes*60)
            self.assertEqual(chosen, sorted(set(chosen)))

    def test_first_frame_then_loop_cache_and_permissions(self):
        with mock.patch.object(net, "get_json", fake_get):
            self.fetch()
        self.assertEqual(len(self.data[0]["frames"]), 1)
        self.assertEqual(self.data[0]["frames"][0], self.data[-1]["frames"][-1])
        with mock.patch.object(net, "get_json", side_effect=AssertionError("cache miss")):
            self.fetch()
        self.assertFalse(self.data[-1]["partial"])
        self.assertTrue(all(p.stat().st_mode & 0o077 == 0 for p in self.directory.glob("*.png")))

    def test_missing_and_stale_never_look_clear(self):
        self.fetch(dict(POINT, lat=60))
        self.assertEqual(self.data[-1], {"error":"coverage"})
        state.write_local(self.directory/"scans.json", {"times":[[time.time()-1000,"old"]], "fetched":time.time()})
        self.fetch()
        self.assertEqual(self.data[-1], {"error":"stale"})

    def test_reject_error_pages_and_truncated_images(self):
        for invalid in (b"<ServiceException/>", png([0,0,0])[:-40], b""):
            with self.assertRaises(ValueError):
                radar.check_png(invalid)

    def test_no_frames_backoff_and_separate_budget(self):
        def failed(url, **kwargs):
            if url.startswith(radar.RADAR) and url != radar.CAPS:
                raise net.FeedError(429, 600)
            return fake_get(url)
        with mock.patch.object(net, "get_json", failed):
            self.fetch()
        self.assertEqual(self.data, [{"error":"unavailable"}])
        ledger = state.read_local(self.directory/"budget.json")
        self.assertEqual(ledger["frame"]["count"], 1)
        self.assertGreater(ledger["frame"]["nextAllowedAt"], time.time()+500)

    def test_offline_fallback_and_expiry(self):
        with mock.patch.object(net, "get_json", fake_get):
            self.fetch()
        path = self.directory / "scans.json"
        cached = state.read_local(path)
        cached["fetched"] -= 180
        state.write_local(path, cached)
        with mock.patch.object(net, "get_json", side_effect=net.FeedError(0)):
            self.fetch()
        self.assertTrue(self.data[-1]["offline"])
        cached["fetched"] -= 4000
        state.write_local(path, cached)
        with self.assertRaises(net.FeedError):
            self.fetch()

    def test_out_of_order_and_bad_catalog(self):
        stamps = radar.catalog(fake_get(radar.CAPS), time.time())
        self.assertEqual(stamps, sorted(stamps))
        self.assertEqual(len(stamps), 60)
        for raw in (b"<WMS/>", b"<!DOCTYPE WMS><WMS/>", b'<Dimension name="time">bad</Dimension>'):
            with self.assertRaises(ValueError):
                radar.catalog(raw, time.time())

    def test_zoom_does_not_mix_cache(self):
        with mock.patch.object(net, "get_json", fake_get):
            self.fetch()
            before = self.data[-1]
            radar.run(self.directory, POINT, 70, 30, self.data.append)
        self.assertNotEqual(before["base"], self.data[-1]["base"])
        self.assertNotEqual(before["frames"][0]["src"], self.data[-1]["frames"][0]["src"])


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--seed":
        seed(Path(sys.argv[2]))
    else:
        unittest.main()
