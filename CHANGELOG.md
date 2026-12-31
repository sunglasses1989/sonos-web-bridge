# Changelog

## 0.3.2 — 2026-12-24 (Dashboard REST compatibility)

- Fixes dashboard search failing with Home Assistant's `unknown_command` WebSocket error.
- Dashboard uses authenticated, normalized REST search and browse endpoints, including incremental Apple Music personal library results.
- Live v0.3.1 confirmed YouTube Music connection and 3/10 album metadata results from the direct search API; v0.3.2 live validation pending.
- YouTube Music playback remains disabled. Existing configuration and resource/card type are retained.
- 51 Python and 10 JavaScript unit tests passed; Chromium integration test not run.

## 0.3.1 — 2026-12-24 (YouTube Music, Such- und Browse-Update)

- Provider-Erkennung mit automatischem YouTube-Music-Fallback, Apple-Music-Kompatibilität.
- Live-Metadaten-Diagnose bestätigte die Registrierungsfelder, den dienstbezogenen Suchpfad und die YouTube-Music-Katalog-Navigation. Suche und Browse antworteten mit HTTP 200.
- Dynamische Provider-Anzeige, Album-Navigation und Verzicht auf nicht verifizierte Apple-spezifische Funktionen bei YouTube Music.
- 46 Python- und 9 JavaScript-Unit-Tests erfolgreich. Die Integration und Karte müssen in Home Assistant noch live geprüft werden.
- Keine aktivierte YouTube-Music-Wiedergabe, persönliche Mediathek oder unbestätigte Artist-/Playlist-Navigation. Nächster Schritt: verifiziertes Sonos-Wiedergabeformat.
- Anonymisierte Browser-Metadaten-Diagnose unter `tools/diagnose-youtube-music.js`.

## 0.3.0 — 2026-12-24 (initialer Fork-Release)

- Neue native Lovelace-Suchkarte mit Lautsprecher-Auswahl, direkter Suche und Resultaten im selben Dashboard.
- Filter für Titel, Alben, Künstler und Playlists, Ordnernavigation, deduplizierte inkrementelle persönliche Treffer, Zurück-Funktion und Abspielen von Einzeltiteln über Sonos.
- Verbindungsanzeige und optionaler Login mit bereits konfigurierten Backend-Zugangsdaten.
- Neuer fester statischer JS-Endpunkt; bestehende REST-, Medienquellen-, Session- und Playback-Logik unverändert.
- 39 Python- und 8 JS-Unit-Tests erfolgreich. Chromium-Test enthalten, aber in der aktuellen Umgebung nicht ausführbar. Live-Test noch ausstehend.
- Dokumentation, Installationsbeispiele und Rollback in `DASHBOARD.md`.
- Veröffentlichung im persönlichen Fork: https://github.com/sunglasses1989/sonos-web-bridge. Live-Abnahme steht noch aus.

## 0.2.22 — übernommener Ausgangsstand

Sonos-only Apple Music, Browserless-Login, Session-Refresh, native Media Source, persönliche Mediathek, inkrementelle Suche, Einzeltrack-Wiedergabe. Vorhandene Dokumentation in `README.md` und `PROJECT_PLAN.md`; genaue Release-Historie zwischen v0.2.3 und v0.2.22 ist im gelieferten Archiv nicht vollständig dokumentiert. Keine rückwirkend erfundenen Releases.

## 0.3.3-dev (unreleased) — 2026-12-31

- Default to all configured Sonos players; verify group membership before
  dispatch, reuse group coordinator and expose current-content grouping.
- Separate admin-only native Play ticket and guarded direct handoff with
  automatic reference observations; no manual queue in default UI.
- YouTube Music live direct playback still unverified; no stable release.
