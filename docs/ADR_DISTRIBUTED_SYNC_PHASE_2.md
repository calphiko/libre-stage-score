# ADR: Verteilte Synchronisation – Phase 2

- **Status:** Umgesetzt
- **Datum:** 2026-10-30
- **Voraussetzung:** [ADR: Phase 1](ADR_DISTRIBUTED_SYNC_PHASE_1.md)

## Änderungserfassung

`backend/sync/outbox.py` registriert SQLAlchemy-Session-Events. Vor dem Flush erhalten neue und geänderte
replizierte Entitäten UUID, HLC, Node-ID und Version; nach dem Flush wird pro Entität ein Eintrag in
`change_log` geschrieben. Der Outbox-Eintrag verwendet dieselbe Datenbankverbindung und Transaktion wie die
Fachänderung: ein Rollback nimmt beide zurück.

Der Payload enthält die UUID statt lokaler Integer-Primärschlüssel. Replizierte Fremdschlüssel werden in UUIDs
der referenzierten Entitäten übersetzt. Datum- und Zeitwerte werden als ISO-8601-Strings serialisiert.
ORM-Löschungen werden im Änderungslog als `delete` erfasst. Direkte Bulk-DML-Statements umgehen Session-Flush-
Events; produktive Schreibpfade für replizierte Daten verwenden deshalb ORM-Entitäten.

Eingehende Änderungen werden innerhalb von `changes_from_peer(session, source_node_id)` angewendet. Solange
dieser Herkunftskontext aktiv ist, aktualisiert der Listener keine lokalen Replikationsmetadaten und erzeugt
keinen Outbox-Eintrag.

## Löschungen und Lesezugriffe

Admin-Löschrouten für Songs, Scores, Gruppen, Instrumente, Collections und Zuordnungen setzen `deleted_at`,
anstatt Datensätze physisch zu entfernen. Abhängige replizierte Zuordnungen, Scores, Upload-Metadaten und
Dokumentberechtigungen werden als eigene Tombstones erfasst. Beim lokalen Löschen eines Stücks werden dessen
Score-Dateien nach `backend/storage/deleted` verschoben, sofern sie nicht von anderen aktiven Stücken verwendet
werden. Blob-Dateien bleiben davon unberührt; ihre Bereinigung erfolgt über die Blob-Aufbewahrung.

ORM-SELECTs blenden Tombstones standardmäßig aus. Interne Wiederherstellungs- und Wartungsvorgänge können
Tombstones über `including_deleted()` gezielt einblenden. Die bestehende Benutzer-Deaktivierung bleibt eine
replizierte Statusänderung statt eines Tombstones, damit die vorhandene Aktivierungsfunktion nutzbar bleibt.

## Kompaktierung

`compact_change_log(session, older_than, limit)` entfernt höchstens `limit` Einträge, die älter als der
Stichtag sind und deren Sequenznummer von jedem aktiven Peer über `sync_cursors.last_sent` bestätigt wurde.
Peers ohne Cursor zählen als noch nicht bestätigt. Ohne aktive Peers wird nichts entfernt. Die Funktion
committet nicht selbst, damit Aufrufer die Kompaktierung transaktional steuern können.

## Verifikation

Unit-Tests prüfen Einfügen/Ändern, UUID-Fremdschlüssel, Tombstones, Echo-Schutz, Transaktions-Rollback,
Beziehungsausblendung und die Peer-gebundene Log-Kompaktierung.
