"""Experimental direct Sonos control with automatic, fail-closed verification.

Only native HLS references of the already registered provider may be handed to
HA's own Sonos player. No media downloads, credential extraction, queue writes,
or new provider authorization. All observations remain in RAM.
"""
from __future__ import annotations

import asyncio
import re
import time
from urllib.parse import parse_qs, urlsplit

from .native_queue import QueueContextError, track_from_catalog
from .native_transport import compare_native_track
from .native_verify import ENTITY, VerifyError, resolve_player, read_position, state_native_uri
from .queue_beta import QueueBeta, BetaError

HLS = "x-sonosapi-hls-static"
OPAQUE = re.compile(r"[A-Za-z0-9._~-]{1,2048}")
TTL = 3600


def eligible(payload, identity):
    section = payload.get("TRACKS") if isinstance(payload, dict) else None
    items = section.get("resources", []) if isinstance(section, dict) else []
    if not isinstance(items, list):
        return set()
    tracks = set()
    for item in items[:100]:
        try:
            ref = track_from_catalog(item)
            resource = item.get("resource", item)
            if (resource.get("playable", item.get("playable")) is True
                    and item.get("playable", True) is True
                    and (ref.service_id, ref.account_id) == identity[1:3]):
                tracks.add(ref)
        except (QueueContextError, TypeError, AttributeError):
            pass
    return tracks


def observe(uri, resource_uri, tracks):
    """Require an exact literal HLS object ID with independently matching DIDL.

    Do not assume that a Web service/account ID equals local sid/sn. The
    equality must hold on each observation; the query is retained verbatim.
    """
    if not isinstance(uri, str) or not resource_uri or uri != resource_uri:
        return None
    try:
        parsed = urlsplit(uri)
        if parsed.scheme != HLS or not OPAQUE.fullmatch(parsed.path):
            return None
        matches = []
        for ref in tracks:
            report = compare_native_track(uri, resource_uri, ref)
            if (report["status"] == "object_mapping_matched"
                    and report["object_mapping"] == "exact"
                    and report["service_id_matches"] and report["account_id_matches"]
                    and report["parameter_set_verified"] and report["numeric_parameters"]
                    and parsed.path == ref.object_id):
                matches.append(ref)
        if len(matches) == 1:
            return matches[0], parsed.query
    except (ValueError, TypeError):
        pass
    return None


class NativePlay:
    def __init__(self, runtime, clock=time.monotonic):
        self.runtime = runtime
        self.clock = clock
        self.tickets = QueueBeta(runtime, clock)  # isolated track-token cache; never calls a queue method
        self.lock = asyncio.Lock()
        self.binding = None
        self.samples = {}
        self.query = None
        self.expires = 0

    def clear(self):
        self.tickets.clear()
        self.binding = self.query = None
        self.samples.clear()
        self.expires = 0

    def issue(self, user, item, title):
        return self.tickets.issue(user, item, title)

    def _record(self, binding, sample):
        if self.binding != binding or self.expires <= self.clock():
            self.binding = binding
            self.query = None
            self.samples.clear()
        if sample is None:
            # Do not retain a previously learned model across a conflicting
            # live observation. Missing/ambiguous samples cannot authorize play.
            self.samples.clear()
            self.query = None
            return False
        ref, query = sample
        if self.query != query:
            self.samples.clear()
            self.query = query
        if len(self.samples) < 2:
            self.samples[ref.object_id] = True
        self.expires = self.clock() + TTL
        return len(self.samples) >= 2

    async def play(self, user, token, entity, requested):
        runtime = self.runtime
        if (not isinstance(requested, list) or not 1 <= len(requested) <= 32
                or any(not isinstance(id, str) or not ENTITY.fullmatch(id) for id in requested)
                or len(set(requested)) != len(requested) or entity not in requested):
            raise BetaError("invalid_request")
        async with self.lock:
            candidate = self.tickets._get(self.tickets.candidates, token, user)
            self.tickets._check(candidate)
            address = resolve_player(runtime.hass, entity, require_playing=False)
            state = runtime.hass.states.get(entity)
            members = state.attributes.get("group_members")
            if (not isinstance(members, list) or not members or members[0] != entity
                    or len(members) != len(requested) or set(members) != set(requested)):
                raise BetaError("native_coordinator_required")
            original_members = tuple(members)
            binding = (candidate.client, candidate.identity, entity, address)
            current_uri = state_native_uri(runtime.hass, entity)
            sample = None
            if state.state == "playing":
                title = state.attributes.get("media_title")
                if not current_uri or not isinstance(title, str) or not 0 < len(title.strip()) <= 200:
                    raise BetaError("native_reference_missing")
                # Metadata only, same authenticated provider as the selected result.
                payload = await runtime.async_search(title.strip(), 48)
                self.tickets._check(candidate)
                async with asyncio.timeout(12):
                    try:
                        uri, didl = await runtime.hass.async_add_executor_job(read_position, address)
                    except VerifyError:
                        raise BetaError("native_reference_missing") from None
                if current_uri != uri:
                    raise BetaError("native_reference_changed")
                sample = observe(uri, didl, eligible(payload, candidate.identity))
            async with runtime._refresh_lock:
                self.tickets._check(candidate)
                if (resolve_player(runtime.hass, entity, require_playing=False) != address
                        or state_native_uri(runtime.hass, entity) != current_uri
                        or tuple(runtime.hass.states.get(entity).attributes.get("group_members", [])) != original_members):
                    raise BetaError("native_reference_changed")
                if state.state == "playing":
                    ready = self._record(binding, sample)
                else:
                    ready = self.binding == binding and self.expires > self.clock() and len(self.samples) >= 2
                if not ready:
                    count = len(self.samples) if self.binding == binding and self.expires > self.clock() else 0
                    return {"status": "native_mapping_unverified", "verified_samples": min(count, 2),
                            "playback_verified": False}
                selected = candidate.track
                if not OPAQUE.fullmatch(selected.object_id):
                    raise BetaError("native_reference_unsupported")
                # Exact opaque path only; no guessed service/account/flags,
                # no Apple-specific extension, no external URL, no raw ID to UI.
                target = f"{HLS}:{selected.object_id}?{self.query}"
                params = parse_qs(urlsplit(target).query)
                if params.get("sid") != [selected.service_id] or params.get("sn") != [selected.account_id]:
                    raise BetaError("native_mapping_unverified")
                try:
                    async with asyncio.timeout(15):
                        await runtime.hass.services.async_call("media_player", "play_media",
                            {"entity_id": entity, "media_content_id": target, "media_content_type": "music"}, blocking=True)
                except Exception:
                    raise BetaError("native_play_unconfirmed") from None
            # A successful service call is not proof of playback. Read the
            # native HA state, wait for exact target, and never retry the write.
            for _ in range(24):
                if (state_native_uri(runtime.hass, entity) == target
                        and tuple(runtime.hass.states.get(entity).attributes.get("group_members", [])) == original_members):
                    return {"status": "native_play_confirmed", "playback_verified": True}
                await asyncio.sleep(.25)
            return {"status": "native_play_unconfirmed", "playback_verified": False}
