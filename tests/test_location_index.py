import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from worker import location_index, locations, sentry


class LocationIndexTest(unittest.TestCase):
    def test_city_matches_can_be_disambiguated_by_state(self):
        matches = location_index.search("springfield")
        self.assertGreater(len({m["state"] for m in matches}), 1)
        self.assertLessEqual(len(matches), location_index.MAX_RESULTS)
        for query in ("Springfield, il", "Springfield IL"):
            match = location_index.search(query)[0]
            self.assertEqual((match["name"], match["state"]), ("Springfield", "IL"))

    def test_zip_preserves_leading_zero_and_accepts_zip_plus_four(self):
        match, = location_index.search("08540")
        self.assertEqual(match["zip"], "08540")
        self.assertEqual(location_index.search("08540-1234"), [match])
        self.assertEqual(location_index.search("00000"), [])

    def test_search_does_not_create_state_and_pick_preserves_existing_slots(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp) / "state"
            state_args = ["--state-dir", str(state)]
            with contextlib.redirect_stdout(io.StringIO()) as response:
                self.assertEqual(sentry.main(["locations", "search", "--query=08540", *state_args]), 0)
            self.assertFalse(state.exists())
            match, = json.loads(response.getvalue())["matches"]
            state.mkdir()
            locations.set_slot(state, 1, "Existing home", 36.1, -86.5)
            selection = ["locations", "pick", "--slot", "2", "--match", match["id"], "--expect-slot=", *state_args]
            self.assertEqual(sentry.main(selection), 0)
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(sentry.main(selection), 2)
            home, second = locations.load(state)
            self.assertEqual(home["name"], "Existing home")
            self.assertEqual(second["name"], "ZIP 08540")
            self.assertAlmostEqual(second["lat"], 40.37, delta=0.1)
            self.assertAlmostEqual(second["lon"], -74.65, delta=0.1)
            self.assertEqual((state / "locations.json").stat().st_mode & 0o777, 0o600)

    def test_pick_rejects_unknown_reference(self):
        with self.assertRaises(ValueError):
            location_index.resolve("zip-00000")
