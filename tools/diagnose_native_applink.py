#!/usr/bin/env python3
"""Isolated YouTube Music SMAPI capability + optional AppLink metadata test.

No third-party packages; no account/queue/playback writes to Sonos.
The provider may change its account link on explicit user authorization.
No media URI requests, raw response logging, token persistence or discovery.
"""
from __future__ import annotations

import getpass
import http.client
import ipaddress
import json
import ssl
import sys
import warnings
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import urlsplit

SOAP = "http://schemas.xmlsoap.org/soap/envelope/"
SMAPI = "http://www.sonos.com/Services/1.1"
PREFIX = "urn:schemas-upnp-org:service:"
MAX_BYTES = 2 * 1024 * 1024
TIMEOUT = 12
NETWORKS = tuple(ipaddress.ip_network(n) for n in (
    "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))
PROVIDER = ("google.com", "googleapis.com", "youtube.com")
PUBLIC_META = PROVIDER + ("gstatic.com", "googleusercontent.com", "sonos.com")
BROWSER = ("google.com", "youtube.com")
LOCAL_ACTIONS = {
    ("MusicServices", "ListAvailableServices"),
    ("SystemProperties", "GetString"),
    ("DeviceProperties", "GetHouseholdID"),
}
REMOTE_ACTIONS = {"getAppLink", "getDeviceAuthToken", "search"}


class ProbeError(Exception):
    """Only fixed diagnostic codes may escape the transport/parser."""


def name(el):
    return el.tag.rsplit("}", 1)[-1]


def children(el, key):
    return [child for child in el if name(child) == key]


def one(el, key):
    values = children(el, key)
    if len(values) != 1:
        raise ProbeError("unexpected_response")
    return values[0]


def value(el, key):
    return required(one(el, key).text)


def required(text):
    if not isinstance(text, str) or not text.strip() or len(text) > 8192:
        raise ProbeError("missing_or_invalid_value")
    if any(ord(c) < 32 or ord(c) == 127 for c in text):
        raise ProbeError("missing_or_invalid_value")
    return text


def xml(raw):
    try:
        text = raw.decode("utf-8-sig") if isinstance(raw, bytes) else raw
        if len(text.encode("utf-8")) > MAX_BYTES:
            raise ProbeError("response_too_large")
        if "<!DOCTYPE" in text.upper() or "<!ENTITY" in text.upper():
            raise ProbeError("unsafe_xml")
        return ET.fromstring(text)
    except (UnicodeError, ET.ParseError, TypeError, AttributeError):
        raise ProbeError("invalid_xml") from None


def private_ip(text):
    try:
        ip = ipaddress.IPv4Address(text.strip())
        if any(ip in net for net in NETWORKS):
            return str(ip)
    except (ValueError, AttributeError):
        pass
    raise ProbeError("invalid_local_ipv4")


def safe_url(text, domains):
    try:
        url = urlsplit(required(text))
        host = (url.hostname or "").lower()
        if (url.scheme.lower() == "https" and url.port in (None, 443)
                and not url.username and not url.password and not url.fragment
                and not any(c.isspace() for c in text)
                and not any(c in text for c in ("\\", "<", ">", '"'))
                and any(host == d or host.endswith("." + d) for d in domains)):
            return url
    except (ValueError, ProbeError):
        pass
    raise ProbeError("untrusted_https_url")


def envelope(namespace, action, params=(), credentials=None):
    root = ET.Element(f"{{{SOAP}}}Envelope")
    if credentials:
        device, household, token = credentials
        header = ET.SubElement(root, f"{{{SOAP}}}Header")
        creds = ET.SubElement(header, f"{{{namespace}}}credentials")
        for key, val in (("deviceId", device), ("deviceProvider", "Sonos")):
            ET.SubElement(creds, f"{{{namespace}}}{key}").text = val
        ET.SubElement(creds, f"{{{namespace}}}context")
        if token:
            login = ET.SubElement(creds, f"{{{namespace}}}loginToken")
            for key, val in (("token", token[0]), ("key", token[1]),
                             ("householdId", household)):
                ET.SubElement(login, f"{{{namespace}}}{key}").text = val
    body = ET.SubElement(root, f"{{{SOAP}}}Body")
    request = ET.SubElement(body, f"{{{namespace}}}{action}")
    for key, val in params:
        ET.SubElement(request, f"{{{namespace}}}{key}").text = str(val)
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def response(raw, namespace, action):
    root = xml(raw)
    if root.tag != f"{{{SOAP}}}Envelope":
        raise ProbeError("unexpected_response")
    body = root.find(f"{{{SOAP}}}Body")
    if body is None:
        raise ProbeError("unexpected_response")
    if body.find(f"{{{SOAP}}}Fault") is not None:
        raise ProbeError("soap_fault")
    result = body.find(f"{{{namespace}}}{action}Response")
    if result is None or len(body) != 1:
        raise ProbeError("unexpected_response")
    return result


def request(conn, method, path, body=None, action=None):
    headers = {"User-Agent": "Sonos-Web-Bridge-Diagnostic/0.3.3",
               "Connection": "close", "Accept-Encoding": "identity"}
    if action:
        headers.update({"Content-Type": "text/xml; charset=utf-8", "SOAPAction": action})
    try:
        conn.set_debuglevel(0)
        conn.request(method, path, body=body, headers=headers)
        result = conn.getresponse()
        if result.status != 200:
            # No redirects, automatic retry or fault detail; never relay server content.
            if result.status in (401, 403):
                raise ProbeError("provider_rejected" if isinstance(conn, http.client.HTTPSConnection)
                                 else "local_http_error")
            raise ProbeError("http_error")
        raw = result.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            raise ProbeError("response_too_large")
        return raw
    finally:
        conn.close()


def local(ip, service, action, params=()):
    if (service, action) not in LOCAL_ACTIONS:
        raise ProbeError("action_not_allowed")
    namespace = PREFIX + service + ":1"
    raw = request(http.client.HTTPConnection(private_ip(ip), 1400, timeout=TIMEOUT),
                  "POST", f"/{service}/Control", envelope(namespace, action, params),
                  f'"{namespace}#{action}"')
    return response(raw, namespace, action)


def https(url, domains, method="GET", body=None, action=None):
    target = safe_url(url, domains)
    path = target.path or "/"
    if target.query:
        path += "?" + target.query
    conn = http.client.HTTPSConnection(target.hostname, 443, timeout=TIMEOUT,
                                       context=ssl.create_default_context())
    return request(conn, method, path, body, action)


def descriptor(ip):
    data = local(ip, "MusicServices", "ListAvailableServices")
    services = xml(one(data, "AvailableServiceDescriptorList").text)
    if name(services) != "Services":
        raise ProbeError("unexpected_service_descriptor")
    items = [el for el in children(services, "Service")
             if "".join(el.get("Name", "").casefold().split()) == "youtubemusic"]
    if len(items) != 1:
        raise ProbeError("service_not_unique")
    item = items[0]
    if one(item, "Policy").get("Auth") != "AppLink":
        raise ProbeError("applink_not_advertised")
    endpoint = item.get("SecureUri")
    safe_url(endpoint, PROVIDER)
    return item, endpoint


def track_mapping(item):
    maps = [el.get("Uri") for el in item.iter()
            if name(el) == "PresentationMap" and el.get("Uri")]
    if not maps:
        manifests = [el.get("Uri") for el in children(item, "Manifest") if el.get("Uri")]
        if len(manifests) != 1:
            raise ProbeError("manifest_not_unique")
        try:
            manifest = json.loads(https(manifests[0], PUBLIC_META))
            maps = [manifest["presentationMap"]["uri"]]
        except (KeyError, TypeError, ValueError, UnicodeError):
            raise ProbeError("manifest_map_missing") from None
    if len(maps) != 1:
        raise ProbeError("presentation_map_not_unique")
    root = xml(https(maps[0], PUBLIC_META))
    mapped = set()
    for section in root.iter():
        if name(section) == "SearchCategories":
            for category in children(section, "Category"):
                if category.get("id") == "tracks" and category.get("mappedId"):
                    mapped.add(required(category.get("mappedId")))
    if len(mapped) != 1:
        raise ProbeError("track_mapping_not_unique")
    return mapped.pop()


def smapi(endpoint, action, params, identity, token=None):
    if action not in REMOTE_ACTIONS:
        raise ProbeError("action_not_allowed")
    device, household = identity
    raw = https(endpoint, PROVIDER, "POST",
                envelope(SMAPI, action, params, (device, household, token)),
                f'"{SMAPI}#{action}"')
    return one(response(raw, SMAPI, action), action + "Result")


def browser_link(reply):
    auth = one(reply, "authorizeAccount")
    if not children(auth, "deviceLink"):
        raise ProbeError("browser_link_unavailable")
    link = one(auth, "deviceLink")
    url = value(link, "regUrl")
    safe_url(url, BROWSER)
    code = value(link, "linkCode")
    ids = children(link, "linkDeviceId")
    if len(ids) > 1:
        raise ProbeError("unexpected_response")
    link_id = required(ids[0].text) if ids else None
    show = children(link, "showLinkCode")
    if len(show) > 1 or (show and show[0].text not in ("true", "false", "1", "0")):
        raise ProbeError("unexpected_response")
    return url, code, link_id, bool(show and show[0].text in ("true", "1"))


def search_counts(reply):
    # Match explicit track metadata only; do not claim playable or account mapping.
    tracks = [el for el in children(reply, "mediaMetadata")
              if len(children(el, "id")) == 1 and bool(children(el, "id")[0].text)
              and len(children(el, "itemType")) == 1
              and children(el, "itemType")[0].text == "track"]
    containers = children(reply, "mediaCollection")
    counts = children(reply, "count")
    if len(counts) != 1 or not (counts[0].text or "").isdigit():
        raise ProbeError("unexpected_search_response")
    count = int(counts[0].text)
    if count > 5 or count != len(children(reply, "mediaMetadata")) + len(containers):
        raise ProbeError("unexpected_search_response")
    return count, len(tracks)


def hidden(prompt):
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        return getpass.getpass(prompt)


def private_browser_instructions(url, code, show):
    # Sensitive URL/code deliberately shown only locally on the user's interactive terminal.
    # Never in the shareable output/log; user must not share that part of terminal history.
    with open("/dev/tty", "w", encoding="utf-8") as tty:
        tty.write("\nPRIVATE ANMELDUNG – NICHT TEILEN ODER ABFOTOGRAFIEREN.\n"
                  "Öffne die folgende HTTPS-Adresse lokal im Browser; prüfe die Google-Domain.\n")
        tty.write(url + "\n")
        if show:
            tty.write("Nur wenn Google danach fragt, lokaler Verknüpfungscode: " + code + "\n")
        tty.write("Keine Passwörter im Terminal eingeben. Verwende dein bisheriges Konto.\n"
                  "Abbrechen, falls Google eine bestehende Verbindung ersetzen soll.\n")


def run(ip, confirm=hidden, show_link=private_browser_instructions, read_only=False):
    result = {"status": "ok", "stage": "descriptor", "applink_advertised": False,
              "track_search_mapping_verified": False, "browser_link_available": False,
              "authorization_verified": False, "metadata_search_verified": False,
              "result_count": 0, "track_count": 0,
              "existing_account_registration_verified": False, "playback_verified": False}
    try:
        item, endpoint = descriptor(ip)
        result["applink_advertised"] = True
        result["stage"] = "presentation_map"
        category = track_mapping(item)
        result["track_search_mapping_verified"] = True
        result["stage"] = "authorization_consent"
        if read_only:
            result["status"] = "read_only_complete"
            return result
        print("Track-Suche ist im Service-Mapping ausgewiesen.")
        print("Eine neue Provider-Autorisierung kann die bestehende Kontoverknüpfung beeinflussen.")
        if confirm("Nur für einen separaten AppLink-Test LINK eingeben (Enter = Abbruch): ") != "LINK":
            result["status"] = "authorization_not_attempted"
            return result
        result["stage"] = "device_identity"
        device = value(local(ip, "SystemProperties", "GetString",
                             (("VariableName", "R_TrialZPSerial"),)), "StringValue")
        household = value(local(ip, "DeviceProperties", "GetHouseholdID"), "CurrentHouseholdID")
        identity = device, household
        result["stage"] = "getAppLink"
        reply = smapi(endpoint, "getAppLink", (("householdId", household),), identity)
        url, code, link_id, show = browser_link(reply)
        result["browser_link_available"] = True
        show_link(url, code, show)
        result["stage"] = "authorization_callback"
        if confirm("Nach erfolgreicher Anmeldung WEITER eingeben (Enter = Abbruch): ") != "WEITER":
            result["status"] = "authorization_not_completed"
            return result
        result["stage"] = "getDeviceAuthToken"
        params = [("householdId", household), ("linkCode", code)]
        if link_id is not None:
            params.append(("linkDeviceId", link_id))
        reply = smapi(endpoint, "getDeviceAuthToken", params, identity)
        token = value(reply, "authToken"), value(reply, "privateKey")
        result["authorization_verified"] = True
        result["stage"] = "metadata_search"
        term = confirm("Suchbegriff (nur lokal, nicht im Log; Enter = Abbruch): ").strip()
        if not term:
            result["status"] = "search_not_attempted"
            return result
        term = required(term)
        if len(term) > 200:
            raise ProbeError("invalid_search_term")
        reply = smapi(endpoint, "search", (("id", category), ("term", term),
                      ("index", 0), ("count", 5)), identity, token)
        result["result_count"], result["track_count"] = search_counts(reply)
        result["metadata_search_verified"] = True
        result["stage"] = "complete"
    except ProbeError as exc:
        result["status"] = str(exc)
    except (EOFError, KeyboardInterrupt, getpass.GetPassWarning):
        result["status"] = "cancelled"
    except TimeoutError:
        result["status"] = "timeout"
    except (OSError, http.client.HTTPException):
        result["status"] = "connection_error"
    except Exception:
        result["status"] = "unexpected_error"
    return result


def save(result):
    # Exclusive creation; never overwrite an existing log.
    for n in range(100):
        path = Path("sonos-native-applink" + (f"-{n}" if n else "") + ".json")
        try:
            with path.open("x", encoding="utf-8") as handle:
                json.dump(result, handle, indent=2, ensure_ascii=False)
                handle.write("\n")
            return path.name
        except FileExistsError:
            continue
        except OSError:
            break
    return None


def main():
    if sys.argv[1:] not in ([], ["--read-only"]):
        print("Verwendung: python3 diagnose_native_applink.py [--read-only]")
        return 2
    try:
        ip = hidden("Lokale IPv4-Adresse des Sonos-Lautsprechers (nur lokal): ")
    except (EOFError, KeyboardInterrupt, OSError, getpass.GetPassWarning):
        print('{"status":"local_input_unavailable"}')
        return 2
    result = run(ip, read_only=sys.argv[1:] == ["--read-only"])
    print("\nAnonymisiertes Ergebnis – nur diesen JSON-Bereich teilen:")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    path = save(result)
    print("Anonymisiertes Log: " + path if path else "Log konnte nicht gespeichert werden.")
    return 0 if result["status"] in ("ok", "read_only_complete", "authorization_not_attempted",
                                      "authorization_not_completed", "search_not_attempted") else 1


if __name__ == "__main__":
    sys.exit(main())
