# ADR: Verteilte Synchronisation – Phase 3

- **Status:** Umgesetzt
- **Datum:** 2026-10-30
- **Voraussetzung:** [ADR: Phase 2](ADR_DISTRIBUTED_SYNC_PHASE_2.md)

## Protokoll und Endpunkte

`backend/sync/router.py` stellt unter `/sync` die Endpunkte `GET /hello`, `GET /changes`,
`POST /changes`, `GET /blobs/{sha256}`, `PUT /blobs/{sha256}` und `GET /status` bereit.
Antworten und Einträge verwenden Protokollversion 1 und Schema-Version 1. Der Änderungsabruf ist nach
Outbox-Sequenz paginiert; `next_cursor` wird erst mit dem nächsten Abruf als bestätigter Sende-Cursor
gespeichert. Empfangene Änderungen werden atomar angewendet und der Empfangs-Cursor im selben Commit
fortgeschrieben. Wiederholte Änderungen sind anhand von UUID, HLC und Node-ID idempotent.
Alle Datenendpunkte außer `hello` verlangen zusätzlich `X-Sync-Protocol-Version: 1` und
`X-Sync-Schema-Version: 1`; nicht unterstützte Versionen werden mit HTTP 426 abgewiesen.
`GET /status` liefert den letzten erfolgreichen API-Austausch aus `sync_cursors.last_success_at`;
dieser Zeitpunkt wird bei bestätigtem Abruf oder angenommenem Empfang fortgeschrieben.

Importe lösen replizierte Fremdschlüssel-UUIDs in lokale Integer-IDs auf und ordnen Datensätze
abhängigkeitsgerecht. Konflikte durch konkurrierende Änderungen, Tombstones und normalisierte eindeutige Namen
werden in `sync_conflicts` dokumentiert. Ein fehlender Eltern-Datensatz verhindert den Import des Batches mit
HTTP 409. Tombstones können durch einen Update-Payload nicht wiederbelebt werden; restriktive Benutzer-
Deaktivierungen haben Vorrang.

Änderungsantworten werden gzip-komprimiert, wenn der Client gzip akzeptiert und die Antwort mindestens 500 Bytes
groß ist; Blob-Range-Antworten bleiben unverändert. Die maximale Batchgröße konfiguriert `SYNC_MAX_BATCH` (Standard 250,
zulässiger Bereich 1–1000). `SYNC_BANDWIDTH_LIMIT_BYTES_PER_SECOND` begrenzt die Übertragungsrate je Blob-
Request; 0 (Standard) deaktiviert die Drosselung. `SYNC_MAX_BLOB_BYTES` begrenzt die Größe eines Blobs
(Standard 100 MiB). Blob-Uploads sind in fortsetzbare, geordnete Chunks mit
`Content-Range: bytes <start>-<end>/<total>` aufgeteilt; Hash und Maximalgröße werden vor der Veröffentlichung
unter `backend/storage/blobs/<sha256[:2]>/<sha256>.pdf` geprüft. Der GET-Endpunkt unterstützt einzelne
HTTP-Byte-Ranges. Vorhandene Score-PDFs werden zusätzlich über den gespeicherten SHA-256-Hash gefunden.

## Peer-Authentifizierung und Betrieb

Jeder Aufruf benötigt `Authorization: Bearer <secret>` und `X-Sync-Node-ID: <uuid>`. Die ID muss zu einem
aktiven Eintrag in `sync_peers` passen. Dessen `credentials_reference` ist der Name der Umgebungsvariable, die
das Peer-Secret enthält; das Secret wird nicht in der Datenbank abgelegt. Beispielhaft kann der Eintrag
`credentials_reference="SYNC_REMOTE_SECRET"` auf die Umgebungsvariable `SYNC_REMOTE_SECRET` verweisen.
Geheimnisse müssen pro Peer verschieden und ausreichend zufällig sein. TLS ist auf dem vorgeschalteten
Reverse-Proxy bzw. Load-Balancer zu erzwingen; die API selbst terminiert TLS nicht. Schlüsselrotation,
Peer-Verwaltung, ein ausgehender Worker und dessen Backoff bleiben spätere Phasen.

## Verifikation

`backend/tests/test_sync_api.py` prüft Peer-Authentifizierung, Hello, Outbox-Paginierung und Cursor-Acknowledgement,
idempotenten Import sowie wiederaufnehmbare Blob-Uploads mit Range-Download. Die Phase-2-Outbox- und Phase-1-
Schema-Tests laufen weiterhin.
