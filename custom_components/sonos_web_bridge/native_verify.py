"""Read-only, admin-triggered native Sonos catalog reference verification."""
from __future__ import annotations

import asyncio
import http.client
import ipaddress
import re
import xml.etree.ElementTree as ET
from urllib.parse import urlsplit

from .native_queue import QueueContextError, track_from_catalog
from .native_transport import compare_native_track, NATIVE_SCHEMES

SOAP = "http://schemas.xmlsoap.org/soap/envelope/"
NS = "urn:schemas-upnp-org:service:AVTransport:1"
MAX = 1024 * 1024
PRIVATE = tuple(ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))
ENTITY = re.compile(r"media_player\.[a-z0-9_]+")


class VerifyError(Exception):
    """Fixed error code; never include private information."""


def private_address(url):
    try:
        parsed = urlsplit(str(url))
        if parsed.scheme != "http" or parsed.port not in (None, 1400) or parsed.username or parsed.password:
            raise ValueError()
        address = ipaddress.IPv4Address(parsed.hostname)
        if not any(address in n for n in PRIVATE):
            raise ValueError()
        return str(address)
    except (ValueError, TypeError, AttributeError):
        raise VerifyError("native_address_unavailable") from None


def resolve_player(hass, entity_id, *, require_playing=True):
    """Only use the selected registered Sonos media player's Visit URL."""
    if not isinstance(entity_id, str) or not ENTITY.fullmatch(entity_id):
        raise VerifyError("invalid_player")
    from homeassistant.helpers import entity_registry, device_registry
    entry = entity_registry.async_get(hass).async_get(entity_id)
    state = hass.states.get(entity_id)
    if not entry or entry.platform != "sonos" or not entry.device_id or not state or state.state in ("unavailable", "unknown") or (require_playing and state.state != "playing"):
        raise VerifyError("player_not_playing_or_not_sonos")
    device = device_registry.async_get(hass).async_get(entry.device_id)
    if not device or not entry.config_entry_id or entry.config_entry_id not in device.config_entries:
        raise VerifyError("native_address_unavailable")
    return private_address(device.configuration_url)


def xml(value):
    try:
        if isinstance(value, bytes):
            value = value.decode("utf-8-sig")
        if len(value.encode("utf-8")) > MAX or "<!DOCTYPE" in value.upper() or "<!ENTITY" in value.upper():
            raise ValueError()
        return ET.fromstring(value)
    except (ValueError, UnicodeError, ET.ParseError, AttributeError):
        raise VerifyError("native_metadata_invalid") from None


def read_metadata(raw):
    body = xml(raw).find(f"{{{SOAP}}}Body")
    response = None if body is None else body.find(f"{{{NS}}}GetPositionInfoResponse")
    if response is None:
        raise VerifyError("native_metadata_invalid")
    fields = {e.tag.rsplit("}", 1)[-1]: e.text for e in response}
    uri, metadata = fields.get("TrackURI"), fields.get("TrackMetaData")
    if not uri or not metadata or metadata == "NOT_IMPLEMENTED":
        raise VerifyError("native_track_missing")
    didl = xml(metadata)
    items = [e for e in didl.iter() if e.tag.rsplit("}", 1)[-1] == "item"]
    if len(items) != 1:
        raise VerifyError("native_track_missing")
    resources = [e.text for e in items[0] if e.tag.rsplit("}", 1)[-1] == "res"]
    classes = [e.text for e in items[0] if e.tag.rsplit("}", 1)[-1] == "class"]
    if len(resources) != 1 or not resources[0] or classes != ["object.item.audioItem.musicTrack"]:
        raise VerifyError("native_track_missing")
    return uri, resources[0]


def read_position(address):
    """One fixed local SOAP metadata request, never fetch the returned resource."""
    address = private_address(f"http://{address}:1400")
    body = (f'<s:Envelope xmlns:s="{SOAP}" s:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/">'
            f'<s:Body><u:GetPositionInfo xmlns:u="{NS}"><InstanceID>0</InstanceID>'
            '</u:GetPositionInfo></s:Body></s:Envelope>').encode()
    conn = http.client.HTTPConnection(address, 1400, timeout=8)
    try:
        conn.request("POST", "/MediaRenderer/AVTransport/Control", body=body,
                     headers={"Content-Type": "text/xml; charset=utf-8",
                              "SOAPAction": f'"{NS}#GetPositionInfo"', "Connection": "close"})
        response = conn.getresponse()
        if response.status != 200:
            raise VerifyError("native_read_failed")
        return read_metadata(response.read(MAX + 1))
    except (OSError, http.client.HTTPException):
        raise VerifyError("native_read_failed") from None
    finally:
        conn.close()


def compare_catalog(payload, uri, resource_uri, service_id, account_id):
    """Only compare exact playable tracks in the connected provider account."""
    section = payload.get("TRACKS") if isinstance(payload, dict) else None
    items = section.get("resources") if isinstance(section, dict) else None
    eligible = set()
    if isinstance(items, list):
        for item in items[:100]:
            try:
                track = track_from_catalog(item)
                resource = item.get("resource", item)
                if (resource.get("playable", item.get("playable")) is True
                        and item.get("playable", True) is not False
                        and (track.service_id, track.account_id) == (service_id, account_id)):
                    eligible.add(track)
            except (QueueContextError, AttributeError, TypeError):
                continue
    report = {"status": "no_eligible_tracks", "eligible_tracks": len(eligible),
              "matched_tracks": 0, "playback_verified": False}
    if not eligible:
        return report
    responses = [compare_native_track(uri, resource_uri, track) for track in eligible]
    matches = [r for r in responses if r["status"] == "object_mapping_matched"]
    report["matched_tracks"] = len(matches)
    if len(matches) == 1:
        report.update(matches[0])
    else:
        report.update({k: responses[0][k] for k in (
            "scheme_verified", "resource_uri_matches", "parameter_set_verified",
            "numeric_parameters", "service_id_matches", "account_id_matches")})
        report["status"] = "ambiguous_match" if matches else "no_object_match"
    return report


def state_native_uri(hass, entity_id):
    """Use only the registered Sonos entity's current native track reference."""
    state = hass.states.get(entity_id)
    value = state.attributes.get("media_content_id") if state and state.state == "playing" else None
    if isinstance(value, str) and 0 < len(value) <= 8192:
        try:
            if urlsplit(value).scheme in NATIVE_SCHEMES:
                return value
        except ValueError:
            pass
    return None


async def verify(runtime, entity_id, query):
    if not isinstance(query, str) or not 0 < len(query.strip()) <= 200 or any(ord(c) < 32 for c in query):
        raise VerifyError("invalid_request")
    if not runtime.status().get("authenticated") or runtime.status().get("provider") != "youtube_music":
        raise VerifyError("provider_unavailable")
    address = resolve_player(runtime.hass, entity_id)
    # Query may refresh the session; take the actual identity returned by it.
    payload = await runtime.async_search(query.strip(), 48)
    client = runtime.client
    state = client.state
    identity = (state.household_id, state.service_id, state.account_id, state.provider)
    if not all(identity) or identity[-1] != "youtube_music":
        raise VerifyError("provider_unavailable")
    if resolve_player(runtime.hass, entity_id) != address:
        raise VerifyError("player_changed")
    # HA's own Sonos state can expose the reference even when a grouped
    # player does not supply a complete DIDL resource. Never pretend that
    # the fallback independently verified the DIDL resource.
    state_uri = state_native_uri(runtime.hass, entity_id)
    try:
        async with asyncio.timeout(12):
            uri, resource_uri = await runtime.hass.async_add_executor_job(read_position, address)
    except VerifyError as err:
        if str(err) != "native_track_missing" or state_uri is None:
            raise
        uri, resource_uri = state_uri, None
    if resolve_player(runtime.hass, entity_id) != address:
        raise VerifyError("player_changed")
    after_uri = state_native_uri(runtime.hass, entity_id)
    if state_uri != after_uri or (state_uri is not None and uri != state_uri):
        raise VerifyError("player_changed")
    if runtime.client is not client or identity != (client.state.household_id, client.state.service_id, client.state.account_id, client.state.provider):
        raise VerifyError("session_changed")
    return compare_catalog(payload, uri, resource_uri, identity[1], identity[2])
