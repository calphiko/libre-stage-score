# Backend-API

Diese Dokumentation beschreibt den implementierten Stand des Backends (FastAPI,
`backend/main.py`, Router unter `backend/routers/` und `backend/sync/`). Sie
beschreibt das beobachtbare Verhalten der Anwendung, nicht einen Soll-Zustand.
FastAPI stellt zusätzlich ein maschinenlesbares OpenAPI-Schema unter
`/openapi.json` sowie Swagger UI unter `/docs` und ReDoc unter `/redoc` bereit.

Alle Pfade sind relativ zum Backend-Host, standardmäßig beispielsweise
`http://localhost:8000`. JSON-Endpunkte verwenden `application/json`, soweit
nicht ausdrücklich Multipart-Formdaten oder PDF-Inhalte angegeben sind. Es
gibt derzeit keine WebSocket-Endpunkte.

## Anmeldung, Rollen und Schutz

Geschützte Endpunkte akzeptieren ein Access-Token entweder als
`Authorization: Bearer <access_token>` oder im Cookie `access_token`.
`POST /login` stellt Access- und Refresh-Token sowie ein CSRF-Token aus. Die
Access-Tokens laufen nach 15 Minuten, Refresh-Tokens nach 90 Tagen ab. Pro
Benutzer sind höchstens fünf aktive Refresh-Sitzungen vorgesehen; neue
Anmeldungen widerrufen bei Bedarf die ältesten. Die Refresh-Tokens werden
serverseitig nur gehasht gespeichert und bei jedem Refresh rotiert.

Bei Cookie-Authentifizierung müssen unsichere HTTP-Methoden zusätzlich den
CSRF-Cookie `csrf_token` unverändert im Header `X-CSRF-Token` wiederholen.
Origin beziehungsweise Referer muss einer konfigurierten CORS-Origin oder
dem aktuellen Host entsprechen. Mit Authorization-Header ist diese
Cookie-CSRF-Prüfung ausgenommen. `GET`, `HEAD` und `OPTIONS` benötigen keinen
CSRF-Header. Cookies sind `HttpOnly` (außer CSRF-Cookie), `Path=/` und werden
durch `AUTH_COOKIE_SECURE`, `AUTH_COOKIE_SAMESITE` und
`AUTH_COOKIE_DOMAIN` konfiguriert. `CORS_ORIGINS` ist eine kommaseparierte
Origin-Liste.

Die Rollenprüfung entspricht dem aktuellen Code:

| Zugang | Implementiertes Verhalten |
|---|---|
| Nicht angemeldet | Nur Endpunkte ohne Auth-Abhängigkeit, insbesondere Login, Refresh, Version und Health |
| Angemeldet (`user`) | Lesezugriffe auf die allgemeinen Listen, eigene Profildaten und die zugänglichen Stücke/Stimmen; Dokumente nur bei Berechtigung |
| Editor oder Admin | Lesezugriffe im Admin-Router; Schreibzugriffe dort grundsätzlich ab Editor-Rolle; weitere Editor-Funktionen |
| Admin | Endpunkte mit zusätzlicher expliziter Admin-Abhängigkeit, vor allem Sync-Verwaltung und einige Benutzerverwaltungs-Endpunkte |

Der Router `/admin` verlangt auf schreibenden HTTP-Methoden mindestens Editor
oder Admin. Sichere Methoden werden dort auch für angemeldete Benutzer
zugelassen; die einzelnen Listen filtern deren Daten teilweise weiter. Einige
Handler prüfen zusätzlich explizit `user_is_admin`. Andere
Benutzerverwaltungs-Handler haben nur die Router-weite Editor-Prüfung. Das
entspricht der Implementierung und weicht teilweise von der noch
unvollständigen Rollenbeschreibung in `docs/ROLES.md` ab.

Ungültige beziehungsweise fehlende Authentifizierung liefert üblicherweise
`401`, fehlende Rollen- oder Dokumentberechtigung `403`; Eingabevalidierung
durch FastAPI/Pydantic liefert `422`. Weitere fachliche Fehlercodes sind je
Endpunkt genannt. Unerwartete Fehler können `500` ergeben.

## Anmeldung und allgemeine Endpunkte

| Methode und Pfad | Zugang | Request | Verhalten und Antwort |
|---|---|---|---|
| `POST /login` | Öffentlich | `{ "username": "...", "password": "..." }` | Prüft aktive Benutzerkonten. Antwort: `access_token`, `refresh_token`, `csrf_token`, `token_type` (`bearer`), `expires_in` in Sekunden und `message`; setzt zusätzlich Auth- und CSRF-Cookies. Falsche Zugangsdaten: `401`. |
| `POST /refresh` | Refresh-Token | Optionaler Body `{ "refresh_token": "..." }`; Cookie `refresh_token` hat Vorrang | Widerruft das benutzte Refresh-Token, gibt ein neues Access-/Refresh-Token-Paar sowie CSRF-Token zurück und setzt Cookies. Fehlendes, ungültiges, abgelaufenes, widerrufenes oder wegen Kontosperrung unzulässiges Token: `401`. Wiederverwendung eines widerrufenen Tokens widerruft alle Refresh-Tokens des Benutzers. |
| `POST /logout` | Öffentlich, sofern Token optional | Optional `{ "refresh_token": "..." }`; Cookie hat Vorrang | Sperrt das Access-Token, wenn es lesbar ist, widerruft ein angegebenes Refresh-Token und löscht Auth-/CSRF-Cookies. Antwort: `{ "message": "Logged out successfully" }`. |
| `GET /csrf` | Angemeldet | – | Erstellt bei Bedarf einen CSRF-Token, setzt das Cookie und liefert `{ "csrf_token": "..." }`. |
| `GET /me` | Angemeldet | – | Liefert das eigene Benutzerobjekt (`UserOut`); nicht mehr vorhandener Benutzer: `404`. |
| `GET /groups` | Editor/Admin | – | Gruppen alphabetisch als `GroupOut[]`. |
| `PUT /update_user` | Angemeldet | Teilmenge von `{ "clear_name": string|null, "email": email|null, "mm_username": string|null }` | Aktualisiert nur übermittelte Felder des eigenen Kontos. Antwort: `UserOut`; Benutzer nicht gefunden: `404`; ungültige E-Mail: `422`. |
| `PUT /change_password` | Angemeldet | `{ "user_id": int, "old_password": string, "new_password": string }` | Ändert das eigene Kennwort nach Prüfung der ID und des alten Kennworts. Das Kennwort muss mindestens 8 Zeichen sowie Groß- und Kleinbuchstaben, eine Zahl und ein Sonderzeichen enthalten; das bisherige Kennwort darf nicht wiederverwendet werden. Antwort: `{ "message": "Password updated successfully" }`; ID-/Passwortfehler oder identisches Kennwort: `403`, Regelverletzung: `400`, Benutzer nicht gefunden: `404`. |
| `GET /user_list` | Angemeldet | – | Liste aktiver Musiker als `UserListElem[]`, alphabetisch nach Anzeigename. Felder: `id`, `user_name`, `clear_name`, `is_singer`. |
| `GET /scores/{score_id}/document` | Angemeldet und dokumentberechtigt | Pfadparameter `score_id` | Liefert das PDF inline als `application/pdf`. Admins und Editoren dürfen alle Scores abrufen; normale Benutzer benötigen eine passende Gruppen-/Instrumentzuordnung oder Dokumentfreigabe. Datei wird, soweit nach Sync-Strategie möglich, von Peers nachgeladen. Score fehlt: `404`; keine Berechtigung: `403`; fehlerhafte Dateimetadaten oder lokal nicht verfügbares PDF: `503`; ungültiger Speicherpfad: `400`. |
| `GET /version` | Öffentlich | – | `{ "release": "0.2.2", "title": "libre-stage user service" }`. |
| `GET /health` | Öffentlich | – | Prüft die Datenbank mit `SELECT 1`; Antwort enthält `status`, `database` und `sync` mit `enabled`, `active_peers`, `pending_changes`, `last_successful_sync`, `last_sync_age_seconds`, `peers_without_success`. Ein nicht erreichbarer Peer allein macht den Liveness-Endpunkt nicht fehlerhaft; ein DB-Fehler schlägt die Anfrage fehl. |

### Allgemeines Benutzerobjekt

`UserOut` enthält `id`, `user_name`, `user_group` (`admin`, `editor` oder
`user`), `email`, `clear_name`, `groups[]` und `status` (`active` oder
`deactivated`). Passwort-Hashes werden nicht über dieses Schema ausgegeben.
`GroupOut` enthält `id`, `name` und nullable `notes`.

## Admin-Router

Alle folgenden Routen haben das Präfix `/admin`. Die allgemeine Zugangsregel
steht unter [Anmeldung, Rollen und Schutz](#anmeldung-rollen-und-schutz).
„Explizit Admin“ markiert Handler mit zusätzlicher Admin-Prüfung.

### Gruppen und Gruppenbesetzungen

| Methode und Pfad | Zugang | Request / Antwort / Verhalten |
|---|---|---|
| `GET /admin/groups` | Angemeldet | `GroupOut[]`, alphabetisch sortiert. |
| `POST /admin/groups` | Editor/Admin | `{ "name": string, "notes"?: string|null }` → `GroupOut`. Namen werden getrimmt; leerer oder bereits vorhandener Name: `400`; Feldlängenfehler: `422`. |
| `PUT /admin/groups/{group_id}` | Editor/Admin | Wie Gruppenanlage; ersetzt Name und Notizen → `GroupOut`. Gruppe fehlt: `404`; leerer oder doppelter Name: `400`. |
| `DELETE /admin/groups/{group_id}` | Editor/Admin | Setzt einen replizierten Lösch-Tombstone. Antwort `{ "message": "Group deleted" }`; nicht vorhanden: `404`. |
| `GET /admin/users/{user_id}/groups` | Angemeldet | Gruppenmitgliedschaften als `GroupOut[]`; Benutzer fehlt: `404`. |
| `PUT /admin/users/{user_id}/groups` | Editor/Admin | `{ "group_ids": int[] }`; ersetzt die Gruppenmitgliedschaften. Leere Liste entfernt alle. Antwort `{ "message": "User groups updated" }`; Benutzer oder eine referenzierte Gruppe fehlt: `404`. |
| `GET /admin/groups/{group_id}/instruments` | Angemeldet | Gruppenbesetzungen als `GroupInstrumentOut[]`, alphabetisch nach Instrument. Enthält Assignment- und Instrumentfelder. Gruppe fehlt: `404`. |
| `PUT /admin/groups/{group_id}/instruments` | Editor/Admin | `{ "instrument_ids": int[], "notes"?: string|null }`; ersetzt die Instrumentzuordnung und setzt die Notiz für neue/wiederhergestellte Zuordnungen. Antwort `GroupInstrumentOut[]`; Gruppe/Instrument fehlt: `404`. |

### Benutzer und Instrumente

| Methode und Pfad | Zugang | Request / Antwort / Verhalten |
|---|---|---|
| `GET /admin/users` | **Explizit Admin** | Alle Benutzer als `UserOut[]`, sortiert nach ID. |
| `GET /admin/users/assignable` | Angemeldet | Aktive Benutzer als `UserListElem[]`, alphabetisch nach Anzeigename. |
| `POST /admin/users` | **Explizit Admin** | Schema `UserCreate`: `user_name`, `clear_name`, `email`, `user_group`, optional `user_pw`, `status`, `musician`, `is_singer` und `mm_username`. Ohne Passwort wird ein zufälliges Passwort gesetzt; der Benutzer erhält einen 15 Minuten gültigen Link zum Festlegen des Passworts. Antwort `UserOut`; doppelter Name: `400`. |
| `PUT /admin/users/{user_id}` | Editor/Admin | Aktualisiert Benutzername, Anzeigename, E-Mail und Rolle; `musician` und `is_singer` sind optional und bleiben unverändert, wenn sie fehlen oder `null` sind. Wenn `mm_username` oder `status` fehlen, gelten weiterhin die Schema-Defaults `null` beziehungsweise `active`. Antwort `UserOut`; Benutzer fehlt: `404`; Benutzername belegt: `400`; Selbst-Deaktivierung: `403`. Beim Deaktivieren werden aktive Refresh-Tokens widerrufen. |
| `DELETE /admin/users/{user_id}` | Editor/Admin | Deaktiviert den Benutzer (kein physisches Löschen) und widerruft aktive Refresh-Tokens. Antwort `{ "message": "User <id> deactivated" }`; Benutzer fehlt: `404`; Selbst-Deaktivierung: `403`; bereits deaktiviert: `400`. |
| `PUT /admin/users/{user_id}/activate` | Editor/Admin | Reaktiviert ein Konto. Antwort `{ "message": "User <id> activated" }`; Benutzer fehlt: `404`; bereits aktiv: `400`. |
| `GET /admin/instruments` | Angemeldet | Optional `?view=editor`. Admins und Editoren mit `view=editor` erhalten alle Instrumente; sonst nur Instrumente aus den eigenen Gruppen. Antwort `InstrumentOut[]`, sortiert nach ID. |
| `POST /admin/instruments` | Editor/Admin | `{ "instrument_name": string, "instrument_tuning": string, "notes"?: string|null }` → `InstrumentOut`. Name/Tuning werden getrimmt; leerer oder doppelter Name: `400`. |
| `PUT /admin/instruments/{instrument_id}` | Editor/Admin | Ersetzt Instrumentname, Stimmung und Notiz → `InstrumentOut`. Instrument fehlt: `404`; leerer oder doppelter Name: `400`. |
| `DELETE /admin/instruments/{instrument_id}` | Editor/Admin | Löscht per Tombstone. Verwendete Instrumente (Scores, Benutzer- oder Gruppenzuordnungen) können nicht gelöscht werden: `400`; Instrument fehlt: `404`. |
| `GET /admin/users/{user_id}/instruments` | Angemeldet | Benutzerinstrumente als `UserInstrumentOut[]`, sortiert nach Instrumentname; Benutzer fehlt: `404`. |
| `POST /admin/users/{user_id}/instruments` | Editor/Admin | `{ "instrument_ids": int[], "notes"?: string|null }`; weist die Instrumente zu beziehungsweise aktualisiert die Notiz vorhandener Zuordnungen. Antwort `UserInstrumentOut[]`; Benutzer oder Instrument fehlt: `404`. |
| `DELETE /admin/users/{user_id}/instruments/{instrument_id}` | Editor/Admin | Entfernt die Zuordnung per Tombstone. Antwort `{ "message": "Instrument assignment removed" }`; Benutzer oder Zuordnung fehlt: `404`. |
| `PUT /admin/trigger_password_reset/{user_id}` | Editor/Admin | Sendet den 15 Minuten gültigen Reset-Link an die E-Mail-Adresse des Benutzers und liefert `{ "message": "Password reset link sent" }`. Linkbasis ist `FRONTEND_URL` (Standard `http://localhost:5173`); Versandfehler: `503`. |

Die Erstellung und Änderung von Benutzern sowie Aktivierung und Deaktivierung
melden nicht erfolgreiche Benachrichtigungen im Feld `email_warning`. Die
Änderung bleibt gespeichert. Bei eigenen Profiländerungen gilt dasselbe.

### E-Mail-Einstellungen

Admins finden die E-Mail-Einstellungen unter Systemeinstellungen im Tab
„E-Mail-Einstellungen“.

`GET` und `PUT /admin/email-settings` sowie `POST /admin/email-settings/test`
sind ausschließlich für Admins zugänglich. Die Einstellungen umfassen `host`,
`port`, `security` (`starttls` oder `tls`), `username`, `password` und
`sender`. Das Passwort wird nie zurückgegeben; `has_password` zeigt an, ob
eines gespeichert ist. Bei `PUT` lässt `null` das Passwort unverändert und
ein leerer String löscht es. Der Test sendet mit den gespeicherten
Einstellungen an `{ "recipient": "..." }`. SMTP-Einstellungen sind lokal pro
Instanz und werden nicht synchronisiert. Das SMTP-Passwort liegt unverschlüsselt
in der Datenbank und in deren Backups; Dateizugriff entsprechend einschränken.
`FRONTEND_URL` muss für Empfänger erreichbar und produktiv per HTTPS sein.

`InstrumentOut` enthält `id`, `instrument_name`, `instrument_tuning`,
`notes`; die Zuordnungsobjekte enthalten zusätzlich `user_id` oder `group_id`
und `instrument_id`.

### Stück-Metadaten und Sammlungen

| Methode und Pfad | Zugang | Request / Antwort / Verhalten |
|---|---|---|
| `GET /admin/song-metadata` | Angemeldet | Liefert Optionen in `ensembles[]`, `physical_storages[]`, `kinds[]`, `difficulty_levels[]`, `rhythms[]`; Einträge enthalten `id`, Name beziehungsweise Speicherpfad und `notes`. |
| `POST /admin/song-metadata/{category}` | Editor/Admin | Kategorien: `ensembles`, `physical_storages`, `kinds`, `difficulty_levels`, `rhythms`. Body akzeptiert `name`, `storage_path`, `notes`; pro Kategorie ist nur `name` beziehungsweise nur `storage_path` erlaubt. Leerer Name, unzulässige Kombination oder fehlender physischer Speicherpfad und fehlende Notiz: `422`; doppelter Wert: `400`; unbekannte Kategorie: `404`. |
| `PUT /admin/song-metadata/{category}/{item_id}` | Editor/Admin | Ersetzt Metadatenwert und Notiz. Unbekannte Kategorie oder Eintrag: `404`; doppelter Wert: `400`; ungültige Kategorienfelder: `422`. |
| `DELETE /admin/song-metadata/{category}/{item_id}` | Editor/Admin | Löscht per Tombstone. Nicht vorhandene Kategorie/Metadaten: `404`; noch von einem Stück verwendet: `409`. |
| `GET /admin/collections` | Angemeldet | Sammlungen als `CollectionOut[]`, alphabetisch sortiert. |
| `POST /admin/collections` | Editor/Admin | `{ "name": string, "notes"?: string|null }` → `CollectionOut`; Name muss 1–255 Zeichen haben. Duplikat: `400`. |
| `PUT /admin/collections/{collection_id}` | Editor/Admin | Ersetzt Name und Notiz → `CollectionOut`. Sammlung fehlt: `404`; Namensduplikat: `400`. |
| `DELETE /admin/collections/{collection_id}` | Editor/Admin | Tombstone-Löschung. Antwort `{ "message": "Collection deleted" }`; fehlt: `404`. |

### Stücke

Ein `SongOut` enthält die Felder `id`, `name`, `tune`, `composer`,
`arrangement`, `publisher`, `length`, `notes`, `physical_storage_id`,
`ensemble_id`, `kind_of_song_id`, `difficulty_level_id`, `song_rythm_id`,
`score_completed`, `song_with_solo`, `collections[]` und `my_groups[]`.
`length` ist eine Uhrzeit im Format `HH:MM:SS`; nullable Text- und
Metadatenreferenzen können `null` sein. `my_groups` ist eine Liste von
`GroupOut`.

| Methode und Pfad | Zugang | Request / Antwort / Verhalten |
|---|---|---|
| `GET /admin/songs` | Angemeldet | Optional `?view=editor`. Admins und Editoren mit diesem Parameter sehen alle Stücke; normale Benutzer sehen nur Stücke mit Scores für Instrumente ihrer Gruppen. Antwort alphabetisch sortierte `SongOut[]`; `my_groups` enthält für Admins alle aktiven Gruppen mit passender Instrumentzuordnung zum Stück, für andere Benutzer nur deren eigene Gruppen. Die Zuordnung hängt nicht davon ab, ob eine PDF-Datei verfügbar ist. |
| `POST /admin/songs` | Editor/Admin | Vollständiges Song-Objekt wie `SongOut` ohne `id`, `collections` und `my_groups`; Name 1–512 Zeichen, `tune` max. 32, Komponist/Arrangement/Verlag max. 1024. Referenzen auf Metadaten werden geprüft; fehlende Referenz: `404`. Antwort `SongOut`. |
| `PUT /admin/songs/{song_id}` | Editor/Admin | Ersetzt alle Songfelder, die im Create-Schema enthalten sind; fehlende Felder verwenden ihre Schema-Defaults beziehungsweise `null`. Metadatenreferenz fehlt: `404`; Stück fehlt: `404`. Antwort `SongOut`. |
| `PATCH /admin/songs/{song_id}` | Editor/Admin | Partielle Änderung; nicht übermittelte Felder bleiben unverändert. Unbekannte Felder sind verboten. `name`, `score_completed` und `song_with_solo` dürfen nicht `null` sein; nullable Felder können mit `null` geleert werden. Metadatenreferenz oder Stück fehlt: `404`; ungültige Eingabe: `422`. Antwort `SongOut`. |
| `PUT /admin/songs/{song_id}/collections` | Editor/Admin | `{ "collection_ids": int[] }` ersetzt die Sammlungszuordnungen. Leere Liste entfernt alle. Antwort `SongOut`; Stück oder Sammlung fehlt: `404`. |
| `DELETE /admin/songs/{song_id}` | Editor/Admin | Tombstone-Löschung; zugeordnete lokale Score-Dateien werden aus `backend/storage/scores` nach `backend/storage/deleted` verschoben. Von anderen aktiven Stücken referenzierte Dateien bleiben erhalten. Antwort `{ "message": "Song deleted" }`; Stück fehlt: `404`. |

### Scores und PDF-Verarbeitung

`ScoreOut` enthält `id`, `song_id`, `instrument_id`, `storage_path`,
`file_hash`, `notes`, `song_name`, `instrument_name` und
`instrument_tuning`. Scores sind PDF-Stimmen für ein Stück und ein Instrument.

| Methode und Pfad | Zugang | Request / Antwort / Verhalten |
|---|---|---|
| `GET /admin/scores` | Angemeldet | Optional `song_id` und `view=editor`. Admins und Editoren mit `view=editor` sehen alle Scores; Benutzer sehen nur Scores für Instrumente ihrer Gruppen. Sortierung nach Stück und Instrument. Antwort `ScoreOut[]`. |
| `POST /admin/scores` | Editor/Admin | `{ "song_id": int, "instrument_id": int, "storage_path"?: string|null, "notes"?: string|null }` → `ScoreOut`. Stück oder Instrument fehlt: `404`. Existiert die referenzierte Datei, wird ihr SHA-256-Hash ermittelt. |
| `PUT /admin/scores/{score_id}` | Editor/Admin | Ersetzt Stück, Instrument, Speicherpfad und Notiz. Bei Instrumentwechsel wird eine vorhandene PDF-Datei in den neuen Ablagepfad verschoben; Blob-Hash wird aktualisiert/registriert. Score, Stück oder Instrument fehlt: `404`. Antwort `ScoreOut`. |
| `DELETE /admin/scores/{score_id}` | Editor/Admin | Tombstone-Löschung. Antwort `{ "message": "Score deleted" }`; Score fehlt: `404`. |
| `POST /admin/scores/upload/preview` | Editor/Admin | `multipart/form-data`: `song_id` (int), `file` (PDF). Liefert `upload_token`, `source_filename`, `page_count`, erkannte `chapters[]` und `pages[]` mit Bildvorschau, Abmessungen, Seitenaufteilungsvorschlag und Kapitelzuordnung. Legt eine temporäre Upload-Sitzung an; PDF muss gültig, unverschlüsselt und nicht leer sein. |
| `POST /admin/songs/upload/merge` | Editor/Admin | `multipart/form-data`: ein oder mehrere `files` (PDFs). Liefert eine zusammengeführte PDF in der übermittelten Reihenfolge mit je einem Lesezeichen pro Dateiname ohne Endung. Vorhandene Lesezeichen werden nicht übernommen. Ungültige, leere und verschlüsselte PDFs werden abgewiesen. |
| `POST /admin/songs/upload/preview` | Editor/Admin | `multipart/form-data`: `file` (PDF). Wie Score-Preview, zusätzlich Vorschläge `suggested_song_name`, `suggested_composer` und `suggested_arrangement`. Text, PDF-Metadaten und optional OCR dienen als Vorschläge, nicht als verbindliche Werte. |
| `POST /admin/songs/upload/suggestions` | Editor/Admin | JSON mit `filename`, optionalen PDF-Metadaten `title` und `author`, lokal erkannten Textzeilen `lines[]` (`text`, `height`) und `chapter_titles[]`. Liefert Metadaten- und Instrumentvorschläge; es wird keine PDF übertragen oder gespeichert. |
| `POST /admin/scores/upload/commit` | Editor/Admin | JSON: `song_id`, `upload_token`, optional `notes`, `mappings[]`, `page_regions[]`. Bestätigt die Score-Preview und liefert erstellte `ScoreOut[]`. Sitzung muss zum angemeldeten Benutzer und Stück gehören und die Quelldatei darf nicht verändert sein. |
| `POST /admin/songs/upload/commit` | Editor/Admin | JSON: `upload_token`, `name` sowie Song-Metadaten, `score_notes`, `mappings[]`, `page_regions[]` und optional `additional_chapters[]` (Namen manueller Stimmgruppen). Deren Kapitelindizes folgen in Listenreihenfolge auf die erkannten Kapitel; sie erfordern eine explizite Seitenzuordnung. Erstellt Stück und Scores; Antwort `{ "song": SongOut, "scores": ScoreOut[] }`. Name muss nach Trim nicht leer sein; Metadatenreferenzen müssen existieren. |
| `POST /admin/songs/upload/commit-file` | Editor/Admin | `multipart/form-data`: `file` (PDF), `data` (JSON mit Song-Metadaten, `chapters[]` mit `chapter_title`, `start_page`, `end_page`, `mappings[]`, `page_regions[]` und optional `additional_chapters[]`). Speichert ohne vorherige Upload-Sitzung; prüft PDF, Kapitelbereiche, Referenzen, Mappings und vollständige Seitenregionen serverseitig. Antwort wie Song-Commit. |
| `POST /admin/scores/upload` | Editor/Admin | Direktimport als `multipart/form-data`: `song_id`, `file`, optional `instrument_id` oder `instrument_name`, `instrument_tuning` (Standard `C`), `notes`. Antwort `ScoreOut[]`. Unterstützt nur eindeutig zuordenbare Hochformatseiten ohne interaktive Korrektur. Mehrdeutige Kapitel, Querformat-/große Seiten erfordern den Preview-/Commit-Flow. Sichtbare Annotationen werden beim A4-Zuschnitt fest in den Seiteninhalt übernommen; Annotationen ohne Darstellung (Appearance) werden abgelehnt. |

#### Preview-/Commit-Datentypen

- Kapitel-Mappings: `chapter_index`, `include` (Standard `true`), optional
  `instrument_id` oder `create_instrument_name` und
  `create_instrument_tuning`.
- Jedes erkannte Kapitel muss ein Mapping haben; mindestens ein Kapitel muss
  ausgewählt werden. Ausgewählte Kapitel benötigen ein Instrument und
  mindestens eine eingeschlossene Ausgabeseite.
- Seitenregionen verwenden `source_page` (nullbasierter Seitenindex),
  normierte Grenzen `left`, `right`, optional `top`, `bottom` im Bereich
  `0..1`, `chapter_index` und `include`. Regionen müssen die Quellseiten
  vollständig und ohne ungültige Überschneidungen abdecken.
- Ohne manuelle Seitenregionen funktioniert der Commit nur, wenn jede
  Quellseite genau einem Kapitel zugeordnet ist und die Geometrie keine
  manuelle Trennung verlangt. Ausgabeseiten werden proportional auf A4
  gesetzt. Das Original-PDF wird separat archiviert; PDF-Blobs werden
  zusätzlich per SHA-256 registriert.
- Preview-Sitzungen sind an den Benutzer gebunden und enthalten einen Hash der
  Quelldatei. Fehlende Sitzung/Datei: `404`; ungültige, geänderte oder nicht
  passende Sitzung, fehlerhafte Kapitelzuordnung oder Seitenregionen: `400`.
  Ungültige Modellfelder: `422`.
- PDF-Dateien müssen die Endung `.pdf` und die PDF-Signatur besitzen.
  Verschlüsselte und leere PDFs werden abgewiesen. Preview-Rendering benötigt
  `pdftoppm` im `PATH`; fehlt es, antwortet der Preview-Endpunkt mit `503`.
- Der Dialog für neue Stücke erzeugt die Vorschau und OCR im Browser-Worker;
  die PDF wird erst beim Speichern übertragen. Für die Vorschläge werden
  erkannte Textzeilen und Kapitelnamen an den Suggestions-Endpunkt gesendet.
  Der Browser benötigt `OffscreenCanvas`, WebAssembly und IndexedDB für OCR.
  Bei einem OCR-Fehler wird dies angezeigt und eingebetteter Text verwendet.
  Der bestehende Score-Upload und die bisherigen Preview-/Commit-Endpunkte
  bleiben unverändert.

### Speicherstatus

| Methode und Pfad | Zugang | Verhalten |
|---|---|---|
| `GET /admin/storage/status` | Angemeldet | Liefert derzeit fest einen leeren Status: `has_changes=false`, leere Hashes/Dateilisten und Dateizähler `0`. |
| `POST /admin/storage/rescrape` | Editor/Admin | Liefert derzeit ebenfalls einen leeren Status; `created_scores`, `updated_scores` und `removed_scores` sind jeweils `0`. |

Diese beiden Routen sind im aktuellen Code Platzhalter und führen keinen
Dateisystemabgleich aus.

### Sync-Administration

Diese Endpunkte verlangen zusätzlich zur Editor-/Admin-Routerregel explizit
die Admin-Rolle.

| Methode und Pfad | Request / Antwort / Verhalten |
|---|---|
| `GET /admin/sync/status` | Liefert `enabled`, `pending_changes`, `open_conflicts`, `latest_change` und `peers[]`. Pro Peer: `peer_id`, `url`, `credentials_reference`, `active`, `worker_configured`, `reachability` (`paused`, `not_configured`, `unknown`, `reachable`, `unreachable`), letzter erfolgreicher Sync sowie `last_sent`/`last_received`. |
| `POST /admin/sync/peers` | `201`; Body `{ "peer_id": UUID, "url": string, "credentials_reference": string }`. Legt einen aktiven Peer an und antwortet mit Peer-ID, URL, Schlüsselreferenz und `active`. Ungültige UUID/URL/Schlüsselreferenz: `422`; lokaler Peer oder ungültige lokale Node-Identität: `422`/`503`; Duplikat: `409`. |
| `PUT /admin/sync/peers/{peer_id}` | Partielle Änderung von `url`, `credentials_reference`, `active`. `null`-Werte sind unzulässig; aktive/geänderte Peers benötigen eine erlaubte URL und gültige Schlüsselreferenz. Antwort mit Peerobjekt; Peer fehlt: `404`; ungültige Konfiguration: `422`. |
| `POST /admin/sync/pairing-codes` | `201`; erzeugt einen 10 Minuten gültigen, einmaligen Kopplungscode für `POST /sync/pair`. Antwort `{ "code", "expires_at" }`. |
| `DELETE /admin/sync/peers/{peer_id}` | Entfernt den Peer samt abhängigen Cursor-Daten; Antwort `{ "peer_id": "...", "deleted": true }`; Peer fehlt: `404`. |
| `GET /admin/sync/conflicts` | Offene Konflikte, neueste zuerst, maximal 500. Felder: `conflict_id`, `table_name`, `record_uuid`, `remote_node_id`, `reason`, `detected_at`. |
| `POST /admin/sync/conflicts/{conflict_id}/resolve` | Body `{ "resolution": string }` (1–500 Zeichen). Setzt einen offenen Konflikt auf `resolved`, speichert Begründung und Zeit; Antwort `{ "conflict_id": "...", "status": "resolved" }`. Bei bereits geschlossenem Konflikt wird dessen Status zurückgegeben; unbekannt: `404`. |
| `GET /admin/sync/blobs` | Liste fehlender Score-Blobs, gruppiert nach SHA-256. Pro Blob: `sha256`, Status (`FileBlob.status` oder `missing`), `size_bytes` und referenzierende `score_ids`. |

## Passwort-Reset

Der Token wird als `Authorization: Bearer <reset_token>` übermittelt. Das
neue Kennwort muss mindestens 8 Zeichen sowie Groß- und Kleinbuchstaben, eine
Zahl und ein Sonderzeichen enthalten. Der Reset-Token ist 15 Minuten gültig,
auf den Zweck `password_reset_token` beschränkt und nach erfolgreichem Setzen
des Kennworts nicht wiederverwendbar.

| Methode und Pfad | Request / Antwort / Verhalten |
|---|---|
| `GET /password_reset/verify_reset_token` | Prüft den Bearer-Token und liefert `{ "user_name": "..." }`. Fehlender, ungültiger, abgelaufener oder schon verwendeter Token: `400`; Benutzer fehlt: `404`. |
| `POST /password_reset/new_password` | Body `{ "new_password": string }`, 8–128 Zeichen; prüft zusätzlich die zentralen Passwortregeln. Antwort `{ "message": "Password reset successful" }`; Tokenfehler: `400`; Regelverletzung: `400`; Benutzer fehlt: `404`. |

Der Admin-Reset-Versand gibt im API-Ergebnis den erzeugten Reset-Link zurück
und sendet ihn zusätzlich per E-Mail. Die konkrete Mailzustellung hängt von
der Serverkonfiguration ab.

## Peer-Synchronisations-API

Die Endpunkte unter `/sync` sind ausschließlich für konfigurierte, aktive
Peers vorgesehen. Ein Benutzer-Cookie authentifiziert keinen Peer. Anfragen
benötigen `Authorization: Bearer <kurzlebiges-peer-jwt>` und
`X-Sync-Node-ID: <UUID>`; die JWT-Claims sind an Sender und Empfänger gebunden.
Die Peer-Verbindung muss HTTPS verwenden; HTTP ist nur auf Loopback zulässig.
Peer-Schlüssel werden über Umgebungsvariablen referenziert und müssen
mindestens 32 Bytes lang sein. Rate-Limit: standardmäßig 120 Anfragen pro
Peer und Minute. Größere Sync-Requests werden standardmäßig bei
`SYNC_MAX_REQUEST_BYTES=17825792` Bytes abgewiesen.

Abgesehen von `GET /sync/hello` verlangen die Routen passende Header
`X-Sync-Protocol-Version: 1` und `X-Sync-Schema-Version: 1`; abweichende oder
fehlende Versionen ergeben `426`. Fehlende/ungültige Peer-Authentifizierung:
`401`; nicht sichere Verbindung: `400`; Rate-Limit: `429` mit
`Retry-After`; fehlende Server-Schlüsselkonfiguration: `503`.

| Methode und Pfad | Request / Antwort / Verhalten |
|---|---|
| `GET /sync/hello` | Authentifizierter Peer. Antwort `node_id`, `protocol_version`, `schema_version`, lokaler `cursor` (höchste Änderungssequenz) und `peer_id`. Fehlende lokale Node-Identität: `503`. |
| `GET /sync/changes` | Query `since` (Standard `0`, ≥0) und optional `limit` (1 bis maximal konfiguriertes Maximum). Liefert `{ "changes": [...], "next_cursor": int, "has_more": bool }`; Ereignisse sind sequenziell. Standard-Batchlimit `SYNC_MAX_BATCH=250`, absolute Obergrenze 1000. Größeres `limit` als konfigurierte Obergrenze: `400`. Bei akzeptiertem `Accept-Encoding: gzip` werden Antworten ab 500 Bytes komprimiert. |
| `POST /sync/changes` | Body `{ "changes": [Change, ...] }`; maximal konfigurierte Batchgröße. Change enthält `seq` (>0), `table_name`, `record_uuid`, `operation`, `payload`, `hlc` (>0), `node_id`. Sequenzen müssen eindeutig und aufsteigend sein. Antwort `{ "accepted_through": int, "accepted_count": int }`. Ungültige Sequenzen: `422`; Batch über Konfiguration: `413`; Importfehler können unter anderem `409` (fehlende Referenz) oder `422` liefern. |
| `GET /sync/status` | Antwort mit `node_id`, `peer_id`, `pending_changes`, `last_sent`, `last_received`, `last_successful_sync` und `open_conflicts`. |
| `POST /sync/pair` | Ohne Peer-Authentifizierung. Body `{ "code", "node_id", "schema_version" }`; löst einen einmaligen Kopplungscode ein. Antwort: Snapshot-ZIP (ohne Sitzungen, SMTP-Daten und Magic-Links) und gemeinsamer Schlüssel im Header `X-Pairing-Key`. Ungültiger/abgelaufener Code oder unpassende Version: `403`; mehr als 10 Fehlversuche je Minute: `429`. |
| `GET /sync/blobs/{sha256}` | Liefert ein verifiziertes PDF (`application/pdf`) per Stream. Unterstützt `Range: bytes=start-end`, offene Endbereiche und Suffixbereiche; Teilantwort `206`, Header `Accept-Ranges`, `Content-Range`, `Content-Length`, `ETag`. Ungültiger Range: `416`; ungültiger Hash: Importfehler; fehlender Blob: `404`; Größen-/Hashabweichung: `409`. |
| `PUT /sync/blobs/{sha256}` | Multipart-Feld `file` plus Pflichtheader `Content-Range: bytes start-end/total`. Überträgt resumable in zusammenhängenden Chunks, maximal 16 MiB je Anfrage; Gesamtgröße maximal `SYNC_MAX_BLOB_BYTES` (Standard 100 MiB). Antwort enthält `sha256`, `size_bytes`, `status` (`transferring` oder `present`) und `next_offset`. Fehlender/ungültiger Range: `400`; falscher Offset oder widersprüchliche Übertragung: `409`; Größenlimit: `413`; Hashfehler: `422`. |

`SYNC_PDF_STRATEGY` beeinflusst, ob PDF-Blobs vorab, nur als Metadaten,
beim Dokumentzugriff oder für autorisierte Gruppen-/Instrumentzugriffe
übertragen werden (`all`, `metadata`, `on_access`, `authorized`). Änderungen
an replizierten Daten werden transaktional in einer Outbox protokolliert.
Eingehende Änderungen erzeugen keine Echo-Änderungen. Lokale IDs bleiben
instanzspezifisch; die Replikation verwendet UUIDs und UUID-basierte
Fremdschlüssel. Konflikte werden mit HLC/LWW-Regeln und Tombstones behandelt.
Authentifizierungs- und Sync-Zustandstabellen sowie Benutzer-Sitzungen werden
nicht repliziert.

## Desktop-Endpunkt

Nur die Desktop-Variante registriert den zusätzlichen Endpunkt. Sie startet
den API-Dienst lokal und bedient daneben das gebündelte Frontend.

| Methode und Pfad | Zugang | Verhalten |
|---|---|---|
| `POST /desktop/scores/{score_id}/open` | Angemeldet und dokumentberechtigt | Öffnet eine lokale Kopie des PDFs im Standardprogramm des Betriebssystems; Antwort `{ "status": "opened" }`. Fehler beim Kopieren/Öffnen: `500`. Der Endpunkt ist in der normalen Server-App nicht registriert. |

Solange eine Spoke-App (`NODE_ROLE=spoke`) noch keine Datenbank hat, stellt sie nur
`GET /setup/status` und `POST /setup/pair` (`{ "hub_url", "code" }`) bereit.

## Magic-Links

Admins und Editoren können unter `/magic-links` lesende Freigabelinks erstellen.
Editoren sehen und widerrufen nur eigene Links, Admins alle. Ein Link kann
ganze Stücke, Sammlungen mit Instrument-/Gruppenfilter oder konkrete
Score-Dateien enthalten.

Für `expires_in` stehen `1_week` (7 Tage), `2_weeks` (14 Tage), `1_month`
(Kalendermonat) und `1_year` (365 Tage) zur Verfügung. Alternativ kann
`expires_at` als Datum angegeben werden; beide Angaben zusammen sind ungültig.

| Methode und Pfad | Zugang | Verhalten |
|---|---|---|
| `POST /magic-links` | Editor/Admin | Erstellt Link und Freigabenzuordnungen. Der Link wird einmalig als `link` zurückgegeben. |
| `GET /magic-links` | Editor/Admin | Listet aktive Links ohne gespeicherten vollständigen Token/URL. |
| `PUT /magic-links/{id}` | Ersteller/Admin | Aktualisiert Empfängername, E-Mail und Kommentar aktiver Links. Widerrufene oder abgelaufene Links können nicht geändert werden. |
| `POST /magic-links/{id}/copy` | Ersteller/Admin | Rekonstruiert und liefert die öffentliche URL desselben aktiven Links erneut aus. Widerrufene oder abgelaufene Links können nicht kopiert werden. |
| `DELETE /magic-links/{id}` | Editor/Admin | Widerruft den Link. |
| `GET /magic-links/{id}/access` | Ersteller/Admin | Liefert aggregierte Einlöse- und Dokumentzugriffe des Links. |
| `POST /magic-links/redeem` | Öffentlich | Prüft das Token, löst die Freigabe ein und aktualisiert das Einlöseprotokoll. |
| `GET /magic-links/session` | Magic-Link-Bearer | Prüft den tabbezogenen Share-Kontext. |
| `GET /magic-links/collections` | Magic-Link-Bearer | Explizit freigegebene Sammlungen mit erlaubten Scores. |
| `GET /magic-links/songs` | Magic-Link-Bearer | Nur freigegebene Stücke. |
| `GET /magic-links/songs/{song_id}` | Magic-Link-Bearer | Stückmetadaten und nur erlaubte Stimmen. |
| `GET /magic-links/scores` | Magic-Link-Bearer | Nur erlaubte Scores; optionaler Filter `song_id`. |
| `GET /magic-links/scores/{score_id}/document` | Magic-Link-Bearer | PDF im Share-Modus. Mit `operation_id` wird ein vollständiger Nicht-Range-Abruf dedupliziert. |
| `POST /sync/magic-links/delegate` | Peer-JWT + Delegations-JWT | Freigeschalteter Spoke delegiert Erstellen, Liste, Bearbeiten, Kopieren, Zugriffsstatistik und Widerruf an den Hub. |

Magic-Link-Tokens verwenden einen eigenen Signaturschlüssel `MAGIC_LINK_SECRET_KEY`
und den Scope `magic_link`. Ohne persistent konfigurierten Schlüssel und eine explizite
`PUBLIC_HUB_FRONTEND_URL` schlägt die Erstellung fehl. Die URL muss das öffentliche
Hub-Frontend bezeichnen; dessen Share-API muss ebenfalls zum Hub führen. Nur der
SHA-256-Hash wird gespeichert; der Copy-Endpunkt kann das Token für aktive Links
rekonstruieren. Widerruf, Ablauf und Datenbankeintrag werden bei jeder Share-Anfrage geprüft.
Bei Erstellung mit `recipient_email` wird der Link per SMTP der aufrufenden
Instanz versendet. Ein Versandfehler steht in `email_warning`; der Link bleibt
erstellt und kann kopiert werden.

Auf einem Spoke leitet die normale Verwaltungs-API Anfragen nach einem vollständigen
Sync zum Hub weiter. Der Hub authentifiziert den Peer, prüft die explizite Freischaltung
über `MAGIC_LINK_ALLOWED_SPOKES`, die gebundene einmalige Delegation und den aktiven
Benutzer samt Rolle. Ohne Hub-Verbindung, bei Konflikten oder unvollständigem Abgleich
wird die Anfrage abgewiesen; es wird kein lokaler Link erstellt. Die Abgleichsgrenze
garantiert nicht, dass andere getrennte Spokes synchronisiert sind. Die Delegation
unterstützt derzeit ausschließlich SQLite auf beiden Knoten.

## Persistenz, Replikation und Löschverhalten

Fachdatensätze wie Benutzer, Gruppen, Instrumente, Stücke, Scores,
Sammlungen, Metadaten und Zuordnungen besitzen lokale Integer-IDs sowie
replizierte UUID-/Versions-/HLC-Metadaten. Normale Löschungen replizierter
Datensätze erfolgen über Tombstones; normale ORM-Lesezugriffe blenden diese
aus. Benutzer-Deaktivierung ist dagegen eine Statusänderung und reaktivierbar.
Passwort-Hashes werden mit den Benutzerstammdaten repliziert; lokale
Refresh-Tokens, Blacklist-Einträge und Passwort-Reset-Zustände nicht.

Score-PDFs werden über SHA-256 identifiziert und können lokal unter
`backend/storage/blobs/<hash-prefix>/<hash>.pdf` liegen. Das Original eines
Uploads wird separat archiviert; die Originaldatei wird nicht durch den
Score-Blob-Sync zwischen Peers übertragen. Fehlende Score-Dateien sind vom
Metadatenzustand unterscheidbar und können je nach Sync-Strategie beim Zugriff
nachgeladen werden.

## Betriebskonfiguration

Wichtige Umgebungsvariablen (Details und Standardwerte siehe `.env.example`):

| Variable | Funktion |
|---|---|
| `SECRET_KEY` | Signaturschlüssel der Benutzer- und Reset-Tokens; mindestens 32 Bytes. Ohne gesetzten Wert wird ein ephemerer Schlüssel erzeugt, wodurch Tokens nach Neustart ungültig werden. |
| `DATABASE_URL` | SQLAlchemy-Datenbankverbindung; Standard SQLite `sqlite:///./backend/db/app.db`. |
| `LIBRE_STAGE_DATA_ROOT` | Optionales Datenwurzelverzeichnis. |
| `FRONTEND_URL` | Basis für Passwort-Reset-Links. |
| `CORS_ORIGINS` | Kommaseparierte erlaubte Frontend-Origins. |
| `AUTH_COOKIE_SECURE`, `AUTH_COOKIE_SAMESITE`, `AUTH_COOKIE_DOMAIN` | Cookie-Sicherheits- und Domain-Attribute. |
| `NODE_ID`, `NODE_NAME` | Persistierte lokale Sync-Identität. |
| `SYNC_ENABLED` | Aktiviert den Worker innerhalb der API; alternativ Worker separat mit `task sync-worker` starten, nicht beides für dieselbe Instanz. |
| `SYNC_PEERS` | Optional kommaseparierte Peer-UUID-Auswahl. Leer bedeutet alle aktiven DB-Peers. |
| `SYNC_INTERVAL_SECONDS` | Sync-Intervall, Standard 60 Sekunden. |
| `SYNC_MAX_BATCH` | Maximalgröße der Change-Batches, Standard 250, maximal 1000. |
| `SYNC_MAX_REQUEST_BYTES` | Maximale eingehende Requestgröße für `/sync/`, Standard 17 MiB. |
| `SYNC_MAX_BLOB_BYTES` | Maximalgröße eines Blobs, Standard 100 MiB. |
| `SYNC_RATE_LIMIT_PER_MINUTE` | Peer-Rate-Limit, Standard 120 Anfragen/Minute. |
| `SYNC_BANDWIDTH_LIMIT` | Optionales Bandbreitenlimit für Sync-Übertragungen; `0` bedeutet kein Limit. |
| `SYNC_PDF_STRATEGY` | PDF-Strategie: `all`, `metadata`, `on_access` oder `authorized`. |
| `SYNC_BLOB_TOMBSTONE_RETENTION_DAYS` | Aufbewahrungsfrist für Tombstones/verwaiste Blob-Daten. |

`SYNC_PEERS` legt Peer-IDs fest, nicht Schlüsselwerte. `credentials_reference`
in der Peer-Konfiguration ist eine oder mehrere komma-separierte
Umgebungsvariablen mit mindestens 32 Byte Schlüsselmaterial; die Werte selbst
werden nicht in der Peer-API zurückgegeben.

## Fehlerformat und Validierung

FastAPI-Fehler werden typischerweise als JSON `{ "detail": ... }` ausgegeben.
Pydantic-Validierungsfehler enthalten strukturierte `detail`-Einträge. Für
fachliche Endpunkte gelten die jeweils dokumentierten Codes; häufige
Statuscodes:

| HTTP | Bedeutung |
|---|---|
| `200` | Erfolgreiche Abfrage oder Änderung |
| `201` | Peer angelegt |
| `206` | Teilantwort auf Blob-Range-Anfrage |
| `400` | Ungültige fachliche Eingabe oder fehlerhafter Range |
| `401` | Anmeldung oder Peer-Authentifizierung fehlt/ungültig |
| `403` | Rolle, CSRF-Prüfung oder Ressourcenzugriff nicht ausreichend |
| `404` | Ressource nicht gefunden |
| `409` | Konflikt, Duplikat oder nicht löschbare/belegte Ressource |
| `413` | Request-, Batch-, Chunk- oder Blob-Größenlimit überschritten |
| `416` | Nicht unterstützter beziehungsweise ungültiger Byte-Range |
| `422` | Schema-/Feldvalidierung oder ungültige Sync-Nutzdaten |
| `426` | Sync-Protokoll- oder Schema-Version inkompatibel |
| `429` | Peer-Rate-Limit überschritten |
| `500` | Unerwarteter Server- oder Rendererfehler |
| `503` | Dienstabhängigkeit, PDF oder Node-Konfiguration nicht verfügbar |
