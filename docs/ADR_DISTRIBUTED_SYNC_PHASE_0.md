# ADR: Verteilte Synchronisation – Phase 0

- **Status:** Angenommen; Betriebsannahmen vor dem Pilot zu validieren
- **Datum:** 2026-10-30
- **Kontext:** Mehrere vollständige Instanzen sollen lokal weiterarbeiten und Änderungen später austauschen.

## Entscheidungen

### Topologie und Schreibmodell

Wir starten mit **Hub-and-Spoke**: ein Hub und zunächst zwei bis drei Instanzen im Pilot. Alle Instanzen
bleiben offline arbeitsfähig; der Hub ist kein exklusiver Schreibknoten. Änderungen werden asynchron
repliziert. Das Protokoll soll spätere Peer-to-Peer-Verbindungen nicht ausschließen.

Spokes dürfen Benutzer, Rollen und Passwörter auch offline ändern. Konten einschließlich Passwort-Hashes
werden repliziert; Klartextpasswörter werden nie übertragen oder protokolliert. Änderungen an Konten,
Rollen, Passwörtern und Deaktivierungen erhalten beim Versand Priorität. Eine Deaktivierung greift auf
anderen Instanzen erst nach deren Synchronisation. Während einer Netztrennung kann daher keine maximale
Widerrufsfrist garantiert werden; der Pilot muss eine akzeptable Frist und eine Warnung für veraltete Peers
festlegen.

Benutzersitzungen, Refresh-Tokens, Blacklist-Einträge und Passwort-Reset-Tokens bleiben stets lokal.
Die Übertragung replizierter Kontodaten setzt authentifizierte Peer-Verbindungen über TLS voraus.

### Konflikte und Löschungen

- Änderungen an derselben replizierten Zeile werden anhand einer Hybrid Logical Clock (HLC) nach
  **Last-Writer-Wins** aufgelöst. Bei gleichem HLC entscheidet die Node-ID deterministisch. Erkannte
  konkurrierende Änderungen werden protokolliert und für Administratoren sichtbar gemacht.
- Löschungen replizierter Zeilen werden als Tombstones übertragen. Ein Tombstone gewinnt gegen eine
  gleichzeitig eingetroffene Änderung; eine Wiederherstellung erfolgt als neue Entität mit neuer UUID.
- Bei gleichzeitigen Berechtigungsänderungen gewinnt die restriktive Änderung: Deaktivierung vor
  Reaktivierung sowie Entzug vor Gewährung. Eine spätere, nach Kenntnis des Entzugs vorgenommene
  explizite Änderung kann den Zugriff wieder gewähren.
- Einzigartige Namen (Benutzername sowie Gruppen-, Instrumenten-, Sammlungs-, Ensemble- und Katalognamen) werden für
  die Konflikterkennung getrimmt, Unicode-normalisiert und ohne Beachtung der Groß-/Kleinschreibung
  verglichen. Haben verschiedene UUIDs denselben normalisierten Namen, werden sie nicht automatisch
  zusammengeführt oder umbenannt: der Konflikt wird sichtbar gemacht und muss administrativ aufgelöst
  werden.
- Fachliche Löschkaskaden werden als eigene Tombstones der betroffenen replizierten Zeilen übertragen,
  nicht als implizite Datenbank-Kaskade. Das vermeidet, dass Kaskaden lokal und zwischen Peers
  unterschiedlich behandelt werden.

### Daten und Dateien

PDF-Metadaten werden sofort repliziert; PDF-Inhalte werden per SHA-256 identifiziert und zunächst bei
Bedarf übertragen. Original-Uploads werden als Metadaten repliziert, die Originaldateien bleiben bis zu
einer späteren Entscheidung hubseitig. Lokale Authentifizierungs- und Sync-Zustände werden nicht
repliziert.

## Datenklassifikation und Regeln

| Tabelle(n) | Klassifikation | Konflikt- und Löschregel |
|---|---|---|
| `users` | Repliziert, einschließlich Passwort-Hash und Status | HLC/LWW; Deaktivierung gewinnt gegen gleichzeitige Aktivierung; Tombstone für echte Löschung |
| `groups`, `instruments`, `collections`, `songs`, `scores`, `ensembles`, `song_storage_physical`, `kind_of_song`, `difficulty_level`, `song_rythm` | Repliziert | HLC/LWW; Tombstone gewinnt bei konkurrierender Änderung |
| `user_groups`, `user_instruments`, `group_instruments`, `song_collections` | Repliziert | HLC/LWW pro Zuordnung; gleichzeitiges Entfernen gewinnt gegen Hinzufügen; Entfernung als Tombstone |
| `document_access` | Repliziert | HLC/LWW; gleichzeitiger Entzug gewinnt gegen Gewährung; Entfernung als Tombstone |
| `song_uploads` | Metadaten repliziert; Originaldatei zunächst nur am Hub | HLC/LWW für Metadaten; Tombstone für Löschung; Datei separat behandeln |
| `refresh_tokens`, `token_blacklist`, `used_password_reset_tokens` | Lokal | Nicht synchronisieren; lokale Ablauf- und Bereinigungsregeln bleiben maßgeblich |
| Künftige Node-, Peer-, Cursor-, Outbox-, Konflikt- und Blob-Transferzustandstabellen | Lokal je Instanz | Nicht synchronisieren; lokale Bereinigung gemäß jeweiliger Aufbewahrungsregel |

## Vor dem Pilot zu validieren

- Zahl der Standorte und Erreichbarkeit des Hubs im Regelbetrieb.
- Akzeptable Widerrufsfrist und Alarmierung bei länger nicht synchronisierten Peers.
- PDF-Volumen und Speicher-/Bandbreitenbedarf.
- Datenschutz- und Aufbewahrungsvorgaben für replizierte Benutzer- und Passwort-Hash-Daten.
