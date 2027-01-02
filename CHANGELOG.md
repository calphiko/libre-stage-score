# Changelog

## [0.2.3] - 2027-01-02

### Geändert
- PDF-Upload zu bestehenden Stücken verwendet dieselbe lokale Analyse und Seitenvorschau wie das Anlegen neuer Stücke
- Stimmenauswahl direkt in den Vorschaugruppen; ohne Gruppierung wird das gesamte PDF einer Stimme zugeordnet
- Kapitelzuordnung erfolgt über die Stimmen-/Kapitelgruppen statt über ein Dropdown je Einzelseite

## [0.2.2] - 2027-01-02

### Behoben
- Große PDFs (z. B. Partituren) scheitern nicht mehr mit „413 Request Entity Too Large“; Upload-Limit im Docker-Container auf 500 MB angehoben (ein vorgeschalteter Proxy muss ebenfalls angepasst werden)

## [0.2.1] - 2027-01-02

### Hinzugefügt
- Checkbox „Doppelseiten teilen“ je Stimme, um die Teilung für einen ganzen Block ab- oder wieder anzuschalten
- Checkbox „Pfade anzeigen“ in der Stimmliste eines Stücks

### Geändert
- In der Stimmliste steht die Aktionsspalte vorne; Speicherpfade sind standardmäßig ausgeblendet
- Beim Umbenennen eines Stücks wird sein Ordner im Storage mit umbenannt

### Behoben
- Doppelseiten mit dunkler Scankante am oberen oder unteren Rand werden zuverlässig zur Teilung vorgeschlagen

## [0.2.0] - 2027-01-02

### Hinzugefügt
- Lokale PDF-Analyse im Browser beim Anlegen neuer Stücke: Kapitelerkennung, Seitenvorschau, Vorschläge zur Seitenteilung und Texterkennung
- Lokales Zusammenführen eines PDF-Ordners im Browser
- Fortschrittsanzeige mit Statusmeldungen beim Analysieren und Zusammenführen
- API-Endpunkte `POST /admin/songs/upload/suggestions` und `POST /admin/songs/upload/commit-file`

### Geändert
- Die Analyse beim Anlegen eines Stücks läuft nicht mehr auf dem Server; dadurch sinken Serverlast und Timeout-Risiko bei parallelen Uploads

### Behoben
- PDFs mit sichtbaren Annotationen werden nicht mehr abgelehnt, sondern die Annotationen fest in den Seiteninhalt übernommen
- Längeres Proxy-Timeout (300 s) für API-Anfragen im Docker-Container

## [0.1.1] - 2027-01-01

### Hinzugefügt
- Benutzer-Menü mit Profil- und Abmeldefunktionen
- Desktop-Integrationsworkflows für Linux, macOS und Windows einschließlich automatisierter Desktop-Releases
- Docker-Unterstützung und Dokumentation für den Containerbetrieb
- Magic-Link-Verwaltung mit Erstellung, Widerruf und Delegation
- E-Mail-Einstellungen und Passwortanforderungen mit Sichtbarkeitssteuerung
- Synchronisations-Dashboard mit Peer-Verwaltung, Konfliktauflösung und Gesundheitsmetrik
- Rust-basiertes Desktop-Spoke sowie Kopplung mit dem Hub über einmalige Codes
- PDF-Seiteneditor mit Seitenbereichen, Gruppierung, Drag-and-Drop-Sortierung und Zoom
- Kapitelvorschau und Gruppierung für neue Notenimporte aus PDF-Dateien
- Mobile Verbesserungen für Tabellenlayouts und Aktionsmenüs

### Geändert
- Song-Verwaltung um zusätzliche Metadaten, Notenablage, Gruppenfilter und Editoransicht erweitert
- PDF-Import, OCR-Unterstützung und Metadatenextraktion verbessert
- API-Aktualisierung für Refresh-Tokens mit Promise-Caching optimiert
- Song-Ansichten um Lösch-, Archivierungs- und Wiederherstellungsfunktionen ergänzt
- Desktop-Start um Datenbankinitialisierung und Demo-Bootstrap erweitert
- Projekt-, Synchronisations- und API-Dokumentation umfassend aktualisiert
- App-Fußzeile um die aktuelle Version und einen externen Link erweitert

### Behoben
- PDF-Dateiantworten liefern Inline-Content-Disposition
- Uploads und Seitenregionen werden bei der Vorschau konsistent validiert
- Replikation wird mit Limits für Request-Größen und Timeout-/Konfliktfällen abgesichert
