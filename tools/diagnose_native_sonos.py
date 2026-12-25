#!/usr/bin/env python3
"""Read-only local Sonos MusicServices capability probe.

Only ListAvailableServices is sent to a locally selected RFC1918 address.
No account data, auth flow, queue, playback, media URI or audio is requested.
Only an allowlisted, anonymised summary is emitted or written to disk.
"""
from __future__ import annotations

import getpass
import http.client
import ipaddress
import json
import sys
import warnings
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import urlsplit

SERVICE = "urn:schemas-upnp-org:service:MusicServices:1"
ACTION = "ListAvailableServices"
PATH = "/MusicServices/Control"
MAX_BYTES = 2 * 1024 * 1024
TIMEOUT = 8
LOCAL_NETWORKS = tuple(ipaddress.ip_network(s) for s in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))
AUTH_MODES = {
    "anonymous": "Anonymous", "userid": "UserId", "devicelink": "DeviceLink",
    "applink": "AppLink", "oauth": "OAuth", "oauth2": "OAuth2",
}
SOAP_NS = "http://schemas.xmlsoap.org/soap/envelope/"
REQUEST = (
    '<?xml version="1.0" encoding="utf-8"?>'
    f'<s:Envelope xmlns:s="{SOAP_NS}">'
    f'<s:Body><u:{ACTION} xmlns:u="{SERVICE}"/></s:Body></s:Envelope>'
).encode("utf-8")


class MetadataError(ValueError):
    """Malformed or unsupported metadata."""


def local_ipv4(value: str) -> str:
    """Require an explicit private IPv4 address; never discover or use DNS."""
    try:
        address = ipaddress.IPv4Address(value.strip())
    except (ValueError, AttributeError):
        raise MetadataError("invalid_local_ipv4") from None
    if not any(address in network for network in LOCAL_NETWORKS):
        raise MetadataError("invalid_local_ipv4")
    return str(address)


def xml_root(value: str | bytes) -> ET.Element:
    try:
        if isinstance(value, bytes):
            value = value.decode("utf-8-sig")
        if len(value.encode("utf-8")) > MAX_BYTES:
            raise MetadataError("response_too_large")
        # No DTD or entity definitions; ordinary escaped XML is supported.
        if "<!DOCTYPE" in value.upper() or "<!ENTITY" in value.upper():
            raise MetadataError("unsafe_xml")
        return ET.fromstring(value)
    except (UnicodeError, ET.ParseError, TypeError, AttributeError):
        raise MetadataError("invalid_xml") from None


def local_name(element: ET.Element) -> str:
    return element.tag.rsplit("}", 1)[-1]


def is_https(value: str | None) -> bool:
    if not value:
        return False
    try:
        url = urlsplit(value)
        return bool(url.scheme.lower() == "https" and url.hostname and not url.username and not url.password)
    except ValueError:
        return False


def summary(response: bytes) -> dict:
    """Parse only service capability fields, never output opaque values."""
    root = xml_root(response)
    if root.tag != f"{{{SOAP_NS}}}Envelope":
        raise MetadataError("unexpected_soap_response")
    body = root.find(f"{{{SOAP_NS}}}Body")
    if body is None:
        raise MetadataError("unexpected_soap_response")
    expected = body.find(f"{{{SERVICE}}}{ACTION}Response")
    if expected is None:
        if body.find(f"{{{SOAP_NS}}}Fault") is not None:
            raise MetadataError("soap_fault")
        raise MetadataError("unexpected_soap_response")
    descriptors = [el for el in expected if local_name(el) == "AvailableServiceDescriptorList"]
    if len(descriptors) != 1 or not descriptors[0].text:
        raise MetadataError("missing_service_descriptor")
    services = xml_root(descriptors[0].text)
    if local_name(services) != "Services":
        raise MetadataError("unexpected_service_descriptor")
    candidates = [
        el for el in services
        if local_name(el) == "Service"
        and "".join(el.get("Name", "").casefold().split()) == "youtubemusic"
    ]
    result = {
        "status": "ok",
        "youtube_music_advertised": bool(candidates),
        "unique_descriptor": len(candidates) == 1,
        "matching_service_count": len(candidates),
        # The advertised descriptor is not a proof of account registration.
        "account_registration_verified": False,
        "playback_verified": False,
    }
    if len(candidates) != 1:
        return result
    service = candidates[0]
    policies = [el for el in service if local_name(el) == "Policy"]
    auth = policies[0].get("Auth", "") if len(policies) == 1 else ""
    result.update(
        auth_mode=AUTH_MODES.get(auth.casefold(), "Unknown"),
        service_id_present=bool(service.get("Id")),
        secure_smapi_endpoint_present=is_https(service.get("SecureUri")),
        presentation_map_present=any(
            local_name(el) == "PresentationMap" and bool(el.get("Uri"))
            for el in service.iter()
        ),
        manifest_present=any(
            local_name(el) == "Manifest" and bool(el.get("Uri"))
            for el in service
        ),
    )
    return result


def probe(address: str) -> dict:
    """Send exactly one read-only SOAP request; no redirects, retries or proxies."""
    conn = None
    try:
        address = local_ipv4(address)
        conn = http.client.HTTPConnection(address, 1400, timeout=TIMEOUT)
        conn.set_debuglevel(0)
        conn.request("POST", PATH, body=REQUEST, headers={
            "Content-Type": "text/xml; charset=utf-8",
            "SOAPAction": f'"{SERVICE}#{ACTION}"',
            "Connection": "close",
        })
        response = conn.getresponse()
        if response.status != 200:
            return {"status": "http_error", "http_status": response.status}
        raw = response.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            return {"status": "response_too_large"}
        return summary(raw)
    except MetadataError as exc:
        # Messages are fixed literals under our control, never server text.
        return {"status": str(exc)}
    except TimeoutError:
        return {"status": "timeout"}
    except (OSError, http.client.HTTPException):
        return {"status": "connection_error"}
    except Exception:
        return {"status": "unexpected_error"}
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass


def save_log(result: dict, directory: Path = Path(".")) -> str | None:
    text = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    for i in range(100):
        name = "sonos-native-diagnose.json" if i == 0 else f"sonos-native-diagnose-{i}.json"
        try:
            with (directory / name).open("x", encoding="utf-8") as file:
                file.write(text)
            return name
        except FileExistsError:
            continue
        except OSError:
            break
    return None


def main() -> int:
    # No address in command line, logs, or output. Refuse a non-hidden prompt.
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            address = getpass.getpass("Lokale IPv4-Adresse des Sonos-Lautsprechers (nur lokal): ")
    except (EOFError, KeyboardInterrupt, OSError, getpass.GetPassWarning):
        print(json.dumps({"status": "local_input_unavailable"}))
        return 2
    result = probe(address)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    filename = save_log(result)
    print(f"Anonymisiertes Log: {filename}" if filename else "Log konnte nicht gespeichert werden.")
    return 0 if result.get("status") == "ok" else 1


if __name__ == "__main__":
    sys.exit(main())
