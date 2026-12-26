import importlib.util
import json
from pathlib import Path
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location("transport_probe", Path(__file__).parents[1] / "tools" / "diagnose_native_transport.py")
p = importlib.util.module_from_spec(spec)
spec.loader.exec_module(p)


class NativeTransportTest(unittest.TestCase):
    def test_redacts_all_reference_values(self):
        import xml.etree.ElementTree as ET
        env = ET.Element(f"{{{p.SOAP}}}Envelope")
        body = ET.SubElement(env, f"{{{p.SOAP}}}Body")
        response = ET.SubElement(body, f"{{{p.NS}}}GetPositionInfoResponse")
        uri = "x-sonos-http:PRIVATE_TRACK?sid=PRIVATE_SERVICE&sn=PRIVATE_ACCOUNT&flags=PRIVATE_FLAG&token=PRIVATE_TOKEN"
        ET.SubElement(response, "TrackURI").text = uri
        ET.SubElement(response, "TrackMetaData").text = '<DIDL-Lite><item id="PRIVATE_ID" parentID="PRIVATE_PARENT"><title>PRIVATE_TITLE</title><class>object.item.audioItem.musicTrack</class><desc>PRIVATE_DESC</desc><res>' + uri.replace("&", "&amp;") + '</res></item></DIDL-Lite>'
        result = p.summary(ET.tostring(env))
        self.assertEqual(result["track_uri"]["scheme"], "x-sonos-http")
        self.assertTrue(result["track_uri"]["account_parameter_present"])
        self.assertTrue(result["track_metadata"]["music_track"])
        self.assertNotIn("PRIVATE", json.dumps(result))

    def test_unknown_and_missing(self):
        self.assertEqual(p.uri_shape("PRIVATE_SCHEME:PRIVATE_ID")["scheme"], "other")
        self.assertEqual(p.metadata_shape("NOT_IMPLEMENTED"), {"present": False})
        self.assertEqual(p.metadata_shape("<!DOCTYPE x><x/>"), {"present": True, "parsed": False})

    def test_no_external_request(self):
        with patch.object(p.http.client, "HTTPConnection") as conn:
            self.assertEqual(p.probe("8.8.8.8")["status"], "invalid_local_ipv4")
            conn.assert_not_called()


if __name__ == "__main__":
    unittest.main()
