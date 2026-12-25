"""Opt-in, admin-only, single-append Sonos Web queue experiment.

The operator supplies the exact recently observed append path (no auth data).
An authorized group and queue GET are preconditions, not proof of active queue.
No direct play, automatic retries, credentials, or persistent queue bindings.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import re
import secrets
import time
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import unquote, urlsplit, quote

from .native_queue import QueueContext, QueueContextError, TrackReference, append_path, append_payload, track_from_catalog

TRACK_TTL = 300
CONFIRM_TTL = 60
MAX_TRACKS = 512
MAX_PENDING = 16
PATH = re.compile(r"/api/content/v1/groups/([^/]+)/services/([^/]+)/accounts/([^/]+)/queues/([^/]+)/resources")
TOKEN = re.compile(r"[A-Za-z0-9_-]{43}")


class BetaError(Exception):
    """Fixed error code, no private detail."""


def parse_append_path(value: Any) -> QueueContext:
    if (not isinstance(value, str) or not 0 < len(value) <= 4096
            or any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in value)
            or "\\" in value):
        raise BetaError("invalid_queue_path")
    try:
        url = urlsplit(value)
        if ((url.scheme or url.netloc) and (url.scheme != "https" or url.netloc != "play.sonos.com")) or url.fragment or "#" in value:
            raise BetaError("invalid_queue_path")
        match = PATH.fullmatch(url.path)
        if not match or url.query != "position=-1":
            raise BetaError("invalid_queue_path")
        parts = []
        for raw in match.groups():
            if re.search(r"%(?![0-9A-Fa-f]{2})", raw):
                raise BetaError("invalid_queue_path")
            part = unquote(raw, errors="strict")
            if any(c in part for c in "/\\%?#") or part in (".", ".."):
                raise BetaError("invalid_queue_path")
            parts.append(part)
        ctx = QueueContext(*parts)
        append_path(ctx)  # validates length, whitespace and control characters
        return ctx
    except (ValueError, UnicodeError, QueueContextError):
        raise BetaError("invalid_queue_path") from None


def group_snapshot(payload: Any, group_id: str) -> tuple[str, str]:
    """Only an exact, unique group ID with a coherent coordinator and members."""
    groups = payload.get("groups") if isinstance(payload, dict) else None
    if not isinstance(groups, list) or len(groups) > 256:
        raise BetaError("group_schema_unverified")
    matches = [g for g in groups if isinstance(g, dict) and g.get("id") == group_id]
    if len(matches) != 1:
        raise BetaError("group_not_found")
    group = matches[0]
    name, coordinator, members = group.get("name"), group.get("coordinatorId"), group.get("playerIds")
    if (not isinstance(name, str) or not name.strip() or len(name) > 256
            or not isinstance(coordinator, str) or not coordinator
            or not isinstance(members, list) or not 1 <= len(members) <= 128
            or any(not isinstance(p, str) or not p or len(p) > 256 for p in members)
            or len(set(members)) != len(members) or coordinator not in members):
        raise BetaError("group_schema_unverified")
    encoded = json.dumps([group_id, name, coordinator, sorted(members)], ensure_ascii=True)
    return name, hashlib.sha256(encoded.encode()).hexdigest()


def queue_snapshot(payload: Any) -> tuple[int, str]:
    """Validate a recognizable queue resource list; never return private metadata."""
    if not isinstance(payload, dict) or any(k in payload for k in ("error", "errorCode", "fault")):
        raise BetaError("queue_schema_unverified")
    resources = payload.get("resources")
    if not isinstance(resources, list) or len(resources) > 5000:
        raise BetaError("queue_schema_unverified")
    if any(not isinstance(item, dict) for item in resources):
        raise BetaError("queue_schema_unverified")
    # A stable fingerprint of the returned page, not proof of the active queue.
    canonical = json.dumps(resources, sort_keys=True, ensure_ascii=True, separators=(",", ":"))
    return len(resources), hashlib.sha256(canonical.encode()).hexdigest()


@dataclass(frozen=True, repr=False)
class Candidate:
    user: str
    client: Any
    identity: tuple
    track: TrackReference
    title: str
    expires: float


@dataclass(frozen=True, repr=False)
class Pending:
    candidate: Candidate
    context: QueueContext
    group_hash: str
    queue_hash: str
    expires: float


class QueueBeta:
    def __init__(self, runtime, clock=time.monotonic):
        self.runtime = runtime
        self.clock = clock
        self.candidates: dict[str, Candidate] = {}
        self.pending: dict[str, Pending] = {}
        self.lock = asyncio.Lock()

    def clear(self):
        self.candidates.clear()
        self.pending.clear()

    def _prune(self):
        now = self.clock()
        for cache in (self.candidates, self.pending):
            for key, entry in list(cache.items()):
                if entry.expires <= now:
                    del cache[key]

    def _identity(self, client):
        state = client.state
        if (not client.status().get("authenticated") or state.provider != "youtube_music"
                or not all((state.household_id, state.service_id, state.account_id))):
            raise BetaError("session_unavailable")
        return (state.household_id, state.service_id, state.account_id, state.provider)

    def _check(self, candidate):
        if self.runtime.client is not candidate.client or self._identity(candidate.client) != candidate.identity:
            raise BetaError("session_changed")
        if candidate.expires <= self.clock():
            raise BetaError("track_expired")

    def issue(self, user: str, item: dict, title: str) -> str | None:
        """Only exact, playable server catalog tracks from the existing account."""
        try:
            client = self.runtime.client
            identity = self._identity(client)
            track = track_from_catalog(item)
            resource = item.get("resource", item)
            if resource.get("playable", item.get("playable")) is not True or ("playable" in item and item["playable"] is not True):
                return None
            if (track.service_id, track.account_id) != identity[1:3]:
                return None
        except (BetaError, QueueContextError, AttributeError, TypeError):
            return None
        self._prune()
        if len(self.candidates) >= MAX_TRACKS:
            self.candidates.pop(next(iter(self.candidates)))
        key = secrets.token_urlsafe(32)
        self.candidates[key] = Candidate(user, client, identity, track, title[:300], self.clock() + TRACK_TTL)
        return key

    def _get(self, cache, token, user):
        self._prune()
        if not isinstance(token, str) or not TOKEN.fullmatch(token):
            raise BetaError("invalid_token")
        entry = cache.get(token)
        owner = entry.candidate.user if isinstance(entry, Pending) else getattr(entry, "user", None)
        if entry is None or owner != user:
            raise BetaError("expired_or_unknown")
        del cache[token]  # one-shot even if a read or write fails
        return entry

    async def _preflight(self, candidate, context):
        self._check(candidate)
        try:
            async with asyncio.timeout(12):
                group_data = await candidate.client.queue_beta_read(
                    "/api/control/households/" + quote(candidate.identity[0], safe="") + "/groups")
        except Exception:
            raise BetaError("group_read_failed") from None
        name, group_hash = group_snapshot(group_data, context.group_id)
        try:
            async with asyncio.timeout(12):
                queue_data = await candidate.client.queue_beta_read(append_path(context).split("?", 1)[0])
        except Exception:
            raise BetaError("queue_read_failed") from None
        count, queue_hash = queue_snapshot(queue_data)
        self._check(candidate)
        return name, group_hash, count, queue_hash

    async def prepare(self, user, track_token, path):
        context = parse_append_path(path)
        async with self.lock, self.runtime._refresh_lock:
            candidate = self._get(self.candidates, track_token, user)
            for key, entry in list(self.pending.items()):
                if entry.candidate.user == user:
                    del self.pending[key]
            name, group_hash, count, queue_hash = await self._preflight(candidate, context)
            key = secrets.token_urlsafe(32)
            if len(self.pending) >= MAX_PENDING:
                self.pending.pop(next(iter(self.pending)))
            expiry = min(candidate.expires, self.clock() + CONFIRM_TTL)
            self.pending[key] = Pending(candidate, context, group_hash, queue_hash, expiry)
            return {"status": "confirm_required", "confirmation": key, "group": name,
                    "title": candidate.title, "queue_page_count": count,
                    "expires_in": max(0, int(expiry - self.clock())),
                    "active_queue_verified": False}

    async def commit(self, user, confirmation, confirmed_active):
        if confirmed_active is not True:
            raise BetaError("confirmation_required")
        async with self.lock, self.runtime._refresh_lock:
            pending = self._get(self.pending, confirmation, user)
            candidate = pending.candidate
            _, group_hash, _, queue_hash = await self._preflight(candidate, pending.context)
            if pending.expires <= self.clock():
                raise BetaError("expired_or_unknown")
            if group_hash != pending.group_hash or queue_hash != pending.queue_hash:
                raise BetaError("group_or_queue_changed")
            self._check(candidate)
            try:
                async with asyncio.timeout(15):
                    await candidate.client.queue_beta_append(pending.context, candidate.track)
            except Exception:
                # A network or response error may occur after the server applied the write.
                # Consume the confirmation and NEVER retry.
                raise BetaError("append_unconfirmed") from None
            return {"status": "append_accepted", "playback_started": False, "active_queue_verified": False}
