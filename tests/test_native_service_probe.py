"""Synthetic tests of the standalone read-only Sonos capability probe."""
from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from xml.sax.saxutils import escape

path = Path(__file__).resolve().parents[1] / "tools" / "diagnose_native_sonos.py"
spec = importlib.util.spec_from_file_location("diagnose_native_sonos", path)
probe = importlib.util.module_from_spec(spec)
spec.loader.exec_module(probe)


def envelope(inner: str) -> bytes:
    return (
        f'<s:Envelope xmlns:s="{probe.SOAP_NS}"><s:Body>'
        f'<u:{probe.ACTION}Response xmlns:u="{probe.SERVICE}">'
        f'<AvailableServiceDescriptorList>{escape(inner)}</AvailableServiceDescriptorList>'
        f'</u:{probe.ACTION}Response></s:Body></s:Envelope>'
    ).encode()


def service(auth="AppLink", name="YouTube Music"):
    return (
        f'<Service Name="{name}" Id="synthetic-service-reference" '
        'SecureUri="https://example.invalid/private-endpoint">'
        f'<Policy Auth="{auth}" /><Manifest Uri="https://example.invalid/private-manifest" />'
        '<Presentation><PresentationMap Uri="https://example.invalid/private-map"/></Presentation>'
        '</Service>'
    )


class NativeServiceProbeTest(unittest.TestCase):
    def test_capability_summary_no_secrets(self):
        result = probe.summary(envelope(f"<Services>{service()}</Services>"))
        self.assertEqual(result, {
            "status": "ok", "youtube_music_advertised": True,
            "unique_descriptor": True, "matching_service_count": 1, "account_registration_verified": False,
            "playback_verified": False, "auth_mode": "AppLink", "service_id_present": True,
            "secure_smapi_endpoint_present": True, "presentation_map_present": True,
            "manifest_present": True,
        })
        for private in ("synthetic-service-reference", "example.invalid", "private-endpoint"):
            self.assertNotIn(private, json.dumps(result))

    def test_unadvertised_and_ambiguous(self):
        for items, count in ((service(name="Other"), 0), (service() * 2, 2)):
            result = probe.summary(envelope(f"<Services>{items}</Services>"))
            self.assertEqual(result["youtube_music_advertised"], count > 0)
            self.assertFalse(result["unique_descriptor"])
            self.assertEqual(result["matching_service_count"], count)
            self.assertNotIn("auth_mode", result)

    def test_no_unknown_values_or_credentials_in_url(self):
        data = service(auth="private-secret").replace("https://example.invalid/", "https://secret@example.invalid/")
        result = probe.summary(envelope(f"<Services>{data}</Services>"))
        self.assertEqual(result["auth_mode"], "Unknown")
        self.assertFalse(result["secure_smapi_endpoint_present"])
        self.assertNotIn("secret", json.dumps(result))

    def test_namespace_and_missing_optional_fields(self):
        result = probe.summary(envelope('<Services xmlns="urn:test"><Service Name="YouTube Music"/></Services>'))
        self.assertTrue(result["youtube_music_advertised"])
        self.assertEqual(result["auth_mode"], "Unknown")
        self.assertFalse(result["service_id_present"])
        self.assertFalse(result["secure_smapi_endpoint_present"])
        self.assertFalse(result["manifest_present"])
        self.assertFalse(result["presentation_map_present"])

    def test_bad_xml_and_dtd(self):
        for data in (b"<bad", envelope('<!DOCTYPE Services [<!ENTITY s "secret">]><Services/>')):
            with self.assertRaises(probe.MetadataError):
                probe.summary(data)

    def test_invalid_ip_does_not_connect(self):
        with patch.object(probe.http.client, "HTTPConnection") as connection:
            for ip in ("8.8.8.8", "localhost", "127.0.0.1", "https://192.168.0.1", "192.168.0.1:1400", "::1"):
                self.assertEqual(probe.probe(ip), {"status": "invalid_local_ipv4"})
            connection.assert_not_called()

    def test_one_list_call_only(self):
        with patch.object(probe.http.client, "HTTPConnection") as connection:
            conn = connection.return_value
            response = conn.getresponse.return_value
            response.status = 200
            response.read.return_value = envelope(f"<Services>{service()}</Services>")
            result = probe.probe("192.168.0.123")
            self.assertTrue(result["youtube_music_advertised"])
            connection.assert_called_once_with("192.168.0.123", 1400, timeout=probe.TIMEOUT)
            conn.request.assert_called_once()
            args, kwargs = conn.request.call_args
            self.assertEqual(args, ("POST", "/MusicServices/Control"))
            self.assertIn(b"ListAvailableServices", kwargs["body"])
            self.assertNotIn("Authorization", kwargs["headers"])
            conn.close.assert_called_once()
            self.assertNotIn("192.168", json.dumps(result))

    def test_http_error_no_redirect_or_body(self):
        with patch.object(probe.http.client, "HTTPConnection") as connection:
            conn = connection.return_value
            response = conn.getresponse.return_value
            response.status = 302
            self.assertEqual(probe.probe("10.0.0.123"), {"status": "http_error", "http_status": 302})
            response.read.assert_not_called()
            conn.request.assert_called_once()
            conn.close.assert_called_once()

    def test_oversize_and_exception_sanitized(self):
        with patch.object(probe.http.client, "HTTPConnection") as connection:
            conn = connection.return_value
            response = conn.getresponse.return_value
            response.status = 200
            response.read.return_value = b"x" * (probe.MAX_BYTES + 1)
            self.assertEqual(probe.probe("10.0.0.123"), {"status": "response_too_large"})
            conn.request.side_effect = OSError("sensitive host and service info")
            self.assertEqual(probe.probe("10.0.0.123"), {"status": "connection_error"})
            conn.request.side_effect = TimeoutError("sensitive host and service info")
            self.assertEqual(probe.probe("10.0.0.123"), {"status": "timeout"})

    def test_log_does_not_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            result = {"status": "ok"}
            first = probe.save_log(result, directory)
            second = probe.save_log(result, directory)
            self.assertNotEqual(first, second)
            self.assertEqual(json.loads((directory / first).read_text()), result)
            self.assertEqual(json.loads((directory / second).read_text()), result)
