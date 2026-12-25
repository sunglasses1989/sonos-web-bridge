"""No live requests, account information, audio or credentials in these tests."""
import importlib.util
import json
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
import xml.etree.ElementTree as ET

spec = importlib.util.spec_from_file_location(
    "applink", Path(__file__).resolve().parents[1] / "tools/diagnose_native_applink.py")
p = importlib.util.module_from_spec(spec)
spec.loader.exec_module(p)

ENDPOINT = "https://music.googleapis.com/synthetic"
MAP = "https://www.gstatic.com/synthetic-map"
MANIFEST = "https://www.gstatic.com/synthetic-manifest"
DEVICE = "synthetic-device"
HOUSEHOLD = "synthetic-household"
CODE = "synthetic-code"
TOKEN = "synthetic-token"
KEY = "synthetic-key"
URL = "https://accounts.google.com/synthetic?x=private"
TRACK = "synthetic-track-id"

def item():
    return ET.fromstring(f'<Service Name="YouTube Music" SecureUri="{ENDPOINT}">'
                         f'<Policy Auth="AppLink"/><Manifest Uri="{MANIFEST}"/></Service>')

def descriptor_wrapper(*items):
    reply = ET.Element("ListAvailableServicesResponse")
    root = ET.Element("Services")
    root.extend(items)
    ET.SubElement(reply, "AvailableServiceDescriptorList").text = ET.tostring(root, encoding="unicode")
    return reply

def link():
    return ET.fromstring(f'<getAppLinkResult><authorizeAccount><deviceLink>'
                         f'<regUrl>{URL}</regUrl><linkCode>{CODE}</linkCode>'
                         '<linkDeviceId>synthetic-link-id</linkDeviceId>'
                         '<showLinkCode>false</showLinkCode></deviceLink>'
                         '</authorizeAccount></getAppLinkResult>')

def auth():
    return ET.fromstring(f'<getDeviceAuthTokenResult><authToken>{TOKEN}</authToken>'
                         f'<privateKey>{KEY}</privateKey></getDeviceAuthTokenResult>')

def search():
    return ET.fromstring(f'<searchResult><count>1</count><mediaMetadata>'
                         f'<id>{TRACK}</id><itemType>track</itemType></mediaMetadata></searchResult>')

def local_identity():
    return [ET.fromstring(f'<GetStringResponse><StringValue>{DEVICE}</StringValue></GetStringResponse>'),
            ET.fromstring(f'<GetHouseholdIDResponse><CurrentHouseholdID>{HOUSEHOLD}</CurrentHouseholdID></GetHouseholdIDResponse>')]

class AppLinkProbeTests(unittest.TestCase):
    def test_no_discovery_or_unsafe_urls(self):
        for url in ("http://music.googleapis.com/x", "https://music.googleapis.com.bad.test/x",
                    "https://music.googleapis.com@bad.test/x", "https://bad.test/x",
                    "https://music.googleapis.com:8443/x", "https://music.googleapis.com/x#y",
                    "https://music.googleapis.com/\nsecret", "https://music.googleapis.com\\x"):
            with self.subTest(url=url), self.assertRaises(p.ProbeError):
                p.safe_url(url, p.PROVIDER)
        for ip in ("127.0.0.1", "8.8.8.8", "localhost", "192.168.1.2:1400"):
            with self.subTest(ip=ip), self.assertRaises(p.ProbeError):
                p.private_ip(ip)

    def test_unique_descriptor_with_large_formatted_list(self):
        data = descriptor_wrapper(item())
        el = data.find("AvailableServiceDescriptorList")
        el.text = el.text.replace("<Services>", "<Services>\n" + " " * 9000)
        with patch.object(p, "local", return_value=data):
            self.assertEqual(p.descriptor("192.168.1.2")[1], ENDPOINT)
        for items in ((), (item(), item())):
            with patch.object(p, "local", return_value=descriptor_wrapper(*items)):
                with self.assertRaisesRegex(p.ProbeError, "service_not_unique"):
                    p.descriptor("192.168.1.2")

    def test_manifest_to_actual_mapping(self):
        manifest = json.dumps({"presentationMap": {"uri": MAP}}).encode()
        mapping = b'<Presentation><SearchCategories><Category id="tracks" mappedId="actual-track-key"/></SearchCategories></Presentation>'
        with patch.object(p, "https", side_effect=[manifest, mapping]) as get:
            self.assertEqual(p.track_mapping(item()), "actual-track-key")
            self.assertEqual([x.args[0] for x in get.call_args_list], [MANIFEST, MAP])

    def test_no_guessed_category(self):
        for mapping in (b'<P/>', b'<P><SearchCategories><Category id="tracks"/></SearchCategories></P>',
                        b'<P><SearchCategories><Category id="tracks" mappedId="a"/><Category id="tracks" mappedId="b"/></SearchCategories></P>'):
            with patch.object(p, "https", side_effect=[json.dumps({"presentationMap":{"uri":MAP}}).encode(), mapping]):
                with self.assertRaisesRegex(p.ProbeError, "track_mapping_not_unique"):
                    p.track_mapping(item())

    def test_mapping_summary_distinguishes_multiple_contexts_and_hides_identifiers(self):
        root = ET.fromstring(
            '<Presentation><PresentationMap type="Search"><Match><SearchCategories>'
            '<Category id="tracks" mappedId="provider-specific-global"/>'
            '<Category id="tracks" mappedId="provider-specific-personal"/>'
            '<Category id="all" mappedId="private-all-key"/>'
            '<Category id="private-category-name" mappedId="private-key"/>'
            '<CustomCategory stringId="private-label" mappedId="private-custom"/>'
            '</SearchCategories></Match></PresentationMap></Presentation>')
        stats, selected = p.category_mapping_summary(root)
        self.assertIsNone(selected)
        self.assertEqual(stats["track_mapping_status"], "multiple_distinct_track_mappings")
        self.assertEqual(stats["standard_categories"]["tracks"]["distinct_mapping_count"], 2)
        self.assertEqual(stats["standard_categories"]["all"]["mapped_count"], 1)
        self.assertEqual(stats["unknown_category_count"], 1)
        self.assertEqual(stats["custom_category_with_mapping_count"], 1)
        for private in ("provider-specific-global", "provider-specific-personal", "private-all-key",
                        "private-category-name", "private-label", "private-custom"):
            self.assertNotIn(private, json.dumps(stats))

    def test_mapping_summary_missing_and_absent_are_distinct(self):
        cases = [
            ('<Presentation/>', "no_search_sections"),
            ('<SearchCategories><Category id="albums" mappedId="a"/></SearchCategories>',
             "tracks_not_advertised"),
            ('<SearchCategories><Category id="tracks"/></SearchCategories>',
             "track_mapping_missing_or_invalid"),
            ('<SearchCategories><Category id="tracks" mappedId="a"/><Category id="tracks"/></SearchCategories>',
             "track_mapping_missing_or_invalid"),
            ('<SearchCategories><Category id="tracks" mappedId=" a "/></SearchCategories>',
             "track_mapping_missing_or_invalid"),
            ('<SearchCategories><Category id="Tracks" mappedId="a"/></SearchCategories>',
             "track_category_case_variant"),
        ]
        for body, expected in cases:
            with self.subTest(expected=expected):
                stats, selected = p.category_mapping_summary(ET.fromstring(body))
                self.assertEqual(stats["track_mapping_status"], expected)
                self.assertIsNone(selected)

    def test_mapping_summary_namespaces_and_duplicate_identical_mapping(self):
        root = ET.fromstring('<P xmlns="urn:test"><SearchCategories>'
                             '<Category id="tracks" mappedId="exact-key"/>'
                             '<Category id="tracks" mappedId="exact-key"/>'
                             '</SearchCategories></P>')
        stats, selected = p.category_mapping_summary(root)
        self.assertEqual(selected, "exact-key")
        self.assertEqual(stats["standard_categories"]["tracks"]["entry_count"], 2)
        self.assertEqual(stats["standard_categories"]["tracks"]["distinct_mapping_count"], 1)
        self.assertEqual(stats["track_mapping_status"], "unique_explicit_track_mapping")

    def test_mapping_failure_reports_safe_diagnostics_without_auth(self):
        with patch.object(p, "descriptor", return_value=(item(), ENDPOINT)), \
             patch.object(p, "presentation_map", return_value=ET.fromstring(
                 '<SearchCategories><Category id="tracks" mappedId="private-a"/>'
                 '<Category id="tracks" mappedId="private-b"/></SearchCategories>')), \
             patch.object(p, "local") as local, patch.object(p, "smapi") as smapi:
            confirm = Mock(side_effect=AssertionError("must not prompt"))
            result = p.run("192.168.1.2", confirm=confirm, read_only=True)
            self.assertEqual(result["status"], "track_mapping_not_unique")
            self.assertEqual(result["mapping_diagnostics"]["track_mapping_status"],
                             "multiple_distinct_track_mappings")
            confirm.assert_not_called()
            local.assert_not_called()
            smapi.assert_not_called()
            self.assertNotIn("private-a", json.dumps(result))

    def test_mapping_success_read_only_reports_safe_diagnostics(self):
        with patch.object(p, "descriptor", return_value=(item(), ENDPOINT)), \
             patch.object(p, "presentation_map", return_value=ET.fromstring(
                 '<SearchCategories><Category id="tracks" mappedId="private-track"/></SearchCategories>')), \
             patch.object(p, "smapi") as smapi:
            result = p.run("192.168.1.2", read_only=True)
            self.assertEqual(result["status"], "read_only_complete")
            self.assertTrue(result["track_search_mapping_verified"])
            self.assertEqual(result["mapping_diagnostics"]["standard_categories"]["tracks"]["mapped_count"], 1)
            self.assertNotIn("private-track", json.dumps(result))
            smapi.assert_not_called()

    def test_multi_context_plan_matches_live_topology_without_leaking_ids(self):
        root = ET.fromstring(
            '<Presentation><PresentationMap type="Search"><Match><SearchCategories>'
            '<Category id="all" mappedId="all-private"/>'
            '<Category id="tracks" mappedId="track-private-a"/>'
            '</SearchCategories></Match><Match><SearchCategories>'
            '<Category id="tracks" mappedId="track-private-b"/>'
            '</SearchCategories></Match></PresentationMap></Presentation>')
        with patch.object(p, "presentation_map", return_value=root):
            diagnostic = {}
            self.assertEqual(p.multi_context_plan(item(), diagnostic), [
                ("all", "all-private"), ("tracks_1", "track-private-a"),
                ("tracks_2", "track-private-b")])
            for private in ("all-private", "track-private-a", "track-private-b"):
                self.assertNotIn(private, json.dumps(diagnostic))

    def test_multi_context_rejects_ambiguous_incomplete_or_unbounded_plan(self):
        scenarios = [
            ('<Category id="all" mappedId="a"/><Category id="all" mappedId="b"/>'
             '<Category id="tracks" mappedId="t"/>', "all_mapping_not_unique"),
            ('<Category id="all" mappedId="a"/><Category id="tracks"/>'
             '<Category id="tracks" mappedId="t"/>', "track_candidates_not_bounded"),
            ('<Category id="all" mappedId="a"/><Category id="tracks" mappedId="t1"/>'
             '<Category id="tracks" mappedId="t2"/><Category id="tracks" mappedId="t3"/>',
             "track_candidates_not_bounded"),
            ('<Category id="all" mappedId="a"/><Category id="tracks" mappedId="a"/>',
             "search_mapping_overlap"),
        ]
        for entries, code in scenarios:
            with self.subTest(code=code):
                root = ET.fromstring('<PresentationMap type="Search"><SearchCategories>'
                                     + entries + '</SearchCategories></PresentationMap>')
                with patch.object(p, "presentation_map", return_value=root):
                    with self.assertRaisesRegex(p.ProbeError, code):
                        p.multi_context_plan(item(), {})

    def test_multi_context_rejects_unscoped_categories(self):
        root = ET.fromstring(
            '<P><PresentationMap type="Search"><SearchCategories>'
            '<Category id="all" mappedId="a"/><Category id="tracks" mappedId="b"/>'
            '</SearchCategories></PresentationMap><SearchCategories>'
            '<Category id="tracks" mappedId="c"/></SearchCategories></P>')
        with patch.object(p, "presentation_map", return_value=root):
            with self.assertRaisesRegex(p.ProbeError, "unscoped_search_categories"):
                p.multi_context_plan(item(), {})

    def test_multi_context_read_only_never_authenticates(self):
        with patch.object(p, "descriptor", return_value=(item(), ENDPOINT)), \
             patch.object(p, "multi_context_plan", return_value=[("all", "private-a"),
                           ("tracks_1", "private-b"), ("tracks_2", "private-c")]), \
             patch.object(p, "local") as local, patch.object(p, "smapi") as smapi:
            confirm = Mock(side_effect=AssertionError("must not prompt"))
            r = p.run("192.168.1.2", confirm=confirm, read_only=True, multi_context=True)
            self.assertEqual(r["status"], "read_only_complete")
            self.assertEqual(r["search_plan_slots"], ["all", "tracks_1", "tracks_2"])
            local.assert_not_called()
            smapi.assert_not_called()
            confirm.assert_not_called()
            self.assertNotIn("private-a", json.dumps(r))

    def test_multi_context_requires_explicit_consent(self):
        with patch.object(p, "descriptor", return_value=(item(), ENDPOINT)), \
             patch.object(p, "multi_context_plan", return_value=[("all", "private-a"),
                           ("tracks_1", "private-b"), ("tracks_2", "private-c")]), \
             patch.object(p, "local") as local, patch.object(p, "smapi") as smapi:
            r = p.run("192.168.1.2", confirm=lambda _: "", multi_context=True)
            self.assertEqual(r["status"], "authorization_not_attempted")
            local.assert_not_called()
            smapi.assert_not_called()

    def test_multi_context_uses_each_exact_mapping_once_and_redacts(self):
        plan = [("all", "private-a"), ("tracks_1", "private-b"), ("tracks_2", "private-c")]
        with patch.object(p, "descriptor", return_value=(item(), ENDPOINT)), \
             patch.object(p, "multi_context_plan", return_value=plan), \
             patch.object(p, "local", side_effect=local_identity()), \
             patch.object(p, "smapi", side_effect=[link(), auth(), search(), search(), search()]) as smapi:
            r = p.run("192.168.1.2", confirm=Mock(side_effect=["LINK", "WEITER", "private-query"]),
                      show_link=Mock(), multi_context=True)
            self.assertEqual(r["status"], "ok")
            self.assertTrue(r["all_searches_completed"])
            self.assertEqual(r["track_count"], 3)
            self.assertEqual([x["slot"] for x in r["metadata_search_results"]], ["all", "tracks_1", "tracks_2"])
            self.assertEqual([x.args[1] for x in smapi.call_args_list],
                             ["getAppLink", "getDeviceAuthToken", "search", "search", "search"])
            self.assertEqual([x.args[2][0][1] for x in smapi.call_args_list[2:]],
                             ["private-a", "private-b", "private-c"])
            for private in ("private-a", "private-b", "private-c", "private-query", DEVICE, HOUSEHOLD, TOKEN, KEY, TRACK):
                self.assertNotIn(private, json.dumps(r))
            self.assertFalse(r["playback_verified"])
            self.assertFalse(r["existing_account_registration_verified"])

    def test_multi_context_stops_on_rejection_and_keeps_previous_counts(self):
        plan = [("all", "private-a"), ("tracks_1", "private-b"), ("tracks_2", "private-c")]
        with patch.object(p, "descriptor", return_value=(item(), ENDPOINT)), \
             patch.object(p, "multi_context_plan", return_value=plan), \
             patch.object(p, "local", side_effect=local_identity()), \
             patch.object(p, "smapi", side_effect=[link(), auth(), search(), p.ProbeError("provider_rejected")]) as smapi:
            r = p.run("192.168.1.2", confirm=Mock(side_effect=["LINK", "WEITER", "private-query"]),
                      show_link=Mock(), multi_context=True)
            self.assertEqual(r["status"], "provider_rejected")
            self.assertEqual(r["active_search_slot"], "tracks_1")
            self.assertFalse(r["all_searches_completed"])
            self.assertEqual(r["track_count"], 1)
            self.assertEqual(smapi.call_count, 4)

    def test_reject_xml_entities(self):
        with self.assertRaisesRegex(p.ProbeError, "unsafe_xml"):
            p.xml(b'<!DOCTYPE x [<!ENTITY secret "private">]><x>&secret;</x>')

    def test_read_only_no_identity_or_remote_auth(self):
        with patch.object(p, "descriptor", return_value=(item(), ENDPOINT)), \
             patch.object(p, "track_mapping", return_value="map"), \
             patch.object(p, "local") as local, patch.object(p, "smapi") as smapi:
            confirm = Mock(side_effect=AssertionError("must not prompt"))
            r = p.run("192.168.1.2", confirm=confirm, read_only=True)
            self.assertEqual(r["status"], "read_only_complete")
            self.assertTrue(r["track_search_mapping_verified"])
            local.assert_not_called()
            smapi.assert_not_called()
            confirm.assert_not_called()

    def test_consent_required(self):
        with patch.object(p, "descriptor", return_value=(item(), ENDPOINT)), \
             patch.object(p, "track_mapping", return_value="map"), \
             patch.object(p, "local") as local, patch.object(p, "smapi") as smapi:
            r = p.run("192.168.1.2", confirm=lambda _: "")
            self.assertEqual(r["status"], "authorization_not_attempted")
            local.assert_not_called()
            smapi.assert_not_called()

    def test_map_failure_prevents_auth(self):
        with patch.object(p, "descriptor", return_value=(item(), ENDPOINT)), \
             patch.object(p, "track_mapping", side_effect=p.ProbeError("track_mapping_not_unique")), \
             patch.object(p, "smapi") as smapi:
            confirm = Mock()
            r = p.run("192.168.1.2", confirm=confirm)
            self.assertEqual(r["status"], "track_mapping_not_unique")
            smapi.assert_not_called()
            confirm.assert_not_called()

    def test_browser_link_only_trusted_and_optional_code(self):
        self.assertEqual(p.browser_link(link()), (URL, CODE, "synthetic-link-id", False))
        bad = link()
        bad.find(".//regUrl").text = "https://bad.test/synthetic"
        with self.assertRaisesRegex(p.ProbeError, "untrusted_https_url"):
            p.browser_link(bad)
        no_browser = ET.fromstring("<getAppLinkResult><authorizeAccount><appUrl>app:foo</appUrl></authorizeAccount></getAppLinkResult>")
        with self.assertRaisesRegex(p.ProbeError, "browser_link_unavailable"):
            p.browser_link(no_browser)

    def test_second_confirmation_before_token_exchange(self):
        with patch.object(p, "descriptor", return_value=(item(), ENDPOINT)), \
             patch.object(p, "track_mapping", return_value="map"), \
             patch.object(p, "local", side_effect=local_identity()), \
             patch.object(p, "smapi", return_value=link()) as smapi:
            r = p.run("192.168.1.2", confirm=Mock(side_effect=["LINK", ""]), show_link=Mock())
            self.assertEqual(r["status"], "authorization_not_completed")
            self.assertTrue(r["browser_link_available"])
            self.assertFalse(r["authorization_verified"])
            self.assertEqual(smapi.call_count, 1)

    def test_full_in_memory_metadata_flow_no_secrets(self):
        with patch.object(p, "descriptor", return_value=(item(), ENDPOINT)), \
             patch.object(p, "track_mapping", return_value="actual-map"), \
             patch.object(p, "local", side_effect=local_identity()), \
             patch.object(p, "smapi", side_effect=[link(), auth(), search()]) as smapi:
            shown = Mock()
            r = p.run("192.168.1.2", confirm=Mock(side_effect=["LINK", "WEITER", "private-search"]), show_link=shown)
            self.assertEqual(r["status"], "ok")
            self.assertEqual(r["track_count"], 1)
            self.assertTrue(r["metadata_search_verified"])
            self.assertTrue(r["authorization_verified"])
            self.assertFalse(r["existing_account_registration_verified"])
            self.assertFalse(r["playback_verified"])
            self.assertEqual([x.args[1] for x in smapi.call_args_list],
                             ["getAppLink", "getDeviceAuthToken", "search"])
            self.assertEqual(smapi.call_args.args[2][0], ("id", "actual-map"))
            self.assertEqual(smapi.call_args.args[-1], (TOKEN, KEY))
            shown.assert_called_once_with(URL, CODE, False)
            for secret in (URL, CODE, TOKEN, KEY, HOUSEHOLD, DEVICE, TRACK, "private-search", "192.168"):
                self.assertNotIn(secret, json.dumps(r))

    def test_no_playback_or_other_remote_actions(self):
        with patch.object(p, "https") as https:
            for action in ("getMediaURI", "getMediaMetadata", "addToQueue", "refreshAuthToken"):
                with self.assertRaisesRegex(p.ProbeError, "action_not_allowed"):
                    p.smapi(ENDPOINT, action, (), (DEVICE, HOUSEHOLD))
            https.assert_not_called()

    def test_credentials_only_after_token_and_xml_escape(self):
        before = p.envelope(p.SMAPI, "getAppLink", (("householdId", HOUSEHOLD),), (DEVICE, HOUSEHOLD, None))
        self.assertNotIn(b"loginToken", before)
        after = p.envelope(p.SMAPI, "search", (("term", "a<&b"),), (DEVICE, HOUSEHOLD, (TOKEN, KEY)))
        self.assertIn(b"loginToken", after)
        self.assertIn(b"a&lt;&amp;b", after)

    def test_no_redirect_or_retry_and_size_limit(self):
        conn = Mock()
        reply = conn.getresponse.return_value
        reply.status = 302
        with self.assertRaisesRegex(p.ProbeError, "http_error"):
            p.request(conn, "GET", "/metadata")
        conn.request.assert_called_once()
        conn.close.assert_called_once()
        reply.status = 200
        reply.read.return_value = b"x" * (p.MAX_BYTES + 1)
        with self.assertRaisesRegex(p.ProbeError, "response_too_large"):
            p.request(conn, "GET", "/metadata")

    def test_local_upnp_arguments_unqualified_and_smapi_unchanged(self):
        ns = p.PREFIX + "SystemProperties:1"
        root = ET.fromstring(p.envelope(ns, "GetString", (("VariableName", "R_TrialZPSerial"),)))
        self.assertEqual(root.get(f"{{{p.SOAP}}}encodingStyle"), p.SOAP_ENCODING)
        action = root.find(f"./{{{p.SOAP}}}Body/{{{ns}}}GetString")
        self.assertEqual(action.find("VariableName").text, "R_TrialZPSerial")
        self.assertIsNone(action.find(f"{{{ns}}}VariableName"))
        remote = ET.fromstring(p.envelope(p.SMAPI, "search", (("term", "a<&b"),)))
        self.assertIsNone(remote.get(f"{{{p.SOAP}}}encodingStyle"))
        self.assertEqual(remote.find(f"./{{{p.SOAP}}}Body/{{{p.SMAPI}}}search/{{{p.SMAPI}}}term").text, "a<&b")

    def test_local_identity_transport(self):
        conn = Mock()
        reply = conn.getresponse.return_value
        reply.status = 200
        ns = p.PREFIX + "SystemProperties:1"
        reply.read.return_value = (f'<s:Envelope xmlns:s="{p.SOAP}"><s:Body>'
            f'<u:GetStringResponse xmlns:u="{ns}"><StringValue>{DEVICE}</StringValue>'
            '</u:GetStringResponse></s:Body></s:Envelope>').encode()
        with patch.object(p.http.client, "HTTPConnection", return_value=conn):
            result = p.local("192.168.1.2", "SystemProperties", "GetString",
                             (("VariableName", "R_TrialZPSerial"),))
        self.assertEqual(p.value(result, "StringValue"), DEVICE)
        args, kwargs = conn.request.call_args
        self.assertEqual(args, ("POST", "/SystemProperties/Control"))
        self.assertEqual(kwargs["headers"]["SOAPAction"], f'"{ns}#GetString"')
        self.assertNotIn(b":VariableName", kwargs["body"])

    def test_safe_local_http_fault_diagnostics(self):
        conn = Mock()
        reply = conn.getresponse.return_value
        reply.status = 500
        fault = (f'<s:Envelope xmlns:s="{p.SOAP}"><s:Body><s:Fault><detail>'
                 f'<UPnPError xmlns="{p.UPNP_CONTROL}"><errorCode>402</errorCode>'
                 '<errorDescription>secret-device-id</errorDescription></UPnPError>'
                 '</detail></s:Fault></s:Body></s:Envelope>').encode()
        for raw, expected in [(fault, 402), (fault.replace(b"402", b"private"), None),
                              (b"x" * (p.MAX_BYTES + 1), None), (b"<!DOCTYPE x><x/>", None)]:
            reply.read.return_value = raw
            with self.assertRaises(p.HttpProbeError) as exc:
                p.request(conn, "POST", "/local", local_upnp=True)
            self.assertEqual(str(exc.exception), "http_error")
            self.assertEqual(exc.exception.http_status, 500)
            self.assertEqual(exc.exception.upnp_error_code, expected)
            self.assertNotIn("secret-device-id", repr(exc.exception))
        reply.read.reset_mock()
        with self.assertRaises(p.HttpProbeError) as exc:
            p.request(conn, "POST", "/remote")
        self.assertIsNone(exc.exception.upnp_error_code)
        reply.read.assert_not_called()

    def test_identity_failures_distinct_and_no_applink(self):
        for local_results, stage, legacy in [
                ([p.HttpProbeError("http_error", 500, 402)], "device_identity_legacy_serial", False),
                ([local_identity()[0], p.HttpProbeError("http_error", 500, 501)], "device_identity_household", True)]:
            with patch.object(p, "descriptor", return_value=(item(), ENDPOINT)), \
                 patch.object(p, "multi_context_plan", return_value=[("all", "private-a"), ("tracks_1", "private-b")]), \
                 patch.object(p, "local", side_effect=local_results), patch.object(p, "smapi") as smapi:
                result = p.run("192.168.1.2", confirm=lambda _: "LINK", multi_context=True)
                self.assertEqual(result["stage"], stage)
                self.assertEqual(result["legacy_device_id_read"], legacy)
                self.assertFalse(result["household_id_read"])
                self.assertEqual(result["http_status"], 500)
                self.assertEqual(result["upnp_error_code"], 501 if legacy else 402)
                self.assertNotIn(DEVICE, json.dumps(result))
                smapi.assert_not_called()

    def test_empty_search_valid_without_track_claim(self):
        self.assertEqual(p.search_counts(ET.fromstring("<searchResult><count>0</count></searchResult>")), (0,0))
        with self.assertRaisesRegex(p.ProbeError, "unexpected_search_response"):
            p.search_counts(ET.fromstring("<searchResult/>"))

    def test_provider_error_no_raw_exception_text(self):
        with patch.object(p, "descriptor", side_effect=RuntimeError("very-private-error")):
            r = p.run("192.168.1.2")
            self.assertEqual(r["status"], "unexpected_error")
            self.assertNotIn("very-private-error", json.dumps(r))

if __name__ == "__main__":
    unittest.main()
