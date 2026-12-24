"""Verify the fixed, public static card route without a running Home Assistant."""
import unittest
from unittest.mock import MagicMock
from test_session import load_bridge


class SearchCardViewTest(unittest.IsolatedAsyncioTestCase):
    async def test_only_fixed_javascript_file_is_served(self):
        _, bridge = load_bridge()
        view = bridge.SonosWebBridgeSearchCardView()
        self.assertFalse(view.requires_auth)
        self.assertEqual(view.url, '/api/sonos_web_bridge/search-card.js')
        await view.get(MagicMock())
        args, kwargs = bridge.web.FileResponse.call_args
        self.assertEqual(args[0], bridge._STATIC_DIR / 'sonos-search-card.js')
        self.assertTrue(args[0].is_file())
        self.assertEqual(kwargs['headers']['Content-Type'], 'application/javascript')
        self.assertEqual(kwargs['headers']['Cache-Control'], 'no-cache')
        self.assertEqual(kwargs['headers']['X-Content-Type-Options'], 'nosniff')
        self.assertTrue(bridge.SonosWebBridgeSearchView.requires_auth)
        self.assertTrue(bridge.SonosWebBridgeLoginView.requires_auth)
        self.assertTrue(bridge.SonosWebBridgeStatusView.requires_auth)
