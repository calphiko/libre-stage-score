# ADR: Verteilte Synchronisation – Phase 7

- **Status:** Umgesetzt
- **Datum:** 2026-10-30
- **Voraussetzung:** [ADR: Phase 6](ADR_DISTRIBUTED_SYNC_PHASE_6.md)

## Frontend und Instanzkonfiguration

`VITE_API_URL` bestimmt die Backend-URL beim Frontend-Build. Ist die Variable leer oder nicht gesetzt, verwendet das
Frontend relative URLs und spricht damit standardmäßig die API unter demselben Ursprung an. Für getrennte Deployments
kann eine vollständige Backend-URL gesetzt werden. Der Beispielwert steht in `frontend/.env.example`.

Die Admin-Seite `/sync` zeigt Worker-Status, ausstehende Änderungen, offene Konflikte, Peer-Cursor und den Zeitpunkt
des letzten erfolgreichen Abgleichs. Ein Peer gilt als erreichbar, wenn der letzte erfolgreiche Abgleich höchstens
das Dreifache des konfigurierten Sync-Intervalls (mindestens 60 Sekunden) zurückliegt. Vor dem ersten Abgleich wird
der Status als unbekannt dargestellt.

Administratoren können Peers hinzufügen, pausieren, aktivieren und entfernen. Die Oberfläche speichert nur
`credentials_reference` (Umgebungsvariablennamen), niemals die Schlüsselwerte. Das Peer-Geheimnis muss weiterhin auf
der Instanz in der Umgebung konfiguriert sein. Remote-URLs müssen HTTPS verwenden; HTTP ist wie im Worker nur für
Loopback-Adressen zulässig. Der Worker liest Peer-Änderungen alle fünf Sekunden erneut ein. Ist `SYNC_PEERS` gesetzt,
bleibt die Variable ein zusätzlicher Filter; die Statusseite kennzeichnet aktive DB-Peers, die nicht darin enthalten
sind.

Die Konfliktliste zeigt nur IDs und Konfliktmetadaten, keine möglicherweise sensiblen Sync-Payloads. „Als geklärt
markieren“ setzt den Konfliktstatus und speichert eine Auflösungsnotiz; es ändert absichtlich keine replizierten
Datensätze. Administratoren müssen den fachlichen Konflikt zuerst manuell korrigieren.

## Zugriffsschutz und fehlende Dateien

Die Sync-Verwaltungsendpunkte sind auf Administratoren beschränkt. Der Blob-Status listet Score-PDFs, deren Hash
referenziert wird, für die auf dieser Instanz aber weder der kanonische Blob noch eine vorhandene Score-Datei
gefunden wird.

## Verbindungsfehler

Netzwerkfehler in den API-Aufrufen werden in eine lokalisierte Meldung mit der verwendeten Backend-URL überführt.
HTTP-Fehler des Backends behalten weiterhin ihre konkrete Detailmeldung.
