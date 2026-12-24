"""Offline provider discovery and safe search-only contract tests.

Fixtures model the verified anonymized registration keys and catalog path;
all values are synthetic. No raw user metadata or credentials are retained.
"""
import time
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

from test_sonos_web import _load_sonos_web
from test_media_source import _load_media_source

APPLE = {"integrationId": "com.apple.sonos-music", "serviceId": "svc-a", "accountId": "acct-a"}
YOUTUBE = {"integration-id": "example.youtube.music", "service-id": "svc-y", "account-id": "acct-y", "name": "YouTube Music", "service-description": "YouTube Music", "config-id": "synthetic"}
RADIO = {"name": "Sonos Radio", "serviceId": "svc-r", "accountId": "acct-r"}
CATALOG = {"TRACKS": {"resources": [
    {"title": "Test Track", "resource": {"type": "TRACK", "id": {"objectId": "test:opaque"}}}
]}, "ALBUMS": {"resources": [
    {"title": "Test Album", "resource": {"type": "ALBUM", "id": {"objectId": "album:opaque"}}}
]}}


class YouTubeMusicTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.api = _load_sonos_web()
        self.source = _load_media_source()
        self.client = self.api.SonosWebClient(None)
        self.client.state.cookies = [self.api.SonosCookie(
            "__Secure-next-auth.session-token", "test", "play.sonos.com", expires=int(time.time()) + 3600
        )]
        self.addAsyncCleanup(self.client.stop_library)

    def registrations(self, items):
        self.client.sonos_get = AsyncMock(side_effect=[
            {"households": [{"id": "test-home"}]}, items, CATALOG
        ])

    async def test_youtube_only_discovers_without_apple(self):
        self.registrations([RADIO, YOUTUBE])
        status = await self.client.discover()
        self.assertTrue(status["authenticated"])
        self.assertEqual(status["provider"], "youtube_music")
        self.assertEqual(status["provider_name"], "YouTube Music")
        self.assertFalse(status["playback_supported"])
        self.assertFalse(status["personal_library"])
        self.assertEqual(status["apple_music"], {})
        self.assertEqual(self.client.state.account_id, "acct-y")
        self.assertEqual(self.client.state.service_id, "svc-y")
        self.assertEqual(self.api.SonosWebState.from_dict(self.client.state.as_dict()).provider, "youtube_music")
        self.assertEqual(await self.client.search("Zürich & Test"), CATALOG)
        path = self.client.sonos_get.await_args.args[0]
        self.assertIn("/services/svc-y/accounts/acct-y/search?", path)
        self.assertIn("query=Z%C3%BCrich%20%26%20Test", path)

    async def test_preferred_legacy_apple_and_youtube_fallback(self):
        self.assertEqual(self.api._select_registration([YOUTUBE, APPLE])[0], "apple_music")
        self.assertEqual(self.api._select_registration([APPLE, YOUTUBE], "youtube_music")[0], "youtube_music")
        self.assertEqual(self.api._select_registration([dict(APPLE, accountId=None), YOUTUBE])[0], "youtube_music")
        with self.assertRaises(self.api.SonosServiceUnavailableError):
            self.api._select_registration([RADIO, dict(YOUTUBE, **{"account-id": None})])

    async def test_no_apple_playback_or_library_requests_for_youtube(self):
        self.registrations([YOUTUBE])
        await self.client.discover()
        await self.client.prepare_library()
        self.assertIsNone(self.client._worker)
        self.assertEqual(await self.client.library_search("test", 5), {"items": [], "total": 0})
        with self.assertRaisesRegex(RuntimeError, "not yet verified"):
            await self.client.playback_uri("track/song%3A123")
        self.assertEqual(self.client.sonos_get.await_count, 2)

    async def test_nested_descriptor_and_no_account_substring_detection(self):
        item = {"service": {"displayName": "YouTube Music", "id": "y"}, "account": {"id": "a"}}
        self.assertEqual(self.api._select_registration([item])[:3], ("youtube_music", "y", "a"))
        with self.assertRaises(self.api.SonosServiceUnavailableError):
            self.api._select_registration([dict(RADIO, accountId="youtube")])

    async def test_youtube_search_uses_catalog_only_and_no_playable_track(self):
        runtime = SimpleNamespace(
            status=lambda: {"provider": "youtube_music"},
            async_search=AsyncMock(return_value=CATALOG),
            async_prepare_library=AsyncMock(),
            async_library_search=AsyncMock(),
        )
        self.source.async_get_runtime = lambda hass: runtime
        browser = self.source.SonosWebBridgeMediaSource.__new__(self.source.SonosWebBridgeMediaSource)
        browser.hass = None
        hits = await browser._search_items("test")
        self.assertEqual([hit.title for hit in hits], ["Test Track", "Test Album"])
        self.assertFalse(any(hit.can_play for hit in hits))
        self.assertFalse(hits[0].can_expand)
        self.assertTrue(hits[1].can_expand)
        self.assertIn("youtube_music/catalog/", hits[1].identifier)
        runtime.async_prepare_library.assert_not_awaited()
        runtime.async_library_search.assert_not_awaited()
        self.assertEqual(await browser._search_items("test", True), [])
        self.assertEqual(browser._root().children[0].title, "YouTube Music")

    async def test_catalog_path_and_payload_from_observed_sonos_web_schema(self):
        self.registrations([YOUTUBE])
        await self.client.discover()
        self.client.sonos_get.side_effect = None
        self.client.sonos_get.return_value = {"info": {}, "resources": [
            {"id": {"objectId": "opaque-track", "serviceId": "svc-y", "accountId": "acct-y"},
             "name": "Synthetic title", "type": "TRACK", "playable": True}
        ]}
        data = await self.client.catalog_resources("opaque:album/123", 100)
        self.assertEqual(self.client.sonos_get.await_args.args[0],
            "/api/content/v1/households/test-home/services/svc-y/accounts/acct-y/catalog/containers/opaque%3Aalbum%2F123/resources?count=100")
        self.assertEqual(len(self.source._resources_from_payload(data)[0]), 1)
        runtime = SimpleNamespace(status=self.client.status, async_catalog_resources=self.client.catalog_resources)
        self.source.async_get_runtime = lambda hass: runtime
        browser = self.source.SonosWebBridgeMediaSource.__new__(self.source.SonosWebBridgeMediaSource)
        browser.hass = None
        album = self.source._search_result_items(CATALOG, "youtube_music")[1]
        result = await browser.async_browse_media(SimpleNamespace(identifier=album.identifier))
        self.assertEqual(result.title, "Test Album")
        self.assertEqual(result.children[0].title, "Synthetic title")
        self.assertFalse(result.children[0].can_play)
        self.assertFalse(result.children[0].can_expand)

    async def test_provider_guard_and_invalid_catalog_ids(self):
        with self.assertRaises(ValueError):
            self.api._youtube_catalog_path("h", "s", "a", "..", 100)
        self.registrations([APPLE])
        await self.client.discover()
        with self.assertRaisesRegex(RuntimeError, "not the selected provider"):
            await self.client.catalog_resources("opaque")
        self.assertEqual(self.client.sonos_get.await_count, 2)
