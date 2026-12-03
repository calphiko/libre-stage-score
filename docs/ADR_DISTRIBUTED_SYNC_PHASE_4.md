# ADR: Verteilte Synchronisation – Phase 4

- **Status:** Umgesetzt
- **Datum:** 2026-10-30
- **Voraussetzung:** [ADR: Phase 3](ADR_DISTRIBUTED_SYNC_PHASE_3.md)

## Worker und Konfiguration

Der Worker läuft als asyncio-Task im FastAPI-Lifespan und wird standardmäßig nicht gestartet.
`SYNC_ENABLED=true` aktiviert ihn; beim App-Shutdown wird der Task abgebrochen. Aktive Peers werden aus
`sync_peers` geladen. `SYNC_PEERS` kann optional eine kommagetrennte Liste dieser Peer-UUIDs enthalten;
andernfalls synchronisiert der Worker alle aktiven Peers. Peer-URLs müssen HTTPS verwenden; unverschlüsseltes
HTTP ist nur für Loopback-Adressen zugelassen.

`NODE_ID` muss, falls gesetzt, mit der bei der Migration persistierten Node-ID übereinstimmen.
`SYNC_INTERVAL_SECONDS` ist das Intervall erfolgreicher Läufe (Standard 60 Sekunden). Nach Fehlern wird je Peer
mit exponentiellem Backoff (5 bis 300 Sekunden) und ±50 % Jitter erneut versucht; andere Peers werden dadurch
nicht blockiert. Der Peer-Token wird über dessen `credentials_reference` aus der Umgebung gelesen.
`SYNC_MAX_BATCH` begrenzt Änderungsseiten. `SYNC_BANDWIDTH_LIMIT` begrenzt die Blob-Übertragungsrate; die bisherige
Variable `SYNC_BANDWIDTH_LIMIT_BYTES_PER_SECOND` bleibt als kompatibler Alias mit Vorrang erhalten.

Jeder Lauf prüft zunächst Node-ID sowie Protokoll- und Schema-Version. Danach werden Outbox-Änderungen in
begrenzten Seiten übertragen und erst nach vollständiger Peer-Bestätigung lokal als gesendet markiert.
Eingehende Seiten und ihr Empfangs-Cursor werden gemeinsam committed. Abgebrochene Läufe setzen daher an den
zuletzt bestätigten lokalen Cursorn fort. Score-Dateien werden anhand ihrer SHA-256-Hashes abgeglichen; Uploads
verwenden vorab eine Range-Abfrage, um bereits vorhandene Dateien nicht erneut zu übertragen, und nutzen die
fortsetzbaren Blob-Endpunkte. Downloads werden vor Veröffentlichung auf Hash und Größenlimit geprüft.

SQLite läuft mit WAL-Modus und einem Busy-Timeout von fünf Sekunden, damit Worker und API parallel auf die
Datenbank zugreifen können. Für größere Installationen bleibt PostgreSQL eine mögliche Betriebsoption.

## Verifikation

`backend/tests/test_sync_worker.py` prüft den bidirektionalen Metadatenaustausch, Cursorbestätigungen,
Blob-Übertragung und Konfigurationsvalidierung. Der Worker selbst benötigt keine zusätzliche Prozess- oder
Taskfile-Konfiguration.
