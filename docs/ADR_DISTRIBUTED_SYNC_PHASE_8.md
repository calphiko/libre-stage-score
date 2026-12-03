# ADR: Verteilte Synchronisation – Phase 8

- **Status:** Umgesetzt
- **Datum:** 2026-10-30
- **Voraussetzung:** [ADR: Phase 7](ADR_DISTRIBUTED_SYNC_PHASE_7.md)

## Betriebskommandos

- `task node:init` führt Alembic bis `head` aus und zeigt die persistierte Node-ID an. `NODE_NAME` setzt den
  lesbaren Standortnamen; eine gesetzte `NODE_ID` muss zur Datenbank passen.
- `task sync-worker` startet den Worker als eigenen Prozess. Alternativ startet ihn die API im Lifespan, wenn
  `SYNC_ENABLED=true` gesetzt ist. Beide Varianten dürfen nicht gleichzeitig für dieselbe Instanz laufen.
- `task snapshot:export OUTPUT=<datei.zip>` erstellt mit SQLite Online Backup einen konsistenten Datenbankexport,
  ein Manifest mit Node-ID und Änderungs-Cursor sowie einen SHA-256-validierten Index der lokalen Score-Blobs.
  PDF-Inhalte sind nicht im Archiv; sie werden nach dem Onboarding über den regulären Blob-Sync geladen.
- `task snapshot:ack-bootstrap PEER_ID=<node-uuid> CURSOR=<snapshot-cursor>` markiert am Hub einen übertragenen
  Snapshot als bestätigt. Der Cursor darf nur nach erfolgreichem Restore am Ziel vorgerückt werden.
- `task node:restore-snapshot SNAPSHOT=<datei.zip> HUB_URL=<url> HUB_CREDENTIALS_REFERENCE=<env-name>` stellt
  ausschließlich auf einer neuen, leeren SQLite-Instanz wieder her. `NODE_ID` muss vorab in `.env` auf eine neue,
  vom Hub verschiedene UUID gesetzt sein. Lokale Login-/Reset-Tokens, Peer-Zustände, Audit-Einträge und Outbox-
  Sequenzen werden nicht übernommen. Die Snapshot-Daten bleiben erhalten; alle Blob-Metadaten werden als lokal
  fehlend markiert. Der Hub-Peer und sein Empfangs-Cursor werden aus den Snapshot-Metadaten neu angelegt.

Snapshots enthalten Benutzerdaten einschließlich Passwort-Hashes. Sie sind wie Produktionsdaten zu schützen,
verschlüsselt zu übertragen und nach der vereinbarten Aufbewahrungsfrist sicher zu löschen.

## Standort-Onboarding

1. Eine neue UUID als `NODE_ID` vergeben und diese am Hub als Peer-ID mit der endgültigen HTTPS-URL sowie dem
   Umgebungsvariablen-Namen des Standort-Schlüssels eintragen. Das hält den Outbox-Cursor des neuen Peers am Hub
   aktiv und schützt Änderungen während des Transfers vor Kompaktierung.
2. Auf dem Hub `task snapshot:export OUTPUT=hub-snapshot.zip` ausführen und das Archiv geschützt zum neuen Standort
   übertragen.
3. Am neuen Standort `NODE_ID`, `NODE_NAME`, `HUB_URL` und den Namen der Umgebungsvariablen für den Hub-Schlüssel
   in `.env` setzen. Der Schlüsselwert selbst gehört nicht in Task-Argumente oder die Snapshot-Datei.
4. `task node:restore-snapshot SNAPSHOT=hub-snapshot.zip HUB_URL="$HUB_URL" HUB_CREDENTIALS_REFERENCE="$HUB_CREDENTIALS_REFERENCE"`
   ausführen. Die Restore-Prüfung verhindert das Überschreiben einer Datenbank mit Tabellen; bei Fehlern bleibt
   die bestehende Datenbank unangetastet.
5. Den Cursor aus `manifest.json` auf dem Hub nach erfolgreichem Restore bestätigen:
   `task snapshot:ack-bootstrap PEER_ID=<neue-node-id> CURSOR=<change_cursor>`. Erst danach kann der Hub ältere
   Outbox-Einträge für diesen Peer kompaktieren; der initiale Push beginnt ab dem Snapshot statt bei null.
6. Backend starten und genau eine Worker-Variante aktivieren. Der neue Standort pullt ab dem Snapshot-Cursor und
   der Hub pusht ab dem bestätigten Cursor. Der Worker lädt Score-PDFs entsprechend `SYNC_PDF_STRATEGY` nach.
7. `/health` und die Admin-Sync-Seite prüfen. `pending_changes` ist die Summe der noch nicht bestätigten lokalen
   Änderungen über aktive Peers. `last_sync_age_seconds` basiert konservativ auf dem ältesten letzten Erfolg eines
   aktiven Peers; `peers_without_success` zählt noch nie erfolgreich synchronisierte Peers. Diese Werte ergänzen
   den Datenbank-Liveness-Status und machen aus `/health` keinen Peer-Verfügbarkeits-Readiness-Check.

## Backup und Wiederherstellung

Regelmäßige `task snapshot:export`-Archive sind Datenbank-Backups inklusive Manifest und Blob-Index, jedoch keine
PDF-Backups. Score-PDFs können nach einem Restore von erreichbaren Peers nachgeladen werden. Wenn die Instanz als
einziger Standort eine Datei besitzt, muss deren content-addressed Blob-Datei zusätzlich separat gesichert werden.
Original-Uploads (`backend/storage/upload`) sind nicht Teil des Blob-Syncs und müssen ebenfalls separat gesichert
werden, falls sie benötigt werden.

Eine Wiederherstellung erfolgt als neues Replikat von einem erreichbaren Hub: neue `NODE_ID`, neues Peer-Setup und
`task node:restore-snapshot`. Dadurch werden keine alten Cursor als bestätigt ausgegeben; die Snapshot-Cursorposition
setzt den Pull fort und lokale Outbox-Sequenzen beginnen neu. Eine reine Rücksicherung eines alten Datenbankfiles
unter derselben Node-ID ist nicht unterstützt, da sie bereits bestätigte Cursor zurücksetzen und dadurch fehlende
Änderungen nicht zuverlässig wiederherstellen könnte.

## Einschränkungen

Snapshot-Export und -Restore unterstützen dateibasierte SQLite-Datenbanken. Für PostgreSQL oder andere Datenbanken
ist ein Datenbank-spezifischer konsistenter Export/Import erforderlich; die Betriebs-Targets melden SQLite nicht
als unterstützt, wenn eine andere URL konfiguriert ist. Snapshots enthalten keine PDF-Inhalte, Upload-Archive oder
Secrets.

## Fehlersuche

- **`NODE_ID does not match the persisted node identity`:** `.env` enthält eine andere ID als die Datenbank.
  Bestehende Standorte behalten ihre persistierte ID; für ein neues Replikat den Snapshot-Restore mit einer neuen
  ID verwenden.
- **Peer bleibt ohne erfolgreichen Abgleich:** Admin-Sync-Seite und `/health` prüfen, HTTPS-Erreichbarkeit und
  Versionskompatibilität verifizieren sowie `credentials_reference` und die benannte Schlüssel-Umgebungsvariable
  auf beiden Standorten vergleichen. Ein Peer mit noch nie erfolgreichem Abgleich erscheint in
  `peers_without_success`.
- **HTTP 426:** Protokoll- oder Schema-Version stimmen nicht überein; alle Standorte auf kompatible Releases
  aktualisieren.
- **Score-PDF fehlt nach dem Restore:** `SYNC_PDF_STRATEGY` prüfen und den Peer-Abgleich abwarten. Bei
  `metadata` werden Dateien weder vorab noch beim Zugriff geladen; Original-Uploads sind nicht im Blob-Sync.

## Verifikation

`backend/tests/test_operations.py` prüft Online-Snapshot, neuen Standort, zurückgesetzte lokale Sync-Zustände,
den initialisierten Hub-Cursor und das sichere Ablehnen eines Restores über eine nicht-leere Datenbank.
`backend/tests/test_auth.py` prüft Sync-Rückstand und Alter des letzten Peer-Abgleichs in `/health`.
