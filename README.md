# libre-stage-score

libre-stage-score stellt ein lokal arbeitsfähiges Backend und Frontend für die
Notenverwaltung bereit. Mehrere Standorte können Änderungen und Score-PDFs über
authentifizierte Peer-Verbindungen im Hintergrund replizieren. Architekturentscheidungen
und die Umsetzung pro Phase stehen in [`docs/`](docs/PLAN_DISTRIBUTED_SYNC.md).

## Entwicklung

1. `.env.example` nach `.env` kopieren und mindestens `SECRET_KEY` setzen.
2. `task install`
3. `task backend-dev`
4. In einem zweiten Terminal: `task frontend-dev`

Die App-Version wird in `frontend/package.json` gepflegt und in der Fußzeile angezeigt.
Dort befindet sich auch der Link auf [pakleds-patentoffice.de](https://pakleds-patentoffice.de).

Beim ersten Backend-Start wird eine fehlende SQLite-Datenbank mit dem Demo-Datenbestand
und einer Node-Identität angelegt. Eine bereits vorhandene Datenbank wird nicht mit
Demo-Daten überschrieben; auch eine leere vorhandene Datei gilt als vorhanden. Der
Demo-Admin heißt `admin` und hat das Passwort `Admin1234!`; die übrigen Demo-Benutzer
verwenden `Demo1234!`. Diese bekannten Zugangsdaten sind ausschließlich für lokale
Entwicklung geeignet und müssen vor einem erreichbaren Betrieb ersetzt werden.
In-Memory-Datenbanken, SQLite-URI-Verbindungen und andere Datenbanken werden nicht
automatisch mit Demo-Daten befüllt.
Nach einem unterbrochenen Erststart verhindert ein Verzeichnis `<Datenbank>.initializing`
einen weiteren Start. Es darf erst entfernt werden, wenn keine Initialisierung mehr läuft;
zuvor sind Datenbank und Dateiablage auf einen unvollständigen Seed zu prüfen.

`task node:init` führt die Alembic-Migrationen aus und initialisiert die persistierte
Node-Identität. `task db:seed-demo` aktualisiert ebenfalls zuerst das Schema bis zum
aktuellen Alembic-Stand und setzt anschließend den lokalen Demo-Datenbestand (Benutzer,
Gruppen, Instrumente, Stücke und Noten-PDFs) zurück. Der Seed verweigert den Lauf, wenn
Sync-Peers konfiguriert sind. Nur für Entwicklungsdatenbanken verwenden; bei vorhandenen
Nutzdaten stattdessen `task db:migrate` ausführen.

## Docker

Bei jedem Push auf `main` führt GitHub Actions zuerst die pytest-Suite aus. Nur wenn sie
erfolgreich ist, baut es ein Image mit Backend und Frontend und
veröffentlicht es als `ghcr.io/calphiko/libre-stage-score:latest` (zusätzlich `sha-…`).
Ist das Paket privat, ist vorher `docker login ghcr.io` mit einem Token mit
`read:packages` nötig.

Nach erfolgreichem Docker-Build erstellt GitHub Actions außerdem Desktop-Installationspakete
für Linux, macOS und Windows. Nach erfolgreichen Builds aller drei Plattformen werden sie
im [Desktop-Latest-Release](https://github.com/calphiko/libre-stage-score/releases/tag/desktop-latest)
aktualisiert; sie stehen
auch als Artefakte des Workflow-Laufs bereit. Der Desktop-Code stammt aus `rust-spoke`;
Backend und Frontend entsprechen genau dem `main`-Commit des Docker-Images. Die Pakete
sind nicht signiert oder notarisiert.

```sh
docker run -d --name lss --restart unless-stopped \
  -p 127.0.0.1:8080:8080 -v lss-data:/data --env-file lss.env \
  ghcr.io/calphiko/libre-stage-score:latest
```

`lss.env` (Werte ohne Anführungszeichen):

```dotenv
SECRET_KEY=<openssl rand -hex 32>
NODE_NAME=hub
ORIGIN=https://hub.example.org
FRONTEND_URL=https://hub.example.org
CORS_ORIGINS=https://hub.example.org
AUTH_COOKIE_SECURE=true
```

Ein TLS-Reverse-Proxy auf dem Host leitet die gesamte Domain an `127.0.0.1:8080`
weiter und setzt `Host`, `X-Forwarded-Proto` und `X-Forwarded-For`; die API liegt unter
`/api/`. Beim ersten Start entsteht eine leere Datenbank ohne Benutzer. Den ersten
Administrator mit `docker exec -it lss bash` und dem Python-Block aus
[Abschnitt 2 der vServer-Anleitung](docs/HUB_VSERVER.md) (`python` statt
`uv run python`) anlegen. Weitere Hub-Variablen stehen ebenfalls in der Anleitung.

Datenbank und Dateien liegen im Volume `/data`. Einrichtung auf einem vServer, Updates
(inklusive Migrationen) und Sicherung beschreibt der
[Docker-Abschnitt der vServer-Anleitung](docs/HUB_VSERVER.md#alternative-zu-den-schritten-1-bis-4-hub-mit-docker).

## Stücktabelle

Unter „Spalten auswählen“ lassen sich alle Stückfelder ein- und ausblenden. Die bisherige
Suche und die Spaltenfilter wirken gemeinsam; „Nach meinen Gruppen filtern“ zeigt Stücke
mit mindestens einer Stimme für eine der ausgewählten Gruppen. Die Schaltfläche „Stimmen
öffnen“ öffnet das Stimmenmodal.

Auf schmalen Bildschirmen lässt sich die Stücktabelle seitlich scrollen; die
Aktionsspalte ist dort nicht angeheftet und die Aktionen stehen in einem Menü je Stück.
Verwaltungslisten erscheinen als Karten.
Bei den Gruppen-Zuordnungen werden weitere Gruppen durch seitliches Scrollen erreicht.

Editoren und Admins können Zellen per Doppelklick oder Enter bearbeiten. Änderungen werden
nach Abschluss der Eingabe gespeichert; Sammlungen werden über eine Mehrfachauswahl
bearbeitet. Fehler werden angezeigt und der bisherige Wert bleibt erhalten.

## PDF-Import

Beim Anlegen eines Stücks kann statt einer einzelnen PDF ein Ordner ausgewählt werden.
Die PDFs direkt darin werden nach Dateinamen sortiert zusammengeführt; jede Datei wird
mit ihrem Namen ohne Endung ein Kapitel. Unterordner und andere Dateien bleiben unberücksichtigt.
Die zusammengeführte PDF wird anschließend wie ein einzelner Upload analysiert und archiviert.

Beim Einlesen eines PDFs zeigen beide Importdialoge die Quellseiten und die daraus
vorgeschlagenen Ausgabeseiten. Eine erkannte Doppelseite ist nur ein Vorschlag: Trennung,
Schnittposition, Reihenfolge und Kapitelzuordnung müssen geprüft und vor dem Import
bestätigt werden. Für Seiten, auf denen mehrere Kapitel beginnen, können die Ausschnitte
verschiedenen Stimmen zugeordnet werden. Ausgeschlossene Kapitel werden nicht importiert.
Die Quellseitenprüfung ist zunächst eingeklappt. In der Ausgabeseitenliste können
einzelne Seiten entfernt und bei Bedarf wiederhergestellt werden. Zusammenhängende
Seiten können nach Stimmen/Kapiteln gruppiert oder gemeinsam angezeigt werden. Die
Seiten eines angezeigten Stimmblocks lassen sich gemeinsam abwählen und wiederherstellen.
Wenn dadurch keine Seite einer Stimme mehr ausgewählt ist, wird auch die Stimme vom Import
ausgeschlossen; bei Wiederherstellung wird diese automatische Abwahl zurückgenommen.
Die Seitenreihenfolge kann per Drag and Drop oder über markierte Seiten mit den Pfeiltasten
links/rechts geändert werden. Beim
Anlegen eines Stücks lässt sich die Stimmenzuordnung im jeweiligen Abschnitt oder separat
nach Kapitel bearbeiten. Kapitel ohne zugeordnete Seiten bleiben bearbeitbar. Jedes zum
Import ausgewählte Kapitel muss mindestens eine Ausgabeseite enthalten.
Zusätzliche Stimmgruppen lassen sich beim Anlegen eines Stücks hinzufügen und Seiten über
die Kapitelauswahl zuordnen. Eine manuelle Gruppe kann entfernt werden, sobald ihr keine
Seiten mehr zugeordnet sind; entfernte Seiten müssen dafür zunächst wiederhergestellt werden.

Die gespeicherten Stimmen enthalten pro Ausschnitt eine A4-Seite, proportional skaliert
und ohne standardmäßiges Rastern. Das Original bleibt separat archiviert. Bereits
gespeicherte PDFs werden nicht automatisch geändert. Verschlüsselte PDFs und Seiten mit
PDF-Annotationen werden nicht unterstützt. Für die Analyse und Vorschau muss `pdftoppm`
installiert und im `PATH` verfügbar sein.

Beim Löschen eines Stücks werden seine zugeordneten Dateien aus `backend/storage/scores`
nach `backend/storage/deleted` verschoben. Von anderen aktiven Stücken genutzte Dateien
und symbolische Links bleiben in `scores`; Original-Uploads und synchronisierte Blobs
bleiben unverändert.

Für Titel-, Komponisten- und Arrangeurvorschläge beim Anlegen eines Stücks wird zusätzlich
`tesseract` empfohlen. Es liest die Kopfbereiche der ersten beiden Seiten; ohne Tesseract
werden eingebetteter PDF-Text und Metadaten verwendet. Die Vorschläge sollten vor dem
Import überprüft werden.

Der direkte Endpunkt `/admin/scores/upload` verarbeitet nur eindeutig zuordenbare
Hochformatseiten ohne interaktive Korrektur. Bei mehrdeutigen Kapitelgrenzen, großen
Seiten und Querformatseiten muss der Vorschau-/Commit-Flow verwendet werden. Bereits begonnene
Upload-Sitzungen aus älteren Versionen müssen nach einem Update erneut eingelesen werden.

## Song-API

`GET /admin/songs` liefert je sichtbarem Stück `my_groups` mit `{id, name, notes}`:
nur eigene Gruppen, deren Instrument mindestens einer aktiven Stimme des Stücks
entspricht, unabhängig von einer PDF-Datei. Gruppen sind nach Name und ID sortiert;
ohne zugehörige Benutzer-ID ist die Liste leer. Sichtbarkeit und `view` bleiben
unverändert. Andere Song-Antworten enthalten `my_groups` als leere Liste.

Editoren und Admins können mit `PATCH /admin/songs/{id}` einzelne Songfelder ändern;
nicht übermittelte Felder bleiben unverändert. Nullable Felder lassen sich mit `null`
leeren, Name und die beiden booleschen Felder nicht. Sammlungen werden weiterhin
separat bearbeitet. Unbekannte Felder sind unzulässig; ungültige Werte liefern 422,
fehlende oder gelöschte Stücke bzw. Metadatenreferenzen 404. Änderungen werden wie
bei PUT über die Sync-Outbox repliziert.

## Betrieb pro Standort

Eine konkrete Anleitung für einen öffentlichen Hub auf einem vServer und einen lokalen
Standort steht in [Hub auf einem vServer betreiben](docs/HUB_VSERVER.md).

Jeder Standort benötigt eine eigene Backend-Instanz, Datenbank, lokale Dateiablage und
Frontend-Konfiguration. `.env` wird beim Start geladen. Pro Instanz sind mindestens
`SECRET_KEY`, `DATABASE_URL`, `NODE_NAME`, sichere Cookie-Einstellungen und die für
Peer-Verbindungen verwendeten Schlüssel-Umgebungsvariablen zu konfigurieren. Sync-Peers
werden im Admin-Bereich verwaltet; Peer-URLs müssen HTTPS verwenden. HTTP ist nur für
Loopback zulässig.

Der Sync-Worker kann entweder als Teil der API (`SYNC_ENABLED=true`) oder separat mit
`task sync-worker` laufen, niemals beides gleichzeitig für dieselbe Instanz. Für den
separaten Prozess bleibt `SYNC_ENABLED` in der API-Konfiguration auf `false`.

### Magic-Links im Hub-/Spoke-Betrieb

Auf dem Hub `PUBLIC_HUB_FRONTEND_URL` auf die öffentliche HTTPS-Adresse des Hub-Frontends
und `MAGIC_LINK_SECRET_KEY` auf einen dauerhaft gespeicherten separaten Schlüssel mit
mindestens 32 Bytes setzen. Das Hub-Frontend muss seine Share-API ebenfalls am Hub
aufrufen. Schlüssel und URL müssen auch nach einem Hub-Ersatz erhalten bleiben.

Mit `MAGIC_LINK_ALLOWED_SPOKES` werden am Hub die UUIDs der zur Magic-Link-Verwaltung
berechtigten Spokes als kommagetrennte Liste freigeschaltet. Ein freigeschalteter Peer
ist für die behauptete Benutzeridentität vertrauenswürdig; der Hub prüft zusätzlich
Benutzerstatus und Rolle. Beim Snapshot-Restore wird der Quellknoten als Hub des neuen
Spokes gespeichert. Auf bestehenden Spokes ohne diese Zuordnung `MAGIC_LINK_HUB_NODE_ID`
auf die Hub-UUID setzen. Hat ein Hub Peers, aber keine Delegationsfreigaben, wird dieselbe
Variable auf seine eigene UUID gesetzt. `task node:init` zeigt die jeweilige Knoten-ID an.

Die Verwaltung auf dem Spoke synchronisiert vor jeder Anfrage mit dem Hub. Ist dieser
nicht erreichbar oder der Abgleich unvollständig, schlägt die Anfrage fehl. Die
Delegation unterstützt derzeit SQLite auf beiden Knoten. Ein Snapshot enthält
Magic-Link- und Zugriffsdaten und ist entsprechend zu schützen; beim Restore für einen
neuen Spoke werden diese lokalen Daten entfernt. Ein getesteter Ersatz-Hub-Restore ist
noch nicht verfügbar.

`GET /health` prüft die Datenbankverbindung und liefert zusätzlich Sync-Metriken:
`pending_changes` summiert unbestätigte Änderungen aktiver Peers,
`last_sync_age_seconds` zeigt das Alter des ältesten Peer-Erfolgs und
`peers_without_success` zählt Peers ohne erfolgreichen Erstabgleich. Ein erreichbarer
Peer ist keine Voraussetzung für den Liveness-Status.

## Standort-Onboarding und Wiederherstellung

Snapshots lassen sich mit `task snapshot:export OUTPUT=<archiv.zip>` erstellen. Das Archiv
enthält einen konsistenten SQLite-Export, den Änderungs-Cursor und einen geprüften Index
der Score-Blobs, aber keine PDF-Inhalte oder Secrets. Für ein neues Replikat zuerst eine
neue `NODE_ID` festlegen und den Peer am Hub registrieren, dann den Snapshot übertragen
und auf einer leeren Ziel-Datenbank wiederherstellen:

```sh
task node:restore-snapshot SNAPSHOT=hub-snapshot.zip \
  HUB_URL=https://hub.example \
  HUB_CREDENTIALS_REFERENCE=HUB_SYNC_TOKEN
```

`NODE_ID` und `NODE_NAME` müssen vor dem Restore in `.env` gesetzt sein. `HUB_URL` und
`HUB_CREDENTIALS_REFERENCE` sind Task-Variablen; der Referenzwert benennt eine
Umgebungsvariable, die den Schlüssel enthält. Nach erfolgreichem Restore den Cursor aus
`manifest.json` auf dem Hub bestätigen, damit der Hub ab statt vor dem Snapshot pusht:

```sh
task snapshot:ack-bootstrap PEER_ID=<neue-node-id> CURSOR=<change_cursor>
```

Eine Wiederherstellung übernimmt keine alten lokalen Tokens, Outbox-Sequenzen oder
Peer-Cursor. Der reguläre Sync setzt am Snapshot-Cursor fort, während Score-PDFs gemäß
`SYNC_PDF_STRATEGY` nachgeladen werden.

Snapshots enthalten Benutzerdaten einschließlich Passwort-Hashes und müssen geschützt
aufbewahrt und übertragen werden. Score-PDFs, die nur an einem Standort vorliegen, sowie
Original-Uploads müssen separat gesichert werden. Die Betriebsabläufe und Einschränkungen
stehen in [ADR Phase 8](docs/ADR_DISTRIBUTED_SYNC_PHASE_8.md). Test- und Pilotabnahme sind in
[ADR Phase 9](docs/ADR_DISTRIBUTED_SYNC_PHASE_9.md) beschrieben.
