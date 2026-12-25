"""Tests for one-shot manual queue binding, using only synthetic metadata."""
import asyncio
import copy
import json
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from test_session import load_bridge

PATH = "/api/content/v1/groups/group%3Aone/services/queue-service/accounts/queue-account/queues/queue-id/resources?position=-1"
GROUP = {"groups": [{"id":"group:one", "name":"Synthetic room", "coordinatorId":"player-a", "playerIds":["player-a","player-b"]}]}
QUEUE = {"resources": [{"type":"TRACK", "id":{"objectId":"synthetic-current"}}]}
TRACK = {"type":"TRACK","playable":True,"id":{"serviceId":"track-service","accountId":"track-account","objectId":"synthetic-track"}}


class QueueBetaTests(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        cls.api, cls.bridge = load_bridge()
        cls.module = SimpleNamespace(QueueBeta=cls.bridge.QueueBeta, BetaError=cls.bridge.BetaError,
            parse_append_path=cls.bridge.QueueBeta.prepare.__globals__["parse_append_path"])

    def setUp(self):
        self.now = 1000
        self.client = SimpleNamespace(
            state=SimpleNamespace(household_id="home", service_id="track-service",
                                 account_id="track-account", provider="youtube_music"),
            status=lambda: {"authenticated":True},
            queue_beta_read=AsyncMock(side_effect=lambda path: copy.deepcopy(GROUP if path.endswith("/groups") else QUEUE)),
            queue_beta_append=AsyncMock(),
        )
        self.runtime = SimpleNamespace(client=self.client, _refresh_lock=asyncio.Lock())
        self.beta = self.module.QueueBeta(self.runtime, clock=lambda: self.now)
        self.runtime.queue_beta = self.beta

    def token(self, user="admin"):
        return self.beta.issue(user, copy.deepcopy(TRACK), "Synthetic song")

    async def prepare(self, user="admin"):
        return await self.beta.prepare(user,self.token(user),PATH)

    def test_parser_strictly_rejects_unrelated_paths_or_encoded_traversal(self):
        parser=self.module.parse_append_path
        self.assertEqual(parser(PATH).group_id,"group:one")
        self.assertEqual(parser("https://play.sonos.com"+PATH).account_id,"queue-account")
        for value in (PATH.replace("position=-1","position=0"),PATH+"&secret=x",PATH+"#fragment",
                      "https://evil.invalid"+PATH,"//play.sonos.com"+PATH,"https://user@play.sonos.com"+PATH,
                      PATH.replace("queue-id","%2e%2e"),PATH.replace("queue-id","%252e%252e"),
                      PATH.replace("queue-id","a%2Fb"),PATH.replace("queue-id","%zz"),
                      PATH.replace("queue-id","a%0Ab"),PATH.replace("queue-id","%FF"),PATH+"\n",{}):
            with self.subTest(value=value),self.assertRaises(self.module.BetaError):
                parser(value)

    def test_only_eligible_exact_account_can_receive_token(self):
        self.assertIsNotNone(self.token())
        for change in ({"playable":False},{"type":"ALBUM"},{"id":{"serviceId":"wrong","accountId":"track-account","objectId":"x"}},
                       {"id":{"serviceId":"track-service","accountId":"wrong","objectId":"x"}},
                       {"id":{"serviceId":"track-service","accountId":"track-account","objectId":"https://example.invalid/audio"}}):
            self.assertIsNone(self.beta.issue("admin",TRACK|change,"Synthetic song"))
        self.client.state.provider="apple_music"
        self.assertIsNone(self.token())

    async def test_preflight_and_exact_single_append(self):
        confirm=await self.prepare()
        self.assertEqual(confirm["group"],"Synthetic room")
        self.assertFalse(confirm["active_queue_verified"])
        self.assertNotIn("queue-account",json.dumps(confirm))
        self.assertNotIn("track-account",json.dumps(confirm))
        self.assertNotIn("queue-id",json.dumps(confirm))
        self.client.queue_beta_append.assert_not_awaited()
        self.assertEqual([c.args[0] for c in self.client.queue_beta_read.call_args_list],
                         ["/api/control/households/home/groups",PATH.split("?")[0]])
        with self.assertRaisesRegex(self.module.BetaError,"confirmation_required"):
            await self.beta.commit("admin",confirm["confirmation"],False)
        outcome=await self.beta.commit("admin",confirm["confirmation"],True)
        self.assertEqual(outcome,{"status":"append_accepted","playback_started":False,"active_queue_verified":False})
        self.client.queue_beta_append.assert_awaited_once()
        context,track=self.client.queue_beta_append.call_args.args
        self.assertEqual(context.account_id,"queue-account")
        self.assertEqual(track.account_id,"track-account")
        self.assertEqual(track.object_id,"synthetic-track")
        with self.assertRaisesRegex(self.module.BetaError,"expired_or_unknown"):
            await self.beta.commit("admin",confirm["confirmation"],True)
        self.assertEqual(self.client.queue_beta_append.await_count,1)

    async def test_replay_concurrent_confirmations_only_one_append(self):
        confirm=await self.prepare()
        results=await asyncio.gather(*[self.beta.commit("admin",confirm["confirmation"],True) for _ in range(2)],return_exceptions=True)
        self.assertEqual(sum(isinstance(x,dict) for x in results),1)
        self.client.queue_beta_append.assert_awaited_once()

    async def test_cross_user_tokens_rejected_without_consuming_owner_token(self):
        token=self.token()
        with self.assertRaisesRegex(self.module.BetaError,"expired_or_unknown"):
            await self.beta.prepare("other",token,PATH)
        confirm=await self.beta.prepare("admin",token,PATH)
        with self.assertRaisesRegex(self.module.BetaError,"expired_or_unknown"):
            await self.beta.commit("other",confirm["confirmation"],True)
        self.client.queue_beta_append.assert_not_awaited()
        await self.beta.commit("admin",confirm["confirmation"],True)
        self.client.queue_beta_append.assert_awaited_once()

    async def test_unknown_group_or_queue_schema_aborts_before_append(self):
        for group,queue,code in (({"groups":[]} ,QUEUE,"group_not_found"),
                                  ({"groups":[GROUP["groups"][0]]*2},QUEUE,"group_not_found"),
                                  ({"groups":[{"id":"group:one","name":"Synthetic room"}]},QUEUE,"group_schema_unverified"),
                                  (GROUP,{"error":"private"},"queue_schema_unverified"),
                                  (GROUP,{"resources":{}},"queue_schema_unverified")):
            self.client.queue_beta_read.side_effect=[group,queue]
            with self.assertRaisesRegex(self.module.BetaError,code):
                await self.prepare()
        self.client.queue_beta_append.assert_not_awaited()

    async def test_group_membership_and_queue_changes_stop_write(self):
        for which in ("group","queue"):
            self.client.queue_beta_read.side_effect=[GROUP,QUEUE]
            confirm=await self.prepare()
            updated=copy.deepcopy(GROUP)
            updated["groups"][0]["playerIds"].append("player-c")
            self.client.queue_beta_read.side_effect=[updated if which=="group" else GROUP,
                {"resources":[]} if which=="queue" else QUEUE]
            with self.assertRaisesRegex(self.module.BetaError,"group_or_queue_changed"):
                await self.beta.commit("admin",confirm["confirmation"],True)
        self.client.queue_beta_append.assert_not_awaited()

    async def test_expired_track_and_confirmation_stop_write(self):
        token=self.token()
        self.now+=301
        with self.assertRaisesRegex(self.module.BetaError,"expired_or_unknown"):
            await self.beta.prepare("admin",token,PATH)
        confirm=await self.prepare()
        self.now+=61
        with self.assertRaisesRegex(self.module.BetaError,"expired_or_unknown"):
            await self.beta.commit("admin",confirm["confirmation"],True)
        self.client.queue_beta_append.assert_not_awaited()

    async def test_session_change_and_new_preflight_invalidate_old_confirmation(self):
        first=await self.prepare()
        second=await self.prepare()
        with self.assertRaisesRegex(self.module.BetaError,"expired_or_unknown"):
            await self.beta.commit("admin",first["confirmation"],True)
        self.client.state.account_id="changed"
        with self.assertRaisesRegex(self.module.BetaError,"session_changed"):
            await self.beta.commit("admin",second["confirmation"],True)
        self.client.queue_beta_append.assert_not_awaited()

    async def test_append_error_is_redacted_and_never_retried(self):
        confirm=await self.prepare()
        self.client.queue_beta_append.side_effect=TimeoutError("private-response")
        with self.assertRaisesRegex(self.module.BetaError,"^append_unconfirmed$"):
            await self.beta.commit("admin",confirm["confirmation"],True)
        with self.assertRaisesRegex(self.module.BetaError,"expired_or_unknown"):
            await self.beta.commit("admin",confirm["confirmation"],True)
        self.client.queue_beta_append.assert_awaited_once()

    async def test_card_token_opt_in_and_no_raw_queue_references(self):
        self.runtime.status=lambda:{"provider":"youtube_music"}
        self.runtime.async_search=AsyncMock(return_value={"TRACKS":{"resources":[TRACK|{"name":"Synthetic song"}]}})
        no_opt=await self.bridge.card_api.search(self.runtime,"synthetic")
        self.assertNotIn("queue_token",no_opt["result"][0])
        opt=await self.bridge.card_api.search(self.runtime,"synthetic",queue_user="admin")
        self.assertIn("queue_token",opt["result"][0])
        self.assertFalse(opt["result"][0]["can_play"])
        self.assertNotIn("track-account",json.dumps(opt))

    async def test_admin_only_views_and_invalid_body(self):
        class Request(dict):
            content_length=100
            async def json(self): return {"track_token":"invalid","queue_path":PATH}
        view=self.bridge.SonosWebBridgeQueuePrepareView(self.runtime)
        view.json=MagicMock(side_effect=lambda data,**kw:(data,kw.get("status_code",200)))
        for user in (None,SimpleNamespace(id="other",is_admin=False)):
            data,status=await view.post(Request(hass_user=user))
            self.assertEqual(status,403)
        data,status=await view.post(Request(hass_user=SimpleNamespace(id="admin",is_admin=True)))
        self.assertEqual(status,409)
        self.assertEqual(data,{"status":"invalid_token"})
        self.client.queue_beta_read.assert_not_awaited()
        self.assertTrue(view.requires_auth)

    async def test_group_or_queue_transport_failure_has_only_safe_stage(self):
        self.client.queue_beta_read.side_effect=RuntimeError("private group route")
        with self.assertRaisesRegex(self.module.BetaError,"^group_read_failed$"):
            await self.prepare()
        self.client.queue_beta_read.side_effect=[GROUP,RuntimeError("private queue route")]
        with self.assertRaisesRegex(self.module.BetaError,"^queue_read_failed$"):
            await self.prepare()
        self.client.queue_beta_append.assert_not_awaited()

    async def test_transport_single_post_and_release_no_redirect_or_retry(self):
        import time
        api=self.api
        client=api.SonosWebClient(None,api.SonosWebState(
            cookies=[api.SonosCookie("__Secure-next-auth.session-token","synthetic",
                       "play.sonos.com",expires=int(time.time())+3600)],
            household_id="home",service_id="track-service",account_id="track-account",provider="youtube_music"))
        async def chunks(_):
            yield b'{"resources":[]}'
        response=SimpleNamespace(status=200,content_type="application/json",
            content=SimpleNamespace(iter_chunked=chunks),release=MagicMock())
        client._fetch=AsyncMock(return_value=response)
        ctx=self.module.parse_append_path(PATH)
        track=self.beta.candidates[self.token()].track
        await client.queue_beta_append(ctx,track)
        client._fetch.assert_awaited_once()
        args,kwargs=client._fetch.call_args
        self.assertEqual(args[0],"https://play.sonos.com"+PATH)
        self.assertEqual(kwargs["method"],"POST")
        self.assertEqual(kwargs["json_data"],{"type":"TRACK","id":TRACK["id"]})
        response.release.assert_called_once()
        response.status=403
        client._fetch.reset_mock()
        with self.assertRaisesRegex(RuntimeError,"not confirmed"):
            await client.queue_beta_append(ctx,track)
        client._fetch.assert_awaited_once()
