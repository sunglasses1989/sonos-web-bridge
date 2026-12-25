# Sonos Web Bridge – manuelle Queue-Beta (v0.3.3-dev)

Stand 25.12.2026, GitHub-Entwicklungsbranch dev/v0.3.3-native-sonos.
Kein HACS-Release, keine Änderung des installierten v0.3.2. Getestet mit
synthetischen Daten; die Live-Abnahme in Home Assistant steht noch aus.
Die Versionsfelder bleiben absichtlich 0.3.2, bis ein Release freigegeben wird.

## Ziel und Abgrenzung

YouTube-Music-Metadaten über die bestehende autorisierte Sonos-Web-Anmeldung
durchsuchen und einen exakt identifizierten Titel ans Ende einer explizit
zugeordneten Warteschlange anhängen. Kein direktes Abspielen, keine automatische
Queue-Erkennung, keine neue Provider-Anmeldung, keine Media-URI oder Audioabfrage.
Apple-Music-Verhalten und Standardkarte ohne Opt-in bleiben erhalten.

Die Web-App hatte den Append-Request tatsächlich mit HTTP 200 ausgeführt.
Die Bridge-eigene Session, die Gruppen-GET-Route und das erwartete Queue-GET-
Antwortformat müssen im neuen Beta-Pfad noch live bestätigt werden.
Der lokale MusicServices-/AppLink-Pfad ist wegen HTTP 403 blockiert und wird
nicht erneut versucht. Die öffentliche Control API dokumentiert Gruppenstruktur
und deren flüchtige IDs; der hier geprüfte Web-App-Proxy ist keine zugesicherte
öffentliche API: https://docs.sonos.com/reference/groups-objects

## Bewusst begrenzte Bedienung

Nur in einer separat freigegebenen Testinstallation bzw. nach expliziter
Installationsentscheidung; vor jedem Dateiaustausch die produktive Installation
und HA-Konfiguration sichern. Keine produktive Installation durch diesen Commit.

Karten-YAML (vorhandene media_player-Entitäten unverändert lassen):
```yaml
type: custom:sonos-web-bridge-search-card
queue_beta: true
entities:
  - media_player.beispiel
```

1. Mit dem vorhandenen Home-Assistant-Administratorkonto anmelden.
2. Sonos Web regulär öffnen, in die gleichzeitig gewünschte Gruppe wechseln.
   Bei normaler eigener Bedienung einen Append beobachten: "Am Listenende
   einfügen". Aus DevTools/Network ausschliesslich den Request-Pfad
   (oder die vollständige URL auf play.sonos.com) dieser frischen erfolgreichen
   Aktion lokal kopieren. Kein Copy as cURL, keine Header, Cookies oder Tokens.
   Das erwartete Format lautet schematisch:
   /api/content/v1/groups/[GROUP]/services/[QUEUE_SERVICE]/accounts/[QUEUE_ACCOUNT]/queues/[QUEUE]/resources?position=-1
   Keine Werte raten. Nicht via Chat oder Screenshot teilen.
3. In der HA-Karte neu suchen, einen Queue-fähigen YouTube-Music-Titel auswählen.
   Die Karte zeigt nur Titel mit einer exakten serverseitig validierten Referenz
   des verknüpften Dienst-/Account-Paars und explizit playable=true. Fehlende
   oder abweichende Referenzen bleiben absichtlich nicht anhängbar.
4. Frischen Pfad in das verdeckte lokale Feld einfügen und "Queue prüfen" wählen.
   Dieser Schritt führt ausschliesslich lesende Web-Aufrufe aus. Gruppe muss
   eindeutig zur eigenen autorisierten Sonos-Haushaltsliste gehören und die
   Queue-Antwort eine plausible Ressourcenliste enthalten. Bei Ablehnung abbrechen.
5. In der Karte den serverseitig gelesenen Gruppennamen und gewünschten Titel
   kontrollieren. In Sonos Web sicherstellen, dass die frisch beobachtete Queue
   noch die aktive ist und seitdem keine Gruppierung geändert wurde. Checkbox
   bestätigen. Innerhalb 60 Sekunden einmal "Titel am Listenende hinzufügen".
6. Sonos-Warteschlange regulär prüfen. HTTP-Erfolg bedeutet nur, dass der Append
   angenommen wurde, nicht dass Musik startet oder das Ziel automatisch aktiv
   verifiziert wurde. Bei unklarem Ausgang vor Wiederholung die Queue prüfen.

Die manuelle Bindung gilt ausschliesslich für einen Append. Für einen weiteren
Titel neu suchen und den frischen Queue-Pfad erneut überprüfen. In diesem
experimentellen Modus ersetzt die explizit bestätigte Sonos-Zielgruppe die
HA-Lautsprecherauswahl; es wird keine Zuordnung anhand des Namens geraten.

## Schutzmechanismen

- Nur HA-Admin und explizites Kartenelement queue_beta: true bekommen
  Queue-Track-Token. Token 5 Minuten gültig, Bestätigung maximal 60 Sekunden.
  Track- und Bestätigungstokens sind an Nutzer, Session und Provider-Konto
  gebunden, einmalig, speicherbegrenzt, nur im RAM.
- Keine Account-IDs, Queue-Pfade, Cookies oder Rohantworten in neuen App-Logs,
  keine Speicherung in Lovelace/YAML oder HA Storage. Keine Browser-Cookies
  übernehmen. Das private Pfadfeld wird beim Absenden geleert. Bestehende
  HA-/Proxy-Debug-Logging-Konfiguration liegt ausserhalb der Kontrolle der
  Integration; Request-Body-Debug-Logging im Test vermeiden.
- Lesekontrolle vor Bestätigung und nochmals unmittelbar vor dem POST:
  Gruppenidentität, Coordinator und Mitglieder sowie SHA256 der Queue-
  Ressourcenliste müssen unverändert sein. Dies bestätigt nicht die aktive
  Queue; die Checkbox ist zwingend. Geänderte, unvollständige oder abgelaufene
  Angaben führen zum Abbruch. Keine Umgehung bei Autorisierungsablehnung.
- Exakt ein POST an play.sonos.com mit dem eng begrenzten Metadaten-Payload.
  Keine Weiterleitungen, kein Retry, kein automatisches Play. Bei
  append_unconfirmed ist unklar, ob der Server den Request bereits angewendet
  hat; vor einem neuen Versuch manuell kontrollieren.
- Keine fremden Credentials, keinerlei Medien-/Stream-Abfrage.

## Diagnose und Rollback

Nur einen anonymisierten Fehlercode oder booleschen Status teilen, niemals
private Adressen/IDs oder den Screenshot der vollständigen Queue-Adresse.
Relevante Codes: group_read_failed, group_schema_unverified, group_not_found,
queue_read_failed, queue_schema_unverified, session_changed,
group_or_queue_changed, expired_or_unknown, append_unconfirmed.
Die Beta ist nicht als unterstützte Produktionsfunktion freigegeben.

Deaktivieren: queue_beta aus Karten-YAML entfernen (oder false setzen).
Damit verschwinden die Queue-Kontrollen und Track-Tokens werden nicht mehr
angefragt. Bereits ausgestellte Tokens laufen nach kurzer Zeit aus; bei
HA-Neustart sind alle RAM-Bindungen verworfen. Vollständiger Rückbau: vorab
gesicherte v0.3.2-Dateien/HACS-Version wiederherstellen, HA neu starten und
Frontend-Ressource auf den bisherigen Stand zurücksetzen. Keine Queue-
Wiederherstellung durch die Bridge; ein tatsächlich hinzugefügter Testtitel
kann in der normalen Sonos-App entfernt werden.

## Verifikation

115 Python- und 12 JavaScript-Unit-Tests erfolgreich, auch im lokal nachgebauten
Entwicklungsbranch. Tests enthalten ausschliesslich synthetische Referenzen.
Chromium-Integrationstest konnte nicht starten: Browser-Binärdatei fehlt.
Live-Test der Beta und der angenommenen Gruppen-/Queue-GET-Schemata ausstehend.
GitHub:
- Backend 9d6f7c1fb07db6e699eecd5b4727386ca850f52c
- Frontend a4b5e9b668fac05dc494fef4931944def79e53e2
- Tests 7544571186b5c86c600c592fb48a87226bc87d6d
Alle neun geänderten Code- und Testdateien nach GitHub-ZIP-Download SHA256-verifiziert.
