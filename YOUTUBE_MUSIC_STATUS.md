# YouTube Music — v0.3.2

Stand 24.12.2026. Basis v0.3.0, Fork sunglasses1989/sonos-web-bridge. Upstream unverändert.

## Verifizierte Sonos-Web-Metadaten
- Anmeldung im normalen Sonos-Web-Browser erfolgreich; vorhandene Dienste YouTube Music und Sonos Radio. Keine Apple-Music-Registrierung.
- YouTube-Music-Registrierung enthält `service-id`, `integration-id`, `account-id`, `name`, `service-description` und weitere Felder. Keine konkreten Werte gespeichert oder übertragen.
- Der bestehende dienstbezogene Suchendpunkt liefert ALBUMS/resources; Sonos' globale Suche `/api/content/v1/households/[ID]/search` mit `query,services` antwortet HTTP 200 und enthält info, services.
- Sonos öffnet Katalogcontainer über `/api/content/v1/households/[ID]/services/[ID]/accounts/[ID]/catalog/containers/[ID]/resources?count=...`. HTTP 200, zehn Ressourcen. Struktur: info, resources; Ressourcen enthalten id, name, type, images, playable, artists, explicit, summary, enumerable, defaults. ID-Felder: objectId, serviceId, accountId, serviceName, serviceNameId.
- Keine Zugangsdaten, Konto-, Haushalts- oder Track-IDs, Inhalte privater Mediatheken oder Audiodaten erhoben.

## Implementiert
Automatische Provider-Erkennung (Apple Music bei bestehender gleicher Auswahl, Fallback YouTube Music), dienstbezogene Katalogsuche, Album-Navigation und Filter im gleichen Dashboard, dynamische Dienstanzeige. Für YouTube Music deaktiviert: persönliche Bibliothek, artist-/playlist-spezifische Navigation, Wiedergabe. Apple-Music-Wiedergabemapping wird nicht auf YouTube Music angewendet. Browsing liest maximal die ersten 100 Ressourcen pro Album; Paginierung nicht verifiziert.

## Live-Status v0.3.1 / Fix v0.3.2
Die Installation v0.3.1 verbindet sich erfolgreich mit YouTube Music. HA-REST-Suche mit count 3/48 lieferte 3/10 Alben. Die Dashboard-Suche scheiterte am HA-WebSocket-Befehl `unknown_command`. v0.3.2 verwendet eigene authentifizierte REST-Routen für Suche und Navigation. Live-Abnahme steht aus.

## Nächste Schritte
HACS auf v0.3.2 aktualisieren, HA neu starten, bestehende JS-Ressource auf v=0.3.1 ändern, Browser neu laden; Sonos-Status, Suche, Öffnen eines Albums prüfen. Die Sonos-Entitäts-IDs bleiben noch zu konfigurieren. Anschliessend das tatsächliche YouTube-Music-Wiedergabeformat anhand anonymisierter Metadaten der regulären Sonos-Integration verifizieren; keine Stream-URLs oder Tokens kopieren. Keine unbestätigten Play-URIs erzeugen.
