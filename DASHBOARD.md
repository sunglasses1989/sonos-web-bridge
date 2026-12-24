# Sonos-Suche direkt im Home-Assistant-Dashboard (v0.3.2)

Update von v0.3.0/0.3.1: In HACS auf v0.3.2 aktualisieren, Home Assistant neu starten, die vorhandene Ressourcen-URL auf `/api/sonos_web_bridge/search-card.js?v=0.3.2` ändern und Browser neu laden. Keine Integration oder Karte löschen. Bei YouTube Music zunächst Anmeldung, Suche und Öffnen eines Albums prüfen. Die Wiedergabe ist für YouTube Music bewusst deaktiviert.

Stand: 24.12.2026. Ausgangsbasis: Sonos Web Bridge v0.2.22.

## Ziel

Die Suche bleibt innerhalb des bestehenden Lovelace-Dashboards. Eine neue Karte zeigt einen Sonos-Lautsprecher-Wähler, das Suchfeld, Filter und Treffer. Alben, Künstler und Playlists lassen sich in der Karte öffnen; abspielbare Titel werden an den ausgewählten Sonos-Player übergeben. Es werden keine Dialoge, neuen Browserfenster, Iframes oder Sonos-Favoriten verwendet.

Seit v0.3.1 unterstützt die Karte auch YouTube Music für Katalogsuche und Album-Navigation. YouTube-Music-Wiedergabe und persönliche Mediathek sind noch nicht freigegeben. Die vorhandene Apple-Music-Media-Source bleibt erhalten. Direkte Wiedergabe kompletter Alben und Playlists ist nicht Teil dieses Releases; sie werden zunächst geöffnet, danach kann ein Titel ausgewählt werden. Die Wiedergabe ist auf je einen Sonos-Player bzw. eine bereits bestehende Sonos-Gruppe ausgelegt.

## Variante A — zuerst risikolos mit v0.2.22 testen

Die Bridge muss bereits installiert und funktionsfähig sein. Der Media Browser muss die Sonos-Web-Bridge-Suche unterstützen.

1. Aus diesem Paket die Datei `custom_components/sonos_web_bridge/static/sonos-search-card.js` nach `/config/www/sonos-search-card.js` auf Home Assistant kopieren. Falls `www` neu angelegt wurde, Home Assistant einmal neu starten.
2. Unter **Einstellungen → Dashboards → Ressourcen** (gegebenenfalls erweiterten Modus im Profil einschalten) eine JavaScript-Modul-Ressource mit `/local/sonos-search-card.js?v=0.3.0` hinzufügen.
3. Dashboard bearbeiten → Karte hinzufügen → Manuell. Die YAML aus dem Abschnitt Kartenkonfiguration verwenden.
4. Browser neu laden. Die Suche testen. Die Bridge selbst und Music Assistant bleiben bei dieser Variante unverändert.

## Variante B — vollständiges Update der Bridge auf v0.3.2

1. Home-Assistant-Backup sowie eine Kopie des bestehenden Verzeichnisses `/config/custom_components/sonos_web_bridge` anlegen. Die vorhandene Integration nicht entfernen. `.storage` niemals manuell bearbeiten.
2. Das neue Verzeichnis `custom_components/sonos_web_bridge` aus der ZIP nach `/config/custom_components/sonos_web_bridge` kopieren. Die vorhandenen Integrationsdateien mit den neuen Dateien ersetzen.
3. Home Assistant neu starten. In der Integration prüfen, ob die Verbindung weiterhin besteht. Der alte Media Browser muss weiterhin funktionieren.
4. Unter **Einstellungen → Dashboards → Ressourcen** eine Ressource vom Typ JavaScript-Modul hinzufügen:

   `/api/sonos_web_bridge/search-card.js?v=0.3.2`

   Bei YAML-Ressourcenverwaltung siehe unten. Nur eine der beiden Ressourcenvarianten registrieren, um doppelte Module zu vermeiden.
5. Dashboard bearbeiten, manuelle Karte hinzufügen und konfigurieren. Browser neu laden.

Der persönliche Fork für HACS ist https://github.com/sunglasses1989/sonos-web-bridge. Den Release v0.3.2 über diesen Fork als benutzerdefiniertes HACS-Repository (Integration) eintragen. Die ursprüngliche Installation nicht als Config Entry löschen. Die vorhandenen Config Entries, Sessions und Services werden nicht migriert oder gelöscht. Die Variante A benötigt den Neustart grundsätzlich nur beim erstmaligen Anlegen des www-Verzeichnisses.

### YAML-Ressource (nur falls Ressourcen per YAML verwaltet werden)

```yaml
lovelace:
  resources:
    - url: /api/sonos_web_bridge/search-card.js?v=0.3.2
      type: module
```

Alternativ bei Variante A die `/local/sonos-search-card.js?v=0.3.0`-URL verwenden. Bestehende Ressourcen beibehalten, nicht den ganzen `lovelace:`-Abschnitt ersetzen.

## Kartenkonfiguration

Die Beispiel-IDs durch die tatsächlichen nativen Sonos-Entitäten in Home Assistant ersetzen. Keine Music-Assistant-, Browser- oder Cast-Entitäten verwenden.

```yaml
type: custom:sonos-web-bridge-search-card
title: Sonos Suche
entities:
  - media_player.wohnzimmer
  - media_player.buero
```

Oder nur ein Speaker:

```yaml
type: custom:sonos-web-bridge-search-card
entity: media_player.wohnzimmer
```

Optional innerhalb eines vorhandenen Vertical-Stacks mit einer bereits vorhandenen Player-Karte:

```yaml
type: vertical-stack
cards:
  - type: media-control
    entity: media_player.wohnzimmer
  - type: custom:sonos-web-bridge-search-card
    entity: media_player.wohnzimmer
```

Die bestehende Karte muss nicht ersetzt werden. Die Suchkarte kann neben oder unter ihr angeordnet werden. Die Karte nutzt die Home-Assistant-Theme-Variablen, hat keine externe Bibliotheksabhängigkeit und verwendet eine scrollbare Resultatliste.

## Technische Architektur

- Browser: `static/sonos-search-card.js`, Web Component `sonos-web-bridge-search-card`; kein Build-Schritt erforderlich.
- Suche: authentifiziertes REST `GET /api/sonos_web_bridge/card/search?q=<Suchbegriff>&personal=0`. Damit entfällt der nicht überall verfügbare WebSocket-Suchbefehl.
- Nachgelagerte persönliche Treffer: bei Apple Music einmaliger zweiter REST-Suchaufruf mit `personal=1`; Dubletten werden über Media-IDs entfernt. Bei neuer Suche werden überholte Antworten verworfen.
- Navigation: authentifiziertes `GET /api/sonos_web_bridge/card/browse?media_id=<kodierte ID>`; Ordner und Seiten werden innerhalb der Karte dargestellt. Zurück-Funktion erhält die zuvor gefundenen Treffer.
- Wiedergabe: native HA-Aktion `media_player.play_media` mit Original-Media-Source-ID und Audio-Typ. Die Bridge löst die Media-ID wie beim vorhandenen Media Browser auf. Der Kartenstatus bedeutet nur, dass die Aktion übergeben wurde, nicht dass der Lautsprecher die Wiedergabe hörbar bestätigt hat.
- Anmeldung: authentifiziertes `GET /api/sonos_web_bridge/status`. Bei fehlender gültiger Session erscheint ein Button für `POST /api/sonos_web_bridge/login` mit leerem Objekt; die Integration verwendet ihre hinterlegten Zugangsdaten. Die Karte speichert keine Zugangsdaten oder Cookies. Für Login-Fehler bitte Integrationseinstellungen prüfen.
- Der einzige neue öffentliche HTTP-Pfad der Bridge liefert ausschliesslich ein festes statisches JavaScript-Modul; sämtliche Daten- und Login-Endpunkte einschliesslich der neuen Karten-REST-Endpunkte sind authentifiziert. Kein neuer Play-Endpunkt.
- Die bestehende Medienquelle, Psono-Anbindung, Sessionerneuerung, Apple-Music-Suche und Music Assistant wurden nicht verändert. Die Karte speichert keine Suchbegriffe, Titel, IDs, URLs oder Cookies in Browser-Storage oder eigenen Logfiles.

## Teststand und Live-Abnahme

Automatisiert lokal erfolgreich:

- Python-Kompilierung und 51 Python-Unit-Tests, einschliesslich REST-Suche und Album-Navigation.
- JavaScript-Syntaxprüfung.
- 10 Node.js-Unit-Tests (Konfiguration, Resultatfilter, inkrementelle Suche, Deduplizierung, veraltete Antworten, Navigation, Fehlerzustände, leere Suche).

Ein Chromium-Browsertest mit synthetischen Daten liegt unter `tests/test_search_card_browser.cjs`. Die Ausführung war auf der Entwicklungsumgebung blockiert, weil kein lauffähiger Chromium-Binary vorhanden war. Live bestätigt in v0.3.1: Anmeldung und direkter Such-REST-Endpunkt erfolgreich; Dashboard-Suche scheiterte mit unknown_command. Live-Abnahme von v0.3.2 steht aus. Keine echte Musik, Benutzer-Mediathek oder Zugangsdaten wurden für die Tests verwendet.

Testbefehle (Python 3.12+, Node.js 22+):

```bash
python -m compileall custom_components/sonos_web_bridge
python -m unittest discover -s tests
node --check custom_components/sonos_web_bridge/static/sonos-search-card.js
npm test
```

Optionaler Browsertest: `npm install`, `npx playwright install chromium`, `npm run test:browser`. Für bereits installiertes Chromium kann `CHROMIUM_PATH` angegeben werden. Optional `CARD_SCREENSHOT` und `CARD_MOBILE_SCREENSHOT` setzen, um Screenshots mit ausschliesslich fiktiven Testdaten zu speichern.

Live-Abnahme in Home Assistant:

- [ ] Karte direkt im bisherigen Dashboard sichtbar; kein anderes Fenster beim Suchen.
- [ ] Sonos-Verbindungsstatus korrekt; Login-Button nur bei fehlender Session.
- [ ] Bekannte Titel, Künstler, Alben und Playlists suchen.
- [ ] Treffer aus der persönlichen Mediathek ergänzen sich nach dem Katalog.
- [ ] Filter, Album öffnen und zurück navigieren; schnelle Folgesuche zeigt keine alten Treffer.
- [ ] Tatsächlichen Sonos-Speaker wählen, Titel antippen und die Wiedergabe am Speaker prüfen.
- [ ] Bestehender Media Browser und Music Assistant funktionieren weiterhin.
- [ ] Handy-/Tablet-Ansicht prüfen.

Wenn die Suche leer bleibt, zuerst den bestehenden Media Browser testen. Falls nur die Karte nicht funktioniert, bitte die Home-Assistant-Version und die sichtbare Fehlermeldung mitteilen. Keine HAR-Dateien, unbereinigten Browser-Logs, Sessiondaten, Hostnamen, internen Adressen oder Zugangsdaten übermitteln.

## Rollback

Variante A: Suchkarte aus dem Dashboard entfernen, die zusätzliche Ressource löschen und bei Bedarf die kopierte JS-Datei entfernen. Keine Bridge-Änderung zurückzusetzen.

Variante B: Karte und neue Ressource entfernen; das vorher gesicherte Integrationsverzeichnis von v0.2.22 zurückkopieren; Home Assistant neu starten. Bestehende Config Entries und gespeicherte Session unverändert belassen. Den alten Media Browser prüfen. Wenn auch zuvor ein Problem bestand, das separat behandeln.

## Quellen

- HA Custom Cards: https://developers.home-assistant.io/docs/frontend/custom-ui/custom-card/
- HA Media Sources: https://www.home-assistant.io/integrations/media_source/
- HA Media-Source-Sucharchitektur: https://github.com/home-assistant/architecture/discussions/1370
- Basis: bereitgestelltes Repository-ZIP, Commit 9acdee591ded8eab96d4b30511ef25517fe17585.
