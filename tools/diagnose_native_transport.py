#!/usr/bin/env python3
"""Read-only local metadata probe. Never retrieves audio, logs URIs or changes playback."""
import getpass
import http.client
import ipaddress
import json
import warnings
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import urlsplit, parse_qs

NS = "urn:schemas-upnp-org:service:AVTransport:1"
SOAP = "http://schemas.xmlsoap.org/soap/envelope/"
MAX = 1024 * 1024
SCHEMES = {"x-sonos-http", "x-sonos-vli", "x-sonosapi-stream", "x-sonosapi-radio",
           "x-rincon", "x-rincon-queue", "x-rincon-cpcontainer", "x-sonos-spotify",
           "x-sonosapi-hls", "x-sonosapi-hls-static", "x-sonos-https",
           "x-sonosapi-http", "x-sonosapi-https", "http", "https"}
PRIVATE = tuple(ipaddress.ip_network(x) for x in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))


def xml(value):
    if isinstance(value, bytes):
        value = value.decode("utf-8-sig")
    if len(value.encode("utf-8")) > MAX or "<!DOCTYPE" in value.upper() or "<!ENTITY" in value.upper():
        raise ValueError("invalid_xml")
    return ET.fromstring(value)


def local_name(e):
    return e.tag.rsplit("}", 1)[-1]


def uri_shape(value):
    if not value or value == "NOT_IMPLEMENTED":
        return {"present": False}
    try:
        parsed = urlsplit(value)
        params = parse_qs(parsed.query, keep_blank_values=True, max_num_fields=64)
        return {"present": True, "scheme": parsed.scheme if parsed.scheme in SCHEMES else "other",
                "service_parameter_present": bool(params.get("sid")),
                "account_parameter_present": bool(params.get("sn")),
                "flags_parameter_present": bool(params.get("flags")),
                "sonos_scheme_family": parsed.scheme.startswith(("x-sonos-", "x-sonosapi-")),
                "service_parameter_numeric": len(params.get("sid", [])) == 1 and params["sid"][0].isdigit(),
                "account_parameter_numeric": len(params.get("sn", [])) == 1 and params["sn"][0].isdigit(),
                "flags_parameter_numeric": len(params.get("flags", [])) == 1 and params["flags"][0].isdigit()}
    except ValueError:
        return {"present": True, "scheme": "unclassified"}


def metadata_shape(value):
    if not value or value == "NOT_IMPLEMENTED":
        return {"present": False}
    try:
        root = xml(value)
        items = [e for e in root.iter() if local_name(e) == "item"]
        if len(items) != 1:
            return {"present": True, "single_item": False}
        item = items[0]
        tags = {local_name(e) for e in item.iter()}
        classes = [e.text for e in item.iter() if local_name(e) == "class"]
        resources = [e.text for e in item.iter() if local_name(e) == "res"]
        return {"present": True, "single_item": True, "item_id_present": bool(item.get("id")),
                "parent_id_present": bool(item.get("parentID")),
                "music_track": "object.item.audioItem.musicTrack" in classes,
                "service_descriptor_present": "desc" in tags,
                "resource_count": min(len(resources), 100),
                "resource_uri": uri_shape(resources[0]) if len(resources) == 1 else {"present": False}}
    except (ValueError, UnicodeError, ET.ParseError):
        return {"present": True, "parsed": False}


def summary(raw):
    root = xml(raw)
    body = root.find(f"{{{SOAP}}}Body")
    response = None if body is None else body.find(f"{{{NS}}}GetPositionInfoResponse")
    if response is None:
        return {"status": "unexpected_soap_response"}
    fields = {local_name(e): e.text for e in response}
    return {"status": "ok", "track_uri": uri_shape(fields.get("TrackURI")),
            "track_metadata": metadata_shape(fields.get("TrackMetaData"))}


def probe(address):
    conn = None
    try:
        ip = ipaddress.IPv4Address(address.strip())
        if not any(ip in n for n in PRIVATE):
            return {"status": "invalid_local_ipv4"}
        conn = http.client.HTTPConnection(str(ip), 1400, timeout=8)
        body = (f'<s:Envelope xmlns:s="{SOAP}" s:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/">'
                f'<s:Body><u:GetPositionInfo xmlns:u="{NS}"><InstanceID>0</InstanceID>'
                '</u:GetPositionInfo></s:Body></s:Envelope>').encode()
        conn.request("POST", "/MediaRenderer/AVTransport/Control", body=body,
                     headers={"Content-Type": "text/xml; charset=utf-8",
                              "SOAPAction": f'"{NS}#GetPositionInfo"', "Connection": "close"})
        resp = conn.getresponse()
        if resp.status != 200:
            return {"status": "http_error", "http_status": resp.status}
        raw = resp.read(MAX + 1)
        if len(raw) > MAX:
            return {"status": "response_too_large"}
        return summary(raw)
    except (ValueError, ET.ParseError, UnicodeError):
        return {"status": "invalid_address_or_metadata"}
    except (OSError, http.client.HTTPException):
        return {"status": "connection_error"}
    finally:
        if conn is not None:
            conn.close()


def main():
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            address = getpass.getpass("Lokale Sonos-IP (nur lokal): ")
    except (EOFError, KeyboardInterrupt, OSError, getpass.GetPassWarning):
        print('{"status":"local_input_unavailable"}')
        return
    result = probe(address)
    report = json.dumps(result, indent=2, ensure_ascii=False)
    print(report)
    for i in range(100):
        path = Path(f"sonos-native-transport-{i}.json")
        try:
            with path.open("x", encoding="utf-8") as f:
                f.write(report + "\n")
            print(f"Anonymisiertes Log: {path.name}")
            break
        except FileExistsError:
            continue
        except OSError:
            print("Log konnte nicht gespeichert werden.")
            break


if __name__ == "__main__":
    main()
