"""Development-only metadata helpers for native Sonos queue handoff.

No network, session creation, playback, URI generation or audio retrieval.
Enable a live caller only after validating the authorised group subscription
and matching the queue context to the observed, successful append operation.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any
from urllib.parse import quote


class QueueContextError(ValueError):
    """A queue or track reference could not be safely resolved."""


def _reference(value: Any, *, maximum: int = 256) -> str:
    """Check an opaque service-supplied reference without altering it."""
    if (
        not isinstance(value, str)
        or not 0 < len(value) <= maximum
        or value in {".", ".."}
        or any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in value)
        or "://" in value
        or "\\" in value
    ):
        raise QueueContextError("Invalid Sonos reference")
    return value


def _object(value: Any) -> dict:
    if not isinstance(value, dict):
        raise QueueContextError("Incomplete Sonos metadata")
    return value


@dataclass(frozen=True, slots=True)
class ActiveQueue:
    group_id: str = field(repr=False)
    queue_id: str = field(repr=False)


@dataclass(frozen=True, slots=True)
class QueueContext:
    group_id: str = field(repr=False)
    service_id: str = field(repr=False)
    account_id: str = field(repr=False)
    queue_id: str = field(repr=False)


@dataclass(frozen=True, slots=True)
class TrackReference:
    service_id: str = field(repr=False)
    account_id: str = field(repr=False)
    object_id: str = field(repr=False)


def active_queue_from_extended_status(frame: Any, expected_group: str) -> ActiveQueue:
    """Extract only the group and queue identity confirmed by live comparison.

    Container service/account IDs do not match the append route. Never use them
    to derive the queue scope.
    """
    expected_group = _reference(expected_group)
    if not isinstance(frame, list) or len(frame) != 2:
        raise QueueContextError("Unexpected Sonos status frame")
    header, body = _object(frame[0]), _object(frame[1])
    if header.get("namespace") != "playbackExtended":
        raise QueueContextError("Unexpected Sonos namespace")
    if header.get("groupId") != expected_group:
        raise QueueContextError("Queue status is not for the selected group")
    if body.get("_objectType") != "extendedPlaybackStatus":
        raise QueueContextError("Unexpected Sonos status type")
    playback = _object(body.get("playback"))
    return ActiveQueue(
        group_id=expected_group,
        queue_id=_reference(playback.get("queueId")),
    )


def bind_queue_context(active: ActiveQueue, confirmed: QueueContext) -> QueueContext:
    """Bind an independently verified server-owned queue scope to live state.

    Discovery and authorization of the confirmed scope are caller obligations;
    this helper only rejects mismatches and opaque reference errors.
    """
    if active.group_id != confirmed.group_id or active.queue_id != confirmed.queue_id:
        raise QueueContextError("Queue scope does not match active state")
    return QueueContext(
        group_id=_reference(confirmed.group_id),
        service_id=_reference(confirmed.service_id),
        account_id=_reference(confirmed.account_id),
        queue_id=_reference(confirmed.queue_id),
    )


def track_from_catalog(item: dict) -> TrackReference:
    """Accept a server-side, already authorised catalog item, never a client URL."""
    item = _object(item)
    resource = item.get("resource", item)
    resource = _object(resource)
    if resource.get("type") != "TRACK":
        raise QueueContextError("Only native track references are supported")
    ident = _object(resource.get("id"))
    return TrackReference(
        service_id=_reference(ident.get("serviceId")),
        account_id=_reference(ident.get("accountId")),
        object_id=_reference(ident.get("objectId"), maximum=2048),
    )


def append_path(context: QueueContext) -> str:
    """Build the observed append route, not a stream or playback URL."""
    group, service, account, queue = (
        quote(_reference(v), safe="")
        for v in (context.group_id, context.service_id, context.account_id, context.queue_id)
    )
    return (
        f"/api/content/v1/groups/{group}/services/{service}/accounts/{account}"
        f"/queues/{queue}/resources?position=-1"
    )


def append_payload(track: TrackReference) -> dict:
    """Send only the three reference fields and the catalog type."""
    return {
        "id": {
            "serviceId": _reference(track.service_id),
            "accountId": _reference(track.account_id),
            "objectId": _reference(track.object_id, maximum=2048),
        },
        "type": "TRACK",
    }
