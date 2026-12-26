"""Development-only comparison of already authorised local and catalog metadata.

No media requests, playback commands, new URI construction or account extraction.
Keep the identifiers and native URI in memory. Return only fixed status fields.
"""
from __future__ import annotations

from urllib.parse import parse_qs, unquote, urlsplit

from .native_queue import TrackReference

EXTENSIONS = (".mp4", ".m4a", ".mp3", ".aac", ".flac", ".ogg")
PARAMETERS = {"sid", "sn", "flags"}
NATIVE_SCHEMES = {"x-sonos-http", "x-sonosapi-hls-static"}


def _decode(value: str) -> str:
    for _ in range(3):
        new = unquote(value)
        if new == value:
            break
        value = new
    return value


def _numeric(value) -> bool:
    return isinstance(value, str) and 0 < len(value) <= 20 and value.isascii() and value.isdecimal()


def compare_native_track(uri: str, resource_uri: str | None, catalog: TrackReference) -> dict:
    """Compare exact references, never infer a provider or construct a Play URI.

    A matching URI scheme and catalog identifier alone do not establish account
    equivalence or permission to replay. Treat absent or mismatching data as
    unverified. Only explicitly recognised suffixes are considered.
    """
    result = {"status": "unverified", "scheme_verified": False,
              "resource_uri_matches": False, "object_mapping": "unverified",
              "service_id_matches": False, "account_id_matches": False,
              "numeric_parameters": False, "parameter_set_verified": False,
              "playback_verified": False}
    if not isinstance(uri, str) or (resource_uri is not None and not isinstance(resource_uri, str)) or len(uri) > 8192:
        return result
    try:
        parsed = urlsplit(uri)
        if parsed.scheme not in NATIVE_SCHEMES or parsed.netloc or parsed.fragment:
            return result
        result["scheme_verified"] = True
        result["resource_uri_matches"] = uri == resource_uri
        if resource_uri is not None and not result["resource_uri_matches"]:
            return result
        params = parse_qs(parsed.query, keep_blank_values=True, max_num_fields=32)
        result["parameter_set_verified"] = set(params) == PARAMETERS and all(len(v) == 1 for v in params.values())
        if not result["parameter_set_verified"]:
            return result
        result["numeric_parameters"] = all(_numeric(params[k][0]) for k in PARAMETERS)
        if not result["numeric_parameters"]:
            return result
        result["service_id_matches"] = params["sid"][0] == catalog.service_id
        result["account_id_matches"] = params["sn"][0] == catalog.account_id
        reference, path = _decode(catalog.object_id), _decode(parsed.path)
        if reference and path == reference:
            result["object_mapping"] = "exact"
        elif reference and parsed.scheme == "x-sonos-http":
            matches = [ext for ext in EXTENSIONS if path == reference + ext]
            if len(matches) == 1:
                result["object_mapping"] = "exact_with_known_extension"
                result["extension"] = matches[0]
        if result["object_mapping"] != "unverified":
            result["status"] = "object_mapping_matched"
        return result
    except (ValueError, AttributeError, TypeError):
        return result
