# ADR: Verteilte Synchronisation – Phase 9

- **Status:** Automatisierte Verifikation umgesetzt; Pilotabnahme offen
- **Datum:** 2026-10-30
- **Voraussetzung:** [ADR: Phase 8](ADR_DISTRIBUTED_SYNC_PHASE_8.md)

## Automatisierte Verifikation

`task test` führt die Unit- und Integrationstests aus. `backend/tests/test_sync_integration.py` verwendet zwei
separate SQLite-Dateien und die produktiven Sync-Routen sowie den Worker. Die Integrationsfälle prüfen Offline-
Änderungen in beide Richtungen, Tombstone-vs-Update, erneute Zustellung und vertauschte Eltern-/Kind-Reihenfolge,
atomaren Rollback und Wiederholung nach einem unterbrochenen Batch, Blob-Transfer mit Offset-Wiederaufnahme,
normalisierte Namenskollisionen und Dokumentberechtigungen nach der Replikation. Die bestehenden Tests ergänzen
HLC-/UUIDv7-Generierung, UUID-Auflösung, Outbox-Verhalten sowie die Ablehnung inkompatibler Protokoll- und
Schemaversionen.

Der markierte PDF-Lasttest lässt sich separat mit `task test:load` ausführen. Standardmäßig überträgt er vier
unterschiedliche, gültige Test-PDFs mit je 2 MiB über die Zwei-Instanz-HTTP-Teststrecke und prüft, dass die
konfigurierte Drosselung die gemessene Mindestdauer einhält und die Dateien vollständig ankommen. Der Umfang und
das Limit können für lokale Messungen angepasst werden:

```sh
SYNC_LOAD_PDF_COUNT=4 \
SYNC_LOAD_PDF_SIZE_BYTES=2097152 \
SYNC_LOAD_BANDWIDTH_LIMIT_BYTES_PER_SECOND=4194304 \
task test:load
```

Diese synthetische Last ist ein Regressionstest, keine Kapazitätszusage für Produktionsvolumen. Vor dem Pilot sind
PDF-Anzahl/-Größen und das erwartete Bandbreitenbudget an den tatsächlichen Standorten festzulegen.

## Zwei-Standorte-Pilot

Ein erfolgreicher Testlauf ersetzt nicht die Abnahme mit getrennten Installationen und realer Netzverbindung. Vor
weiteren Standorten den Pilot mit genau zwei Standorten und den regulären Betriebskonfigurationen durchführen:

1. Für beide Standorte Version, eindeutige `NODE_ID`, HTTPS, Schlüsselreferenzen, `SYNC_PDF_STRATEGY` und genau
   eine Worker-Variante prüfen. Vorher Backups/Snapshots erstellen und Wiederherstellung sowie Verantwortliche für
   Abbruch und Freigabe festlegen.
2. Vereinbarte repräsentative Daten und Score-PDFs verwenden. Einen Zeitraum mit getrennter Verbindung simulieren,
   an beiden Standorten Änderungen erfassen, anschließend Verbindung wiederherstellen und den Abgleich abwarten.
3. Datensätze anhand ihrer UUIDs, sichtbare Konflikte, Cursor, `/health`, Admin-Sync-Status und PDF-SHA-256 auf
   beiden Seiten vergleichen. Ein berechtigter und ein nicht berechtigter Dokumentzugriff sind einzubeziehen.
4. Abbruch-/Wiederanlauf, Fehlerprotokolle, Rückstand, Laufzeit, übertragene Bytes und Ressourcenverbrauch
   dokumentieren. Mit dem erwarteten Betriebsvolumen vergleichen und die betrieblichen Latenz-/Kapazitätsziele
   vor dem Start des Pilots festlegen.

**Freigabekriterien:** keine bestätigte Änderung fehlt nach erfolgreichem Abgleich; nicht bestätigte Änderungen
bleiben erneut übertragbar; Löschungen und Namenskollisionen sind entsprechend den Konfliktregeln sichtbar;
Unberechtigte erhalten keinen Dokumentzugriff; übertragene PDFs bestehen die Hash-Prüfung. Bei Abweichungen
Worker pausieren, Datenstände und Cursor sichern und den Abgleich vor einer weiteren Standortaufnahme mit den
Verantwortlichen klären. Keine Node-Identität oder Cursor manuell zurücksetzen.

Der reale Pilot ist noch nicht erfolgt und muss mit den Standortverantwortlichen protokolliert und freigegeben
werden, bevor Phase 9 als vollständig abgenommen gilt.
