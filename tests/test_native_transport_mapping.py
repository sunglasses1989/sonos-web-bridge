import importlib.util
import json
from pathlib import Path
import sys
import types
import unittest

ROOT = Path(__file__).parents[1] / "custom_components" / "sonos_web_bridge"
PACKAGE = "_native_transport_test"
package = types.ModuleType(PACKAGE)
package.__path__ = [str(ROOT)]
sys.modules[PACKAGE] = package
from _native_transport_test.native_queue import TrackReference
from _native_transport_test.native_transport import compare_native_track


class NativeTrackMappingTest(unittest.TestCase):
    def test_exact_mapping_with_extension_and_distinct_account(self):
        track = TrackReference("7", "CLOUD_ACCOUNT", "track:PRIVATE_OBJECT")
        uri = "x-sonos-http:track%3aPRIVATE_OBJECT.mp4?sid=7&sn=3&flags=8232"
        report = compare_native_track(uri, uri, track)
        self.assertEqual(report["object_mapping"], "exact_with_known_extension")
        self.assertEqual(report["extension"], ".mp4")
        self.assertTrue(report["service_id_matches"])
        self.assertFalse(report["account_id_matches"])
        self.assertFalse(report["playback_verified"])
        self.assertNotIn("PRIVATE", json.dumps(report))
        self.assertNotIn("CLOUD_ACCOUNT", json.dumps(report))

    def test_exact_no_extension(self):
        track = TrackReference("7", "3", "track:PRIVATE_OBJECT")
        uri = "x-sonos-http:track%3aPRIVATE_OBJECT?sid=7&sn=3&flags=1"
        self.assertEqual(compare_native_track(uri, uri, track)["object_mapping"], "exact")

    def test_no_guess_and_no_opaque_parameters(self):
        track = TrackReference("7", "3", "PRIVATE_OBJECT")
        for uri in [
            "https://example.invalid/PRIVATE_OBJECT",
            "x-sonos-http:prefix:PRIVATE_OBJECT.mp4?sid=7&sn=3&flags=1",
            "x-sonos-http:PRIVATE_OBJECT.mp4?sid=7&sn=3&flags=1&token=PRIVATE",
            "x-sonos-http:PRIVATE_OBJECT.mp4?sid=7&sn=3&flags=1&sn=4",
            "x-sonos-http:PRIVATE_OBJECT.mp4?sid=7&sn=opaque&flags=1",
        ]:
            self.assertEqual(compare_native_track(uri, uri, track)["status"], "unverified")
        valid = "x-sonos-http:PRIVATE_OBJECT.mp4?sid=7&sn=3&flags=1"
        self.assertEqual(compare_native_track(valid, "other", track)["status"], "unverified")


if __name__ == "__main__":
    unittest.main()

class HlsMappingTest(unittest.TestCase):
    def test_hls_exact_and_missing_didl_distinct(self):
        track = TrackReference("7", "3", "PRIVATE_OBJECT")
        uri = "x-sonosapi-hls-static:PRIVATE_OBJECT?sid=7&sn=3&flags=1"
        confirmed = compare_native_track(uri, uri, track)
        self.assertEqual(confirmed["object_mapping"], "exact")
        self.assertTrue(confirmed["resource_uri_matches"])
        fallback = compare_native_track(uri, None, track)
        self.assertEqual(fallback["object_mapping"], "exact")
        self.assertFalse(fallback["resource_uri_matches"])
        self.assertFalse(fallback["playback_verified"])
        self.assertNotIn("PRIVATE", json.dumps(fallback))
        unrelated = uri.replace("PRIVATE_OBJECT", "OTHER")
        self.assertEqual(compare_native_track(unrelated, None, track)["status"], "unverified")
        appended = uri.replace("PRIVATE_OBJECT", "PRIVATE_OBJECT.mp4")
        self.assertEqual(compare_native_track(appended, None, track)["status"], "unverified")
