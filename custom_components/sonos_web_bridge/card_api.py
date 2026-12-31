"""Authenticated dashboard metadata contract independent of HA media-source WS."""
from __future__ import annotations

from typing import Any
from urllib.parse import parse_qs, quote, unquote, urlencode, urlsplit

PREFIX = "media-source://sonos_web_bridge/"
APPLE = "apple_music"
YOUTUBE = "youtube_music"
APPLE_FOLDER = "apple_music/library/resource/"
YOUTUBE_FOLDER = "youtube_music/catalog/"
PAGE_SIZE = 48
YOUTUBE_PAGE_SIZE = 100
SONOS_ICON = "/api/sonos_web_bridge/icon.svg"
CLASSES = {"TRACKS": "track", "ALBUMS": "album", "ARTISTS": "artist", "PLAYLISTS": "playlist"}


def _dict(value: Any) -> dict:
    return value if isinstance(value, dict) else {}


def _class(item: dict) -> str:
    kind = str(_dict(item.get("resource")).get("type") or item.get("type") or "").upper()
    for marker, label in (("ARTIST", "artist"), ("ALBUM", "album"), ("PLAYLIST", "playlist"), ("CONTAINER", "directory"), ("TRACK", "track"), ("SONG", "track")):
        if marker in kind:
            return label
    return "directory" if item.get("enumerable") is True else "track"


def _id(item: dict) -> str:
    value = _dict(item.get("id")).get("objectId") or _dict(_dict(item.get("resource")).get("id")).get("objectId") or item.get("objectId")
    if not isinstance(value, str):
        return ""
    value = unquote(value)
    if len(value) > 2048 or value in (".", "..") or any(ord(c) < 32 for c in value):
        return ""
    return value


def _title(item: dict, kind: str) -> str:
    name = item.get("title") or item.get("name") or "Unbekannter Titel"
    subtitle = item.get("subtitle")
    if not isinstance(subtitle, str) and isinstance(item.get("artists"), list):
        subtitle = ", ".join(
            str(a.get("name")) if isinstance(a, dict) else a
            for a in item["artists"] if isinstance(a, str) or (isinstance(a, dict) and a.get("name"))
        )
    if not subtitle:
        subtitle = _dict(item.get("summary")).get("content")
    return str(name) + (f" - {subtitle}" if kind == "track" and isinstance(subtitle, str) and subtitle else "")


def _thumbnail(item: dict) -> str | None:
    images = item.get("images")
    value = None
    if isinstance(images, list) and images:
        value = _dict(images[0]).get("url")
    elif isinstance(images, dict):
        value = images.get("tile1x1")
        if isinstance(value, dict):
            value = value.get("url")
    if not isinstance(value, str):
        return None
    try:
        parsed = urlsplit(value)
        if parsed.scheme == "https" and parsed.hostname and not parsed.username and not parsed.password:
            return value
    except ValueError:
        pass
    return None


def _folder(provider: str, object_id: str, title: str, offset: int = 0) -> str:
    root = YOUTUBE_FOLDER if provider == YOUTUBE else APPLE_FOLDER
    data = {"label": title}
    if provider == APPLE:
        data["offset"] = offset
    return PREFIX + root + quote(object_id, safe="") + "?" + urlencode(data)


def item_row(item: dict, provider: str, kind: str | None = None) -> dict | None:
    """Normalize a result without relying on HA's evolving BrowseMedia classes."""
    kind = kind or _class(item)
    object_id = _id(item)
    if not object_id:
        return None
    title = _title(item, kind)
    expandable = kind != "track" if provider == APPLE else kind == "album"
    # Never apply Apple's playback URI format to YouTube Music.
    playable = provider == APPLE and kind == "track" and object_id.startswith(("librarytrack:", "song:", "srn:content:audio:track:"))
    if expandable:
        media_id = _folder(provider, object_id, title)
    else:
        media_id = PREFIX + ("track/" if provider == APPLE else "youtube_music/track/") + quote(object_id, safe="")
    return {
        "media_content_id": media_id, "media_class": kind,
        "media_content_type": "audio/aac" if kind == "track" else "music",
        "title": title, "can_play": playable, "can_expand": expandable,
        "thumbnail": _thumbnail(item) or (SONOS_ICON if expandable else None),
    }


def catalog_rows(payload: dict, provider: str, issue=None, direct=None) -> list[dict]:
    rows = []
    for key, kind in CLASSES.items():
        resources = _dict(payload.get(key)).get("resources")
        if not isinstance(resources, list):
            continue
        for item in resources:
            if isinstance(item, dict):
                row = item_row(item, provider, kind)
                if row:
                    if issue and provider == YOUTUBE and kind == "track":
                        token = issue(item, row["title"])
                        if token:
                            row["queue_token"] = token
                    if direct and provider == YOUTUBE and kind == "track":
                        token = direct(item, row["title"])
                        if token:
                            row["play_token"] = token
                    rows.append(row)
    return rows


def _rows(items: Any, provider: str, issue=None, direct=None) -> list[dict]:
    if not isinstance(items, list):
        return []
    rows = []
    for item in items:
        if isinstance(item, dict) and (row := item_row(item, provider)) is not None:
            if issue and provider == YOUTUBE and row["media_class"] == "track":
                token = issue(item, row["title"])
                if token:
                    row["queue_token"] = token
            if direct and provider == YOUTUBE and row["media_class"] == "track":
                token = direct(item, row["title"])
                if token:
                    row["play_token"] = token
            rows.append(row)
    return rows


def _merge(first: list[dict], second: list[dict]) -> list[dict]:
    seen = set()
    unique = []
    for item in first + second:
        key = item["media_content_id"]
        if key not in seen:
            unique.append(item)
            seen.add(key)
    return unique


def _provider(runtime) -> str:
    return YOUTUBE if runtime.status().get("provider") == YOUTUBE else APPLE


async def search(runtime, query: str, personal: bool = False, *, queue_user=None, direct_user=None) -> dict:
    """Return a bounded, normalized result. No raw Sonos response data."""
    query = query.strip()
    if not query or len(query) > 200 or any(ord(c) < 32 for c in query):
        raise ValueError("Invalid query")
    provider = _provider(runtime)
    if personal:
        if provider != APPLE:
            return {"result": []}
        result = await runtime.async_library_search(query, PAGE_SIZE)
        return {"result": _rows(_dict(result).get("items"), APPLE) if _provider(runtime) == APPLE else []}
    if provider == APPLE:
        await runtime.async_prepare_library()
    result = await runtime.async_search(query, PAGE_SIZE)
    # Refresh can select a provider after the request began.
    provider = _provider(runtime)
    issue = (lambda item, title: runtime.queue_beta.issue(queue_user, item, title)) if queue_user and provider == YOUTUBE else None
    direct = (lambda item, title: runtime.native_play.issue(direct_user, item, title)) if direct_user and provider == YOUTUBE else None
    hits = catalog_rows(_dict(result), provider, issue, direct)
    if provider == YOUTUBE:
        return {"result": hits}
    library = await runtime.async_library_search(query, PAGE_SIZE, wait=not hits)
    return {"result": _merge(hits, _rows(_dict(library).get("items"), provider)) if _provider(runtime) == provider else hits}


def _resources(payload: dict) -> tuple[list, int]:
    def total(value, default):
        try:
            return max(default, int(value))
        except (TypeError, ValueError):
            return default
    for key in ("items", "resources", "tracks"):
        collection = payload.get(key)
        if isinstance(collection, list):
            return collection, total(payload.get("total"), len(collection))
        if isinstance(collection, dict) and isinstance(collection.get("items"), list):
            items = collection["items"]
            return items, total(collection.get("total"), len(items))
    sections = _dict(payload.get("sections")).get("items")
    if not isinstance(sections, list):
        sections = [payload.get("section")]
    result, count = [], 0
    for section in sections:
        if isinstance(section, dict) and isinstance(section.get("items"), list):
            result += section["items"]
            count += total(section.get("total"), len(section["items"]))
    return result, count


async def browse(runtime, media_id: str, *, queue_user=None, direct_user=None) -> dict:
    if not isinstance(media_id, str) or len(media_id) > 8192 or not media_id.startswith(PREFIX):
        raise ValueError("Invalid media ID")
    provider = _provider(runtime)
    root = YOUTUBE_FOLDER if provider == YOUTUBE else APPLE_FOLDER
    rest = media_id.removeprefix(PREFIX)
    if not rest.startswith(root):
        raise ValueError("Invalid provider folder")
    encoded, _, raw_query = rest.removeprefix(root).partition("?")
    object_id = unquote(encoded)
    if not object_id or len(object_id) > 2048 or object_id in (".", "..") or any(ord(c) < 32 for c in object_id):
        raise ValueError("Invalid object ID")
    parsed = parse_qs(raw_query)
    title = parsed.get("label", ["Ordner"])[0][:300]
    if provider == YOUTUBE:
        payload = await runtime.async_catalog_resources(object_id, YOUTUBE_PAGE_SIZE)
        offset = 0
    else:
        try:
            offset = int(parsed.get("offset", ["0"])[0])
        except ValueError:
            raise ValueError("Invalid offset") from None
        if not 0 <= offset <= 40000:
            raise ValueError("Invalid offset")
        payload = await runtime.async_library_resources(object_id, offset, PAGE_SIZE)
    # A reauthentication may have changed the active provider; never mix results.
    if _provider(runtime) != provider:
        raise ValueError("Provider changed")
    items, total = _resources(_dict(payload))
    issue = (lambda item, title: runtime.queue_beta.issue(queue_user, item, title)) if queue_user and provider == YOUTUBE else None
    direct = (lambda item, title: runtime.native_play.issue(direct_user, item, title)) if direct_user and provider == YOUTUBE else None
    rows = _rows(items, provider, issue, direct)
    if provider == APPLE and items and offset + len(items) < total:
        rows.append({
            "media_content_id": _folder(provider, object_id, title, offset + len(items)),
            "media_class": "directory", "media_content_type": "music", "title": "Nächste Seite",
            "can_play": False, "can_expand": True, "thumbnail": SONOS_ICON,
        })
    return {"title": title, "children": rows}
