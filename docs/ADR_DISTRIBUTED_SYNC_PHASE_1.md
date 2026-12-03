# ADR: Verteilte Synchronisation – Phase 1

- **Status:** Umgesetzt
- **Datum:** 2026-10-30
- **Voraussetzung:** [ADR: Phase 0](ADR_DISTRIBUTED_SYNC_PHASE_0.md)

## Datenmodell

Alle fachlichen Replikationstabellen erhalten `uuid`, `updated_at`, `updated_by_node`,
`version` und `deleted_at`; die bisherigen lokalen Integer-IDs und Fremdschlüssel bleiben
für die API und die lokale Datenbank erhalten. Die UUIDs werden als UUIDv7 erzeugt und
eindeutig indiziert. Die Tabellen für Sessions und Passwort-Reset-Zustände bleiben lokal
und erhalten keine Replikationsmetadaten.

`updated_at` und `deleted_at` sind 64-Bit-HLC-Werte: die oberen 48 Bits enthalten die
Unix-Zeit in Millisekunden, die unteren 16 Bits den logischen Zähler. Die lokale
HLC-Erzeugung ist monoton und kann einen beobachteten Remote-HLC berücksichtigen. Die
HLC-Reihenfolge ist die fachliche Konfliktordnung; `updated_by_node` bleibt der
deterministische Tie-Breaker aus Phase 0. `version` startet bei 1. Das Fortschreiben
dieser Felder bei Änderungen und die Erzeugung von Tombstones erfolgen in Phase 2.

Die UUID ist die Identität eines Datensatzes im Sync-Payload. Fremdschlüssel werden in
Sync-Nachrichten über UUIDs übertragen und erst beim Import in lokale Integer-IDs
aufgelöst; die Datenbank-Fremdschlüssel selbst bleiben bis zur Implementierung des
Importers unverändert. Damit gibt es in Phase 1 keinen API- oder Schema-Bruch für
bestehende lokale Beziehungen.

## Lokale Synchronisations-Tabellen

- `node_identity` speichert die lokale Node-ID, den Anzeigenamen und eine optionale
  Schlüsselreferenz. Die Migration legt eine initiale Node-Identität an.
- `sync_peers` enthält Peer-ID, URL, Credential-Referenz und Aktivstatus.
- `sync_cursors` hält pro Peer die zuletzt bestätigte Sende- und Empfangsposition fest.
- `change_log` ist das sequenzierte Outbox-/Änderungsprotokoll mit Tabellenname,
  Datensatz-UUID, Operation, JSON-Payload, HLC und Node-ID.
- `sync_conflicts` speichert beide konkurrierenden Payloads, Grund und Auflösungsstatus.
- `file_blobs` indiziert SHA-256, Größe und Status (`missing`, `present`, `transferring`).

Diese Tabellen sind instanzlokal. Die Migration `20261030_0007` fügt diese Strukturen
hinzu und erzeugt UUIDs sowie Versionen für alle vorhandenen replizierten Datensätze.
Ein Teil der replizierten Fachtabellen (unter anderem Gruppen, Kataloge und
Upload-Metadaten) war in der ORM-/Startup-Schemadefinition enthalten, fehlte aber in
der bisherigen Alembic-Kette. Die Migration erstellt alle fehlenden Tabellen aus dem
ORM-Modell in ihrer vollständigen Form. Beim Downgrade bleiben solche Tabellen
erhalten, damit eine zuvor durch den Anwendungsstart angelegte Tabelle samt Daten
nicht versehentlich gelöscht wird.

## Eindeutige Namen und Konflikte

Vorhandene lokale Unique-Constraints bleiben bestehen. Gleiche normalisierte Namen
verschiedener UUIDs werden nicht automatisch vereinigt oder umbenannt; Sync-Konflikte
werden protokolliert und administrativ aufgelöst. Die Normalisierung (Trimmen,
Unicode-Normalisierung und case-insensitiver Vergleich) sowie der Konfliktdatensatz
orientieren sich an der Phase-0-Regel. Eine globale standortübergreifende Eindeutigkeit
wird nicht durch lokale Datenbank-Constraints vorgetäuscht.

## Abgrenzung

Phase 1 führt weder Änderungserfassung noch Soft-Delete-Verhalten in Routern,
Namenskonfliktauflösung oder einen Sync-Endpunkt ein. Die bestehende Ad-hoc-
Schema-Kompatibilitätslogik wurde nicht erweitert. Diese Arbeiten bleiben den
nachfolgenden Phasen zugeordnet.
