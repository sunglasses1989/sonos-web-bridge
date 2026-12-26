"""Native verification is read-only, scoped to existing HA Sonos devices."""
import sys
import unittest
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from test_session import load_bridge


class VerifyTest(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        _, cls.bridge = load_bridge()
        cls.v = cls.bridge.native_verify

    def item(self, object_id="track:PRIVATE_TRACK", service="7", account="3"):
        return {"type": "TRACK", "playable": True,
                "id": {"objectId": object_id, "serviceId": service, "accountId": account}}

    def payload(self, *items):
        return {"TRACKS": {"resources": list(items)}}

    def soap(self, uri):
        from xml.etree.ElementTree import Element, SubElement, tostring
        env = Element(f"{{{self.v.SOAP}}}Envelope")
        body = SubElement(env, f"{{{self.v.SOAP}}}Body")
        response = SubElement(body, f"{{{self.v.NS}}}GetPositionInfoResponse")
        SubElement(response, "TrackURI").text = uri
        SubElement(response, "TrackMetaData").text = '<DIDL-Lite><item><class>object.item.audioItem.musicTrack</class><res>' + uri.replace("&", "&amp;") + '</res></item></DIDL-Lite>'
        return tostring(env)

    def test_fixed_private_speaker_address_only(self):
        self.assertEqual(self.v.private_address("http://192.168.0.10:1400/support/review"), "192.168.0.10")
        for url in ("https://192.168.0.10", "http://8.8.8.8", "http://192.168.0.10:8123",
                    "http://127.0.0.1", "http://evil.invalid", "http://user@192.168.0.10"):
            with self.assertRaises(self.v.VerifyError):
                self.v.private_address(url)

    def test_matches_catalog_only_connected_and_playable(self):
        uri = "x-sonos-http:track%3aPRIVATE_TRACK.mp4?sid=7&sn=3&flags=1"
        raw_pair = self.v.read_metadata(self.soap(uri))
        p = self.payload(self.item(), self.item(), self.item(account="other"), {**self.item("other"), "playable": False})
        report = self.v.compare_catalog(p, *raw_pair, "7", "3")
        self.assertEqual(report["eligible_tracks"], 1)
        self.assertEqual(report["matched_tracks"], 1)
        self.assertTrue(report["service_id_matches"])
        self.assertTrue(report["account_id_matches"])
        self.assertFalse(report["playback_verified"])
        self.assertNotIn("PRIVATE", json.dumps(report))

    def test_no_match_and_no_playback(self):
        uri = "x-sonos-http:OTHER.mp4?sid=7&sn=3&flags=1"
        r = self.v.compare_catalog(self.payload(self.item()), uri, uri, "7", "3")
        self.assertEqual(r["status"], "no_object_match")
        self.assertEqual(r["matched_tracks"], 0)

    def test_requires_registered_sonos_playing(self):
        entry = SimpleNamespace(platform="sonos", device_id="device", config_entry_id="config")
        state = SimpleNamespace(state="playing")
        entity = SimpleNamespace(async_get=lambda hass: SimpleNamespace(async_get=lambda id: entry))
        device = SimpleNamespace(async_get=lambda hass: SimpleNamespace(async_get=lambda id: SimpleNamespace(config_entries={"config"}, configuration_url="http://192.168.0.10:1400")))
        hass = SimpleNamespace(states=SimpleNamespace(get=lambda id: state))
        with patch.dict(sys.modules, {"homeassistant.helpers": SimpleNamespace(entity_registry=entity, device_registry=device)}):
            self.assertEqual(self.v.resolve_player(hass, "media_player.test"), "192.168.0.10")
            entry.platform = "other"
            with self.assertRaises(self.v.VerifyError):
                self.v.resolve_player(hass, "media_player.test")

    def test_read_only_soap(self):
        uri = "x-sonos-http:PRIVATE?sid=7&sn=3&flags=1"
        with patch.object(self.v.http.client, "HTTPConnection") as HTTP:
            conn = HTTP.return_value
            conn.getresponse.return_value = SimpleNamespace(status=200, read=lambda n: self.soap(uri))
            self.assertEqual(self.v.read_position("192.168.0.10"), (uri, uri))
            HTTP.assert_called_once_with("192.168.0.10", 1400, timeout=8)
            conn.request.assert_called_once()
            args, kwargs = conn.request.call_args
            self.assertEqual(args, ("POST", "/MediaRenderer/AVTransport/Control"))
            self.assertIn("GetPositionInfo", kwargs["headers"]["SOAPAction"])
            self.assertNotIn(b"PRIVATE", kwargs["body"])

    async def test_view_admin_only_and_redacted(self):
        view = self.bridge.SonosWebBridgeNativeVerifyView(SimpleNamespace())
        view.json = MagicMock(side_effect=lambda data, **kw: (data, kw))
        req = MagicMock()
        req.get.return_value = SimpleNamespace(is_admin=False)
        self.assertTrue(view.requires_auth)
        self.assertEqual((await view.post(req))[1]["status_code"], 403)
        req.get.return_value = SimpleNamespace(is_admin=True, id="private")
        req.content_length = 100
        req.json = AsyncMock(return_value={"entity_id": "media_player.test", "query": "test"})
        with patch.object(self.v, "verify", AsyncMock(side_effect=RuntimeError("PRIVATE"))):
            response = await view.post(req)
        self.assertEqual(response[0], {"status": "request_failed"})

    async def test_ha_state_fallback_is_read_only_and_does_not_claim_didl_match(self):
        uri = "x-sonosapi-hls-static:PRIVATE_TRACK?sid=7&sn=3&flags=1"
        client = SimpleNamespace(state=SimpleNamespace(household_id="home", service_id="7", account_id="3", provider="youtube_music"))
        hass = SimpleNamespace(states=SimpleNamespace(get=lambda entity: SimpleNamespace(state="playing", attributes={"media_content_id":uri})), async_add_executor_job=AsyncMock(side_effect=self.v.VerifyError("native_track_missing")))
        runtime = SimpleNamespace(hass=hass, status=lambda: {"authenticated":True, "provider":"youtube_music"}, async_search=AsyncMock(return_value=self.payload(self.item("PRIVATE_TRACK"))), client=client)
        with patch.object(self.v,"resolve_player",return_value="192.168.0.10"):
            report = await self.v.verify(runtime,"media_player.test","sample")
        self.assertEqual(report["matched_tracks"],1)
        self.assertFalse(report["resource_uri_matches"])
        self.assertFalse(report["playback_verified"])
        self.assertNotIn("PRIVATE",json.dumps(report))
