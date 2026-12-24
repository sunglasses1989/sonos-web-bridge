# Sonos Web Bridge

> **v0.3.2 — Dashboard REST compatibility:** Fixes the dashboard error `unknown_command` by using authenticated REST search and browse endpoints rather than Home Assistant media-source search WebSocket commands. v0.3.1 was verified live to connect to YouTube Music and return album metadata through the direct REST API; v0.3.2 live dashboard validation is pending.

> **v0.3.1 — YouTube Music search and album browse:** This version recognises a registered YouTube Music account, searches its catalog and opens albums inside the dashboard. The observed Sonos Web search and catalog metadata endpoints returned HTTP 200. Playback and personal library support for YouTube Music are not yet enabled; the Home Assistant dashboard acceptance test remains outstanding. Existing Apple Music features remain supported. See [YOUTUBE_MUSIC_STATUS.md](YOUTUBE_MUSIC_STATUS.md).

[![Open your Home Assistant instance and open this repository inside HACS.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=sunglasses1989&repository=sonos-web-bridge&category=integration)

Sonos Web Bridge is a Home Assistant custom integration that exposes Apple Music and YouTube Music catalog metadata through the Sonos Web API used by `play.sonos.com`.

The integration is intentionally Sonos-only. It does not use the Apple Music API, MusicKit, Music Assistant, Sonos favorites, or an iframe. Apple Music access works through the Apple Music account that is already linked inside the user's Sonos household.

## Current Scope

Apple Music retains its original browsing, search and playback support. YouTube Music supports catalog search and album navigation.

Supported today:

- Browserless Sonos sign-in from the Home Assistant config flow.
- Periodic Sonos Web session refresh.
- Home Assistant media source named `Sonos Web Bridge`.
- Apple Music root view with `Personal Mediathek`, `Apple Music Library`, and Sonos browse entry points such as Browse Our Picks, Featured Playlists, Daily Top 100, radio, and genre stations.
- Personal library browsing for titles, albums, artists, and playlists where Sonos exposes those containers.
- Parallel catalog search and incremental, account-scoped personal-library lookup.
- Playback of Sonos Apple Music track IDs on Home Assistant Sonos media players.

Not supported today:

- YouTube Music track playback, personal-library browsing, and direct artist or playlist navigation (not yet verified).
- Other music services.
- Playback on non-Sonos players such as the Home Assistant web browser player.
- Direct Apple Music API or MusicKit access.
- Multi-factor or interactive Sonos login flows that cannot be completed by the browserless Okta flow.

This fork is based on [MephistoJB/sonos-web-bridge](https://github.com/MephistoJB/sonos-web-bridge).

## Embedded dashboard search (v0.3.0)

The new `custom:sonos-web-bridge-search-card` displays search results, filters,
folder navigation, and Sonos speaker selection directly in an existing Lovelace
dashboard. It reuses the existing Apple Music catalog and personal library search
without opening the native media browser dialog. Track playback is routed through
the existing Home Assistant media source for Apple Music. Starting with v0.3.1, YouTube Music catalog search and album navigation use the same embeddable card; playback is not enabled for that provider.

Register `/api/sonos_web_bridge/search-card.js?v=0.3.2` as a JavaScript module
resource and add a manual dashboard card:

```yaml
type: custom:sonos-web-bridge-search-card
entities:
  - media_player.living_room_sonos
```

See [DASHBOARD.md](DASHBOARD.md) for a frontend-only test with v0.2.22,
installation, update, rollback and live acceptance checks. The card is experimental
until tested on a real Home Assistant and Sonos installation.

## Installation

### HACS

1. Click the HACS button at the top of this README.
2. Open the repository in HACS and add it as category `Integration`.
3. Download `Sonos Web Bridge`.
4. Restart Home Assistant.
5. Go to **Settings > Devices & services > Add integration**.
6. Search for `Sonos Web Bridge`.
7. Enter the Sonos account credentials for the household where Apple Music or YouTube Music is already configured.

### Manual

1. Copy `custom_components/sonos_web_bridge` into your Home Assistant `custom_components` directory.
2. Restart Home Assistant.
3. Add `Sonos Web Bridge` from **Settings > Devices & services**.

## Configuration

The config flow asks for:

- Sonos email
- Sonos password
- Refresh interval in hours, default `24`
- Refresh threshold in hours, default `48`

The Sonos password is stored by Home Assistant as config-entry data and is used only by the integration backend for login and refresh. The frontend never stores Sonos credentials or Sonos Web cookies.

The options flow also contains Psono fields for private local test setups. They are optional and are not required for normal HACS installation.

## Session Refresh

At startup, and then every refresh interval, the integration checks whether the stored Sonos Web session is missing or close to expiry. If the session needs renewal, it logs in through Sonos again and stores the updated cookies in Home Assistant storage.

The bridge keeps its own cookies, isolated from the shared Home Assistant cookie jar. A replacement session only becomes active after Sonos has returned a valid session cookie, household and supported music-service registration and the integration has saved them. A failed renewal leaves the previous session and search index intact.

An expired or missing cookie, HTTP 401/403 or a redirect to sign-in triggers one shared login for concurrent requests. For temporary gateway errors (500, 502, 503 or 504), the bridge retries only the affected GET up to three times, with short pauses, unless the server supplies Retry-After. It does not repeat credential submissions or playback commands on server errors. Persistent outages can still interrupt browsing and search.

## Media Browser

Open **Media > Sonos Web Bridge > Apple Music**.

The first level contains:

- `Personal Mediathek`: direct shortcuts to personal titles, albums, artists, and playlists.
- `Apple Music Library`: the Sonos/Apple library root, including nodes such as `Recently Added`.
- Sonos browse pages such as `Browse Our Picks`, `Featured Playlists`, `Daily Top 100`, and radio/station views.

When a Sonos media player is selected in Home Assistant, track items are exposed as playable `audio/aac` media-source items. Home Assistant then resolves the media-source track ID to a Sonos playback URI before handing it to the Sonos player.

## Services

The integration registers these Home Assistant services:

- `sonos_web_bridge.login`
- `sonos_web_bridge.refresh`
- `sonos_web_bridge.discover`
- `sonos_web_bridge.search`
- `sonos_web_bridge.library_tracks`
- `sonos_web_bridge.library_resources`
- `sonos_web_bridge.play_media`

Example playback service data:

```yaml
entity_id: media_player.living_room_sonos
media_content_id: media-source://sonos_web_bridge/track/librarytrack%3Ai.example
```

## HTTP API

The integration also exposes authenticated Home Assistant HTTP endpoints for custom dashboards or cards:

- `GET /api/sonos_web_bridge/status`
- `POST /api/sonos_web_bridge/login`
- `GET /api/sonos_web_bridge/discover`
- `GET /api/sonos_web_bridge/search?q=Song&count=20`
- `GET /api/sonos_web_bridge/library/tracks?offset=0&count=100`
- `GET /api/sonos_web_bridge/library/resources?object_id=libraryfolder%3Af.3&offset=0&count=100`

## Search behavior since v0.2.21

The Home Assistant media browser searches the Sonos Apple Music catalog while a shared task
reads personal library pages. The first response includes the catalog and any matching
items already indexed. An empty catalog result waits for the current batch so a personal
match can still be found. The standard HA browser displays a single response per search.
Re-running a query can reveal later additions.

Dashboard clients use authenticated REST endpoints from v0.3.2 onward:
`GET /api/sonos_web_bridge/card/search?q=<query>&personal=0`, returning normalized `result` rows.
Display the result immediately. For Apple Music only, send another request with `personal=1`.
Folder navigation uses `GET /api/sonos_web_bridge/card/browse?media_id=<encoded ID>`, returning title and children.
This second call waits for the current batch and returns personal matches only. Append unseen
media IDs in order, preserving the original media type and selection. Discard replies for
superseded searches. The follow-up starts no additional scan or catalog request.

A search can trigger up to four pages of 100 items within an eight-second budget. The
worker rotates between albums, tracks, playlists and artists and resumes from the previous
offsets. Concurrent searches share it. New batches start at most once every 30 seconds,
only on demand. The in-memory index holds at most 40,000 entries, expires after one hour
and resets on account change, reauthentication or unload. Results from a large library
can be incomplete and changes can take time to appear. Catalog search stays live.
The existing REST catalog endpoint and playback services are unchanged.

## Development

Run the lightweight checks before publishing a release:

```bash
python -m compileall custom_components/sonos_web_bridge
python -m unittest discover -s tests
```

Release checklist:

1. Keep all work on `main`.
2. Update `manifest.json` version.
3. Run tests.
4. Push `main`.
5. Create a GitHub release for the matching tag so HACS can discover it.

Brand assets are intentionally present twice:

- `brand/icon.png` and `brand/logo.png` are used by HACS repository listings.
- `custom_components/sonos_web_bridge/brand/` is used by Home Assistant after installation.

## Notes

Sonos Web Bridge uses private Sonos Web endpoints that can change without notice. This integration should be treated as experimental until the Sonos Web flow has proven stable over time.
