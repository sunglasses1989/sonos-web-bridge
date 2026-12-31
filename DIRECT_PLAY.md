# Direct playback development — 2026-12-31

Development branch: dev/v0.3.3-native-sonos. Baseline: ac1caa58cd2e00e0f17965feff0799439a636bbf. Stable release v0.3.2 and main remain unchanged. This is an experimental development commit, not a released version.

## Dashboard

Configure the entity IDs of the existing native Home Assistant Sonos players
(not stale Music Assistant entities). Multiple configured players are selected
as "Alle Lautsprecher" by default. Selecting an individual player does not
ungroup it. For grouped playback, the first group member reported by HA is
the coordinator. A join is sent only on an explicit playback/grouping action,
never when loading the dashboard. Already grouped rooms are not joined again.
Unknown/offline/conflicting states and groups containing other rooms are
rejected; playback waits for confirmed membership. A separate button can
group the currently playing Sonos content without selecting a new title.

Example:
```yaml
type: custom:sonos-web-bridge-search-card
title: Sonos Suche
group_all: true
entities:
  - media_player.room_one
  - media_player.room_two
```

Resource: /api/sonos_web_bridge/search-card.js?v=0.3.3-native-play1

## Native YouTube Music

Search and album navigation use the already authenticated Sonos Web catalog.
Admin search/browse receives short-lived opaque direct-play tickets for
explicitly playable tracks bound to the active service, account and session.
The Play button invokes a distinct admin-only endpoint, never manual queue
management. The historical queue beta appears only when both queue_beta:true
and native_verify:false are explicitly set; remove those options. Read-only
legacy diagnostics are opt-in (native_verify:true).

On Play, the backend automatically reads currently playing native Sonos
metadata from the registered coordinator and searches its current title using
the existing authorized catalog. It requires an exact literal HLS item ID,
independently matching DIDL URI, and exact numeric service/account/flags
parameters. Two distinct live tracks with identical parameter strings and
binding are required before native handoff. No inference of service/account
equivalence, no fallback to Apple Music URI formats, no external stream
extraction, reauthorization, or alternative provider. Calibration is RAM-only,
bounded, for the same session/coordinator and expires after at most one hour
without fresh evidence. Incorrect or missing samples fail closed. If a model
is confirmed, HA's media_player.play_media gets an opaque native HLS URI;
one request only; actual HA playing state and exact reference/group must be
observed before success is reported. No queue creation, clearing or append.
The direct route is conditional: the user's hardware may not expose matching
IDs or accept the native HLS handoff. If so, there is no confirmed direct
playback route in this development environment. The normal Sonos app remains
the provider-authorized playback control. No claim of live YTM success.

## Test / install / rollback

Python: python -m unittest discover -s tests
JS: node --test tests/*.mjs
Browser test: CHROMIUM_PATH=/usr/bin/chromium npm run test:browser
Locally: 135 Python and 24 JS unit tests passed (synthetic); Chromium wrapper
present but executable missing, browser integration test could not launch.
Physical speaker/HA and music-service playback cannot be tested here.

Install the development commit via HACS update.install, restart HA and update
the JS resource version above, hard refresh. Native player entities must be
configured. A first click can show 0/2 or 1/2 observations. This is not playback
failure due to queue; no command was issued. Another normally playing track
and fresh search can provide the second independent observation if supported.
No raw URI, token, IP, session, account identifiers or logs are required.
Rollback: install baseline ac1caa58cd2e00e0f17965feff0799439a636bbf or stable
v0.3.2, restart HA, restore previous search-card resource. Existing account need
not be removed or relinked.

Sources:
- https://www.home-assistant.io/actions/media_player.join/
- https://www.home-assistant.io/integrations/sonos/
- https://docs.sonos.com/reference/playbacksession-loadcloudqueue-sessionid
- https://docs.sonos.com/docs/playback-objects
