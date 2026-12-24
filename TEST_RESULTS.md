# Tests v0.3.1 (24.12.2026)

- python -m unittest discover -s tests -q: 46 passed
- node --test tests/test_search_card.mjs: 9 passed
- node --check tools/diagnose-youtube-music.js: passed
- Live Sonos Web in user's existing session: two registered services with YouTube Music; per-service search returned album metadata; native household search returned HTTP 200; native catalog resources returned HTTP 200 and 10 entries. Only structural metadata was shared.
- Local Python and JS tests use synthetic provider payloads; no actual credentials or account IDs are included.
- v0.3.1 Home Assistant login/search/browse live acceptance pending. YouTube Music playback, personal library and unverified artist/playlist browsing disabled.
