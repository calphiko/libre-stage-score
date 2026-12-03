# ADR: Verteilte Synchronisation – Phase 5

- **Status:** Umgesetzt
- **Datum:** 2026-10-30
- **Voraussetzung:** [ADR: Phase 4](ADR_DISTRIBUTED_SYNC_PHASE_4.md)

## Score-PDFs und Ablagestrategie

Score-PDFs werden neben ihrem bisherigen `Score.storage_path` unter
`backend/storage/blobs/<sha256[:2]>/<sha256>.pdf` gespeichert. Der SHA-256-Inhaltshash ist der Blob-Schlüssel,
ermöglicht Deduplizierung und wird beim lokalen Kopieren, Herunterladen und Übertragen geprüft. Die bisherigen
Score-Pfade bleiben für lokale Altbestände und bestehende Clients erhalten. Beim Import eines synchronisierten
Scores ist ein gültiger `file_hash` erforderlich; ältere lokale Datensätze bleiben lesbar.

`SYNC_PDF_STRATEGY` steuert den Inhaltssync pro Instanz:

| Wert | Verhalten |
|---|---|
| `all` (Standard) | Der Worker gleicht alle aktiven Score-PDFs vorab ab. |
| `metadata` | Der Worker überträgt keine PDFs und fehlende Dateien werden nicht beim Zugriff geladen. |
| `on_access` | Der Worker überträgt keine PDFs; ein autorisierter Dokumentzugriff lädt die konkrete Datei von Peers. |
| `authorized` | Vorab werden nur PDFs synchronisiert, die aktiven lokalen Benutzern über Gruppen-/Instrumentenzuordnungen oder Gruppen-`DocumentAccess` zugänglich sind. Ein autorisierter Zugriff kann weiterhin gezielt nachladen. |

Beim Dokumentzugriff wird zunächst die lokale Berechtigung geprüft. Peer-Downloads erfordern gültige konfigurierte
Peer-Verbindungen und kompatible Protokoll-/Schema-Versionen. Nicht verfügbare Dateien werden mit HTTP 503
gemeldet, ohne den Zugriff auf den Datensatz oder Peer-Fehlerdetails preiszugeben.

Blob-Übertragungen verwenden die bestehenden Range-Endpunkte mit fortsetzbaren Chunks, Größenlimit, Bandbreitenlimit
und SHA-256-Prüfung vor Veröffentlichung. Der Worker lädt Dateien zunächst in temporäre Dateien und veröffentlicht
sie erst nach erfolgreicher Prüfung. Identische Inhalte werden über den Hash dedupliziert.

Originaldateien aus `song_uploads` bleiben außerhalb dieses Score-PDF-Blob-Syncs. Ihre Metadaten können repliziert
werden, die Archivdatei wird jedoch nicht automatisch auf andere Instanzen übertragen; die Instanz, die das
Original archiviert hat, bleibt dafür verantwortlich.

Der Worker bereinigt einmal täglich Blob-Dateien ohne aktive Score-Referenz, wenn alle zugehörigen Score-Tombstones
älter als `SYNC_BLOB_TOMBSTONE_RETENTION_DAYS` sind (Standard: 30 Tage). Nur Dateien im content-addressed Blob-
Verzeichnis werden gelöscht; legacy `storage_path`-Dateien bleiben unberührt. Die Haltefrist muss größer als der
maximal erwartete Offlinezeitraum sein, damit entfernte Instanzen Tombstones noch erhalten können.

## Verifikation

Tests in `backend/tests/test_sync_api.py` und `backend/tests/test_sync_worker.py` prüfen autorisierten
On-Demand-Download, Content-Addressed-Ablage, Strategieauswahl, Tombstone-Haltefrist und Blob-Transfer.
