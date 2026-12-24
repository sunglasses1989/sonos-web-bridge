# Tests v0.3.2 (24.12.2026)

- python -m unittest discover -s tests -q: 51 passed
- node --test tests/test_search_card.mjs: 10 passed
- node --check tests/test_search_card_browser.cjs: passed
- New regression tests: normalized YouTube Music album search and browse, Apple Music library handling, validation, authenticated view declarations, sanitized error logs, REST transport without WebSocket.
- Live v0.3.1: connected to YouTube Music; direct HA REST search with count=3/48 returned 3/10 album results. Dashboard WebSocket request failed with unknown_command.
- v0.3.2 live HA dashboard acceptance pending. Chromium integration test updated but not executed (browser binary unavailable).
- Tests use synthetic metadata. No actual credentials or account IDs are included. YouTube Music playback, personal library and unverified artist/playlist browsing remain disabled.
