"""Synthetic native direct-control tests: no external services or audio."""
import asyncio
import importlib
import json
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from test_session import load_bridge


class NativePlayTest(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        _, cls.bridge = load_bridge()
        cls.n = importlib.import_module(cls.bridge.NativePlay.__module__)

    def item(self, object_id, service="7", account="3", playable=True):
        return {"type": "TRACK", "playable": playable,
            "id": {"serviceId": service, "accountId": account, "objectId": object_id}}

    def uri(self, path, q="sid=7&sn=3&flags=5"):
        return "x-sonosapi-hls-static:" + path + "?" + q

    def setUp(self):
        self.entity = "media_player.sample"
        self.members = [self.entity,"media_player.second"]
        self.state = SimpleNamespace(state="playing",attributes={"group_members":self.members, "media_title":"Synthetic",
            "media_content_id":self.uri("one")})
        client = SimpleNamespace(status=lambda:{"authenticated":True},
            state=SimpleNamespace(provider="youtube_music",household_id="test",service_id="7",account_id="3"))
        self.hass = SimpleNamespace(states=SimpleNamespace(get=lambda e:self.state),
            services=SimpleNamespace(async_call=AsyncMock(side_effect=self.on_play)),
            async_add_executor_job=AsyncMock(side_effect=lambda *args:(self.state.attributes["media_content_id"],)*2))
        self.runtime = SimpleNamespace(hass=self.hass,client=client,_refresh_lock=asyncio.Lock(),
            async_search=AsyncMock(side_effect=lambda *args:{"TRACKS":{"resources":[self.item(self.state.attributes["media_content_id"].split(":")[1].split("?")[0])]}}))
        self.native = self.n.NativePlay(self.runtime)
        self.addCleanup(patch.stopall)
        patch.object(self.n,"resolve_player",return_value="192.168.0.10").start()

    async def on_play(self, *args, **kwargs):
        self.state.state="playing"
        self.state.attributes["media_content_id"]=args[2]["media_content_id"]

    def token(self, object_id="new_track"):
        return self.native.issue("admin",self.item(object_id),"Synthetic")

    async def test_two_distinct_native_references_before_exact_play(self):
        t=self.token()
        r=await self.native.play("admin",t,self.entity,self.members)
        self.assertEqual(r,{"status":"native_mapping_unverified","verified_samples":1,"playback_verified":False})
        self.hass.services.async_call.assert_not_awaited()
        with self.assertRaises(self.n.BetaError):
            await self.native.play("admin",t,self.entity,self.members)
        repeated=await self.native.play("admin",self.token(),self.entity,self.members)
        self.assertEqual(repeated["verified_samples"],1)
        self.state.attributes["media_content_id"]=self.uri("two")
        r=await self.native.play("admin",self.token(),self.entity,self.members)
        self.assertEqual(r,{"status":"native_play_confirmed","playback_verified":True})
        self.hass.services.async_call.assert_awaited_once_with("media_player","play_media",
            {"entity_id": self.entity,"media_content_id":self.uri("new_track"),"media_content_type":"music"},blocking=True)
        self.assertNotIn("new_track",json.dumps(r))

    async def test_wrong_group_or_owner_never_plays(self):
        t=self.token()
        with self.assertRaises(self.n.BetaError):
            await self.native.play("other",t,self.entity,self.members)
        with self.assertRaisesRegex(self.n.BetaError,"native_coordinator_required"):
            await self.native.play("admin",t,self.entity,[self.entity])
        self.hass.services.async_call.assert_not_awaited()

    async def test_unrelated_provider_and_didl_mismatch_are_rejected(self):
        payload={"TRACKS":{"resources":[self.item("one"),self.item("one",account="99"),self.item("two",playable=False)]}}
        refs=self.n.eligible(payload,("home","7","3","youtube_music"))
        self.assertEqual(len(refs),1)
        for uri,didl in [(self.uri("one","sid=7&sn=99&flags=5"),self.uri("one","sid=7&sn=99&flags=5")),
                (self.uri("one"),None),(self.uri("one"),self.uri("two")),
                ("x-sonos-http:one?sid=7&sn=3&flags=5","x-sonos-http:one?sid=7&sn=3&flags=5")]:
            self.assertIsNone(self.n.observe(uri,didl,refs))
        self.assertIsNotNone(self.n.observe(self.uri("one"),self.uri("one"),refs))

    async def test_flags_change_resets_model_and_no_play(self):
        await self.native.play("admin",self.token(),self.entity,self.members)
        self.state.attributes["media_content_id"]=self.uri("two","sid=7&sn=3&flags=6")
        r=await self.native.play("admin",self.token(),self.entity,self.members)
        self.assertEqual(r["verified_samples"],1)
        self.hass.services.async_call.assert_not_awaited()

    async def test_verified_model_works_while_paused_same_binding(self):
        await self.native.play("admin",self.token(),self.entity,self.members)
        self.state.attributes["media_content_id"]=self.uri("two")
        await self.native.play("admin",self.token(),self.entity,self.members)
        self.state.state="paused"
        r=await self.native.play("admin",self.token("another"),self.entity,self.members)
        self.assertTrue(r["playback_verified"])
        self.assertEqual(self.hass.services.async_call.await_count,2)

    async def test_view_rejects_non_admin_before_dispatch(self):
        view=self.bridge.SonosWebBridgeNativePlayView(SimpleNamespace(native_play=self.native))
        view.json=MagicMock(side_effect=lambda data,**kw:(data,kw))
        req=MagicMock()
        req.get.return_value=SimpleNamespace(is_admin=False)
        self.assertEqual((await view.post(req))[1]["status_code"],403)
        self.hass.services.async_call.assert_not_awaited()
