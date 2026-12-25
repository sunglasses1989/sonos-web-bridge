"""Synthetic tests; the development helpers do not issue any live requests."""
from __future__ import annotations

import copy
import unittest

from test_sonos_web import _load_module, _load_sonos_web, PACKAGE


class NativeQueueTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _load_sonos_web()
        cls.api = _load_module(f"{PACKAGE}.native_queue", "native_queue.py")

    def event(self):
        return [
            {"namespace": "playbackExtended", "groupId": "group:test"},
            {
                "_objectType": "extendedPlaybackStatus",
                "playback": {"queueVersion": "synthetic", "queueId": "queue-synthetic"},
                "metadata": {
                    "container": {"id": {"serviceId": "container-service", "accountId": "container-account"}},
                    "currentItem": {"track": {"id": {"serviceId": "unrelated", "accountId": "unrelated"}}},
                },
            },
        ]

    def track(self):
        return {
            "type": "TRACK", "id": {"serviceId": "track-service", "accountId": "track-account", "objectId": "opaque:track"},
            "images": [{"url": "https://example.invalid/image.png"}], "title": "Synthetic",
        }

    def test_separate_queue_and_track_references(self):
        active = self.api.active_queue_from_extended_status(self.event(), "group:test")
        context = self.api.bind_queue_context(active, self.api.QueueContext("group:test", "queue-service", "queue-account", "queue-synthetic"))
        track = self.api.track_from_catalog(self.track())
        self.assertEqual(self.api.append_path(context), "/api/content/v1/groups/group%3Atest/services/queue-service/accounts/queue-account/queues/queue-synthetic/resources?position=-1")
        self.assertEqual(self.api.append_payload(track), {"id": {"serviceId": "track-service", "accountId": "track-account", "objectId": "opaque:track"}, "type": "TRACK"})
        self.assertNotIn("queue-synthetic", repr(context))
        self.assertNotIn("opaque:track", repr(track))

    def test_missing_wrong_group_or_namespace_rejected(self):
        for key, value in (("groupId", None), ("groupId", "group:other"), ("namespace", "playback")):
            with self.subTest(key=key, value=value):
                frame = self.event()
                frame[0][key] = value
                with self.assertRaises(self.api.QueueContextError):
                    self.api.active_queue_from_extended_status(frame, "group:test")

    def test_missing_active_queue_rejected(self):
        frame = self.event()
        del frame[1]["playback"]["queueId"]
        with self.assertRaises(self.api.QueueContextError):
            self.api.active_queue_from_extended_status(frame, "group:test")

    def test_container_scope_never_used(self):
        frame = self.event()
        del frame[1]["metadata"]
        active = self.api.active_queue_from_extended_status(frame, "group:test")
        self.assertEqual(active.queue_id, "queue-synthetic")

    def test_wrong_queue_or_group_scope_rejected(self):
        active = self.api.active_queue_from_extended_status(self.event(), "group:test")
        for wrong in (self.api.QueueContext("group:other", "s", "a", "queue-synthetic"), self.api.QueueContext("group:test", "s", "a", "other-queue")):
            with self.subTest(wrong=wrong), self.assertRaises(self.api.QueueContextError):
                self.api.bind_queue_context(active, wrong)

    def test_non_track_or_url_rejected(self):
        bad = self.track()
        bad["type"] = "ALBUM"
        with self.assertRaises(self.api.QueueContextError):
            self.api.track_from_catalog(bad)
        for value in ("", "../\n", "https://example.invalid/stream", "x" * 2049):
            bad = copy.deepcopy(self.track())
            bad["id"]["objectId"] = value
            with self.assertRaises(self.api.QueueContextError):
                self.api.track_from_catalog(bad)

    def test_nested_reference_and_exact_value(self):
        track = self.api.track_from_catalog({"resource": self.track()})
        self.assertEqual(self.api.append_payload(track)["id"]["objectId"], "opaque:track")

    def test_encoded_path_segments_stay_in_scope(self):
        context = self.api.QueueContext("group/test", "queue-service", "queue-account", "queue%/id")
        path = self.api.append_path(context)
        self.assertIn("groups/group%2Ftest/", path)
        self.assertIn("queues/queue%25%2Fid/resources?position=-1", path)
        with self.assertRaises(self.api.QueueContextError):
            self.api.append_path(self.api.QueueContext("..", "s", "a", "q"))
