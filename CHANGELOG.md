# Changelog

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
