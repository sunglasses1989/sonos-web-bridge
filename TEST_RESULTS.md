# Tests v0.3.2 (24.12.2026)

- python -m unittest discover -s tests -q: 51 passed
- node --test tests/test_search_card.mjs: 10 passed
- node --check tests/test_search_card_browser.cjs: passed
- New regression tests: normalized YouTube Music album search and browse, Apple Music library handling, validation, authenticated view declarations, sanitized error logs, REST transport without WebSocket.
- Live v0.3.1: connected to YouTube Music; direct HA REST search with count=3/48 returned 3/10 album results. Dashboard WebSocket request failed with unknown_command.
- v0.3.2 live HA dashboard acceptance pending. Chromium integration test updated but not executed (browser binary unavailable).
- Tests use synthetic metadata. No actual credentials or account IDs are included. YouTube Music playback, personal library and unverified artist/playlist browsing remain disabled.

## 2026-12-31 — Development branch: group playback and conditional native Play

- Baseline ac1caa58cd2e00e0f17965feff0799439a636bbf.
- 135 Python unit tests and 24 JS unit tests passed.
- Group default, coordinator selection, no redundant join, failed/unknown
  grouping, direct ticket scope, two distinct exact HLS observations, flags
  mismatch, foreign account, owner, replay and native state confirmation
  tested with synthetic fixtures.
- Chromium browser test prepared but local Chromium executable unavailable.
- No live Sonos/YouTube Music playback verified; do not claim completed live
  support. See DIRECT_PLAY.md for conditions and rollback.
