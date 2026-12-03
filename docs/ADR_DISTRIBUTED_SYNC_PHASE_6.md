# ADR: Verteilte Synchronisation – Phase 6

- **Status:** Umgesetzt
- **Datum:** 2026-10-30
- **Voraussetzung:** [ADR: Phase 3](ADR_DISTRIBUTED_SYNC_PHASE_3.md)

## Peer-Authentifizierung und Schlüsselbetrieb

Sync-Aufrufe verwenden signierte HS256-JWTs statt Benutzerzugangsdaten oder statischer Bearer-Tokens. Ein Token ist
fünf Minuten gültig und bindet Aussteller/Betreff an die Node-ID des Senders sowie `aud` an die empfangende Node.
`X-Sync-Node-ID` muss mit dem Aussteller übereinstimmen und zu einem aktiven `sync_peers`-Eintrag passen.
Die Node-ID muss lokal konfiguriert sein. Peer-Geheimnisse sind paarweise, mindestens 32 Byte lang und werden
ausschließlich über Umgebungsvariablen bereitgestellt; `credentials_reference` enthält deren Variablennamen, nie
die Geheimnisse selbst.

Für eine unterbrechungsarme Rotation kann `credentials_reference` mehrere kommaseparierte Umgebungsvariablennamen
enthalten. Der erste Eintrag signiert neue Tokens, alle Einträge werden zur Verifikation akzeptiert. Für die Rotation
zuerst den neuen Schlüssel bei beiden Nodes ergänzen, dann den neuen Namen an den Anfang setzen und nach Ablauf der
maximalen Token-Laufzeit einschließlich 30 Sekunden Toleranz den alten Namen entfernen. Ein Peer wird sofort
widerrufen, indem sein `sync_peers.active`-Eintrag deaktiviert wird. Fehlende oder zu kurze Schlüssel verhindern den
Worker-Start beziehungsweise führen an der API zu HTTP 503; ungültige, abgelaufene oder falsch adressierte Tokens
werden abgewiesen.

Der Worker erlaubt HTTPS für entfernte Peers und HTTP nur zu Loopback-Adressen. Eingehende Sync-Aufrufe verlangen
ebenfalls HTTPS, außer sie kommen lokal über Loopback. Bei TLS-Terminierung am Reverse-Proxy muss Uvicorn nur diesem
Proxy in seiner Proxy-Header-Konfiguration vertrauen; der Proxy muss `X-Forwarded-Proto` selbst setzen und
eingehende Client-Werte überschreiben. `Authorization` hebt die allgemeine Cookie-CSRF-Prüfung zwar auf, gewährt aber
keinen Sync-Zugriff: jeder Sync-Endpunkt validiert zusätzlich das Peer-JWT. `/sync` ist bewusst nicht als
CSRF-Ausnahme eingetragen.

## Benutzer-Tokens und replizierte Konten

`SECRET_KEY` signiert ausschließlich lokale Benutzer- und Passwort-Reset-Tokens und wird nicht für Peer-JWTs benutzt.
Jede Instanz benötigt ihren eigenen, stabil konfigurierten Wert mit mindestens 32 Byte Länge. Ist die Variable
nicht gesetzt, wird beim Prozessstart ein zufälliger Schlüssel erzeugt und eine Warnung ausgegeben; das ist für lokale
Entwicklung gedacht, da Benutzer-Tokens nach einem Neustart ungültig werden. Refresh-Tokens, Blacklist-Einträge,
Reset-Tokens und Sessions bleiben lokal.

Die replizierten Benutzer-Payloads enthalten Passwort-Hashes, niemals Klartextpasswörter. Änderungen an Rollen,
Passwörtern und Aktivierungsstatus werden wie andere Benutzeränderungen synchronisiert; innerhalb eines Batches
werden Benutzeränderungen zuerst angewendet und restriktive Änderungen gewinnen Gleichstände. Wegen der
kontiguierlichen Outbox-Cursor werden ältere Änderungen nicht übersprungen. Eine Deaktivierung oder ein
Berechtigungsentzug auf einer getrennten Instanz wirkt dort erst nach erfolgreicher Synchronisation. Es gibt keine
garantierte maximale Widerrufsfrist während einer Netztrennung.

## Limits und Audit

`SYNC_MAX_REQUEST_BYTES` begrenzt den HTTP-Request-Body (Standard 17 MiB, unter anderem für den Multipart-Rahmen eines
Blob-Chunks); Blob-Gesamtgröße und Chunkgröße bleiben zusätzlich auf 100 MiB beziehungsweise 16 MiB begrenzt.
`SYNC_MAX_BATCH` begrenzt Änderungsbatches auf maximal 1000 Einträge. `SYNC_RATE_LIMIT_PER_MINUTE` begrenzt
authentifizierte Requests pro Peer und Prozess (Standard 120); bei mehreren API-Prozessen muss ein gemeinsames
Rate-Limit zusätzlich am vorgeschalteten Gateway gesetzt werden.

`sync_audit` protokolliert jeden gültigen, angenommenen eingehenden Änderungseintrag mit Remote-Node, Sequenz,
Tabelle, Datensatz-UUID, Operation und HLC. Audit-Einträge werden gemeinsam mit dem Import committed; abgewiesene
Batches erzeugen keine Audit-Einträge. Nutzdaten werden absichtlich nicht protokolliert, insbesondere keine
Passwort-Hashes. Wiederholte, idempotent angenommene Zustellungen erzeugen jeweils einen Audit-Eintrag.

## Verifikation

`backend/tests/test_sync_api.py` prüft JWT-Authentifizierung und Schlüsselüberlappung, TLS-Erzwingung, Rate- und
Requestgrößenlimits sowie transaktionale Audit-Einträge. `backend/tests/test_sync_worker.py` prüft, dass der Worker
kurzlebige Peer-Tokens mitsendet und die bestehenden Sync-Abläufe beibehält.
