"""Dashboard REST contracts tested without network or real account IDs."""
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from test_session import load_bridge

class CardApiTest(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        _, cls.bridge = load_bridge()
        cls.api = cls.bridge.card_api

    def runtime(self, provider="youtube_music"):
        return SimpleNamespace(
            status=lambda: {"provider": provider},
            async_search=AsyncMock(return_value={}),
            async_prepare_library=AsyncMock(),
            async_library_search=AsyncMock(return_value={"items": []}),
            async_library_resources=AsyncMock(return_value={}),
            async_catalog_resources=AsyncMock(return_value={}),
        )

    async def test_youtube_search_and_album_navigation(self):
        runtime=self.runtime()
        runtime.async_search.return_value={"ALBUMS":{"resources":[
            {"id":{"objectId":"album:example","accountId":"PRIVATE"},"name":"Test & Zürich","type":"ALBUM","images":[{"url":"https://example.invalid/example.png"}]},
        ]}}
        result=await self.api.search(runtime," Zürich ")
        runtime.async_search.assert_awaited_once_with("Zürich",48)
        runtime.async_prepare_library.assert_not_awaited()
        runtime.async_library_search.assert_not_awaited()
        album=result["result"][0]
        self.assertEqual(album["media_class"],"album")
        self.assertTrue(album["can_expand"])
        self.assertFalse(album["can_play"])
        self.assertNotIn("PRIVATE",str(result))
        runtime.async_catalog_resources.return_value={"resources":[
            {"id":{"objectId":"example-track","serviceId":"PRIVATE"},"name":"Example","type":"TRACK","artists":[{"name":"Artist"}],"playable":True},
        ]}
        folder=await self.api.browse(runtime,album["media_content_id"])
        runtime.async_catalog_resources.assert_awaited_once_with("album:example",100)
        self.assertEqual(folder["title"],"Test & Zürich")
        track=folder["children"][0]
        self.assertEqual(track["title"],"Example - Artist")
        self.assertFalse(track["can_play"])
        self.assertFalse(track["can_expand"])
        self.assertNotIn("PRIVATE",str(folder))

    async def test_apple_search_keeps_library_and_track_mapping(self):
        runtime=self.runtime("apple_music")
        runtime.async_search.return_value={"TRACKS":{"resources":[{"id":{"objectId":"song:example"},"name":"Example"}]}}
        runtime.async_library_search.return_value={"items":[{"id":{"objectId":"librarytrack:example"},"type":"TRACK","name":"Local"}]}
        result=await self.api.search(runtime,"Example")
        self.assertEqual(len(result["result"]),2)
        self.assertTrue(all(row["can_play"] for row in result["result"]))
        runtime.async_prepare_library.assert_awaited_once()
        runtime.async_library_search.assert_awaited_once_with("Example",48,wait=False)
        personal=await self.api.search(runtime,"Example",True)
        self.assertEqual(len(personal["result"]),1)
        self.assertEqual(runtime.async_search.await_count,1)

    async def test_apple_browse_pagination(self):
        runtime=self.runtime("apple_music")
        row=self.api.item_row({"id":{"objectId":"album:example"},"name":"Example","type":"ALBUM"},"apple_music")
        runtime.async_library_resources.return_value={"items":[{"id":{"objectId":"song:example"},"type":"TRACK"}],"total":2}
        data=await self.api.browse(runtime,row["media_content_id"])
        runtime.async_library_resources.assert_awaited_once_with("album:example",0,48)
        self.assertEqual(len(data["children"]),2)
        self.assertIn("offset=1",data["children"][1]["media_content_id"])

    async def test_invalid_and_foreign_requests_are_rejected(self):
        runtime=self.runtime()
        for query in ("", "x"*201, "x\nq"):
            with self.assertRaises(ValueError):
                await self.api.search(runtime,query)
        for media_id in ("media-source://other/album",self.api.PREFIX+"apple_music/library/resource/1",self.api.PREFIX+"youtube_music/catalog/%2e%2e"):
            with self.assertRaises(ValueError):
                await self.api.browse(runtime,media_id)
        self.assertEqual(await self.api.search(runtime,"Example",True),{"result":[]})
        runtime.async_search.assert_not_awaited()
        runtime.async_catalog_resources.assert_not_awaited()

    async def test_views_are_authenticated_and_errors_sanitized(self):
        runtime=self.runtime()
        for cls in (self.bridge.SonosWebBridgeCardSearchView,self.bridge.SonosWebBridgeCardBrowseView):
            self.assertTrue(cls.requires_auth)
            view=cls(runtime)
            view.json=MagicMock(side_effect=lambda data:data)
            view.json_message=MagicMock(side_effect=lambda message,status_code:(message,status_code))
            response=await view.get(SimpleNamespace(query={}))
            self.assertEqual(response[1],400)
        view=self.bridge.SonosWebBridgeCardSearchView(runtime)
        view.json=MagicMock(side_effect=lambda data:data)
        view.json_message=MagicMock(side_effect=lambda message,status_code:(message,status_code))
        runtime.async_search.side_effect=RuntimeError("PRIVATE")
        with self.assertLogs(self.bridge._LOGGER,level="WARNING") as log:
            result=await view.get(SimpleNamespace(query={"q":"Example"}))
        self.assertEqual(result[1],502)
        self.assertNotIn("PRIVATE",str(result)+str(log.output))
