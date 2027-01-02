# Hub auf einem vServer und lokalen Standort einrichten

Diese Anleitung richtet einen neuen Hub auf Ubuntu mit systemd, Nginx und Let's Encrypt
ein. Ein lokaler Standort synchronisiert sich mit dem Hub und funktioniert auch bei
unterbrochener Internetverbindung weiter. Statt der manuellen Installation (Schritte 1
bis 4) kann der Hub auch [mit Docker](#alternative-zu-den-schritten-1-bis-4-hub-mit-docker)
eingerichtet werden. Spokes laufen normalerweise als
[macOS-App](#spoke-als-macos-app-regelfall). Beispiele ersetzen:

- `hub.example.org`: öffentliche Domain für das Hub-Frontend und die API unter `/api/`.
- `lss`: eigener unprivilegierter Linux-Dienstbenutzer, `/opt/libre-stage-score`:
  dessen Projektverzeichnis.

Der DNS-Name muss auf den vServer zeigen; eine separate API-Subdomain ist nicht nötig.
TCP 80 und 443 müssen von außen erreichbar sein; SSH nur für Berechtigte freigeben.
Backend-Port 8000 und Frontend-Port 3000 bleiben auf Loopback und dürfen nicht öffentlich
freigegeben werden. Für Let's Encrypt muss die HTTP-Prüfung über Port 80 funktionieren.

Der Hub und der lokale Standort benötigen denselben kompatiblen Projektstand. Der
Snapshot-Weg setzt dateibasierte SQLite-Datenbanken voraus. Für die Beispiele sind Git,
Python ab 3.11, Node.js mit npm, [uv](https://docs.astral.sh/uv/getting-started/installation/)
und [Task](https://taskfile.dev/installation/) auf beiden Rechnern installiert; der
vServer benötigt zusätzlich Nginx, Certbot mit Nginx-Plugin und Poppler (`pdftoppm`).
Installation und Updates dieser Werkzeuge erfolgen über die jeweils vertrauenswürdigen
Paketquellen. Die folgenden Befehle unterscheiden zwischen **vServer**, **lokal** und
Administrationsbefehlen mit `sudo`.

Für einen zusätzlichen Spoke unter macOS einen bereits eingerichteten Hub verwenden
und die Schritte 5 bis 7 für den neuen Mac ausführen. Die Schritte 1 bis 4 müssen dafür
nicht wiederholt werden. Jeder Spoke benötigt eine eigene Node-UUID, Datenbank,
Dateiablage und einen eigenen Peer-Schlüssel.

## 1. Hub vorbereiten

Auf dem **vServer** das Projekt als Dienstbenutzer auschecken und Abhängigkeiten
installieren. Beispiel für ein neues Verzeichnis:

```sh
sudo useradd --system --user-group --create-home --shell /bin/bash lss
sudo mkdir -p /opt/libre-stage-score
sudo chown lss:lss /opt/libre-stage-score
sudo -u lss git clone https://github.com/calphiko/libre-stage-score.git /opt/libre-stage-score
sudo -iu lss
cd /opt/libre-stage-score
uv sync --frozen
cd frontend && npm ci && cd ..
cp .env.example .env
chmod 600 .env
```

Diese Shell bleibt für die folgenden vServer-Befehle die Shell des Dienstbenutzers.
In `.env` mindestens die folgenden Werte setzen; vorhandene Zeilen ändern, nicht
duplizieren. Für `SECRET_KEY` und `MAGIC_LINK_SECRET_KEY` jeweils unabhängig
`openssl rand -hex 32` ausführen und die Ausgabe geschützt eintragen:

```dotenv
SECRET_KEY=<eigener-zufaelliger-hub-schluessel>
DATABASE_URL=sqlite:///./backend/db/app.db
NODE_NAME=hub
FRONTEND_URL=https://hub.example.org
CORS_ORIGINS=https://hub.example.org
AUTH_COOKIE_SECURE=true
AUTH_COOKIE_SAMESITE=lax
AUTH_COOKIE_DOMAIN=
PUBLIC_HUB_FRONTEND_URL=https://hub.example.org
MAGIC_LINK_SECRET_KEY=<eigener-zufaelliger-magic-link-schluessel>
SYNC_ENABLED=false
SYNC_PEERS=
```

Die beiden Schlüssel dauerhaft und getrennt sichern. `SYNC_ENABLED=false` ist hier
beabsichtigt: Der lokale Standort initiiert Push **und** Pull; der Hub benötigt keinen
ausgehenden Worker und kann den Standort hinter NAT erreichen, ohne dessen API
anzusprechen. Pro Knoten darf höchstens ein Worker laufen.

## 2. Leere Hub-Datenbank und Administrator anlegen

Auf dem **vServer** vor dem ersten API-Start ausführen:

```sh
task node:init
```

Die ausgegebene Node-UUID als **Hub-UUID** notieren. Dieser Schritt legt eine leere
Datenbank an. Ohne diesen Schritt würde der erste API-Start bei fehlender SQLite-Datei
bekannte Demo-Konten und Demo-Daten anlegen.

Es gibt derzeit keinen interaktiven Erst-Admin-Befehl. Für eine **neue, leere**
Datenbank kann der erste Administrator einmalig wie folgt angelegt werden. Der Import
von `backend.main` ergänzt dabei das rückwärtskompatible Schema, startet aber keinen
Webserver. Passwort und Bestätigung werden nicht angezeigt; den Benutzernamen und die
E-Mail-Adresse im Beispiel vorher anpassen:

```sh
uv run python - <<'PY'
from getpass import getpass
from sqlalchemy import select
import backend.main
from backend import models
from backend.auth import hash_pw
from backend.database import SessionLocal
from backend.utils.password_validator import validate_password

password = getpass("Neues Admin-Passwort: ")
if password != getpass("Passwort wiederholen: "):
    raise SystemExit("Passwörter stimmen nicht überein")
valid, error = validate_password(password)
if not valid:
    raise SystemExit(error)
with SessionLocal() as db:
    if db.scalar(select(models.User.id).limit(1)) is not None:
        raise SystemExit("Datenbank enthält bereits Benutzer; kein Admin angelegt")
    db.add(models.User(
        user_name="admin",
        clear_name="Administrator",
        email="admin@example.org",
        user_pw=hash_pw(password),
        user_group="admin",
        status="active",
    ))
    db.commit()
print("Administrator angelegt")
PY
```

Ein bereits vorhandenes System nicht mit diesen Schritten neu initialisieren oder
`task db:seed-demo` zurücksetzen. Bestehende Daten und Benutzer bleiben erhalten; bei
fehlendem Admin muss dessen Zugang separat wiederhergestellt werden.

## 3. Hub-Frontend bauen und Dienste starten

Das Frontend verwendet die API-Adresse zur **Buildzeit**. `/api` verweist auf
denselben Ursprung wie das Frontend; Nginx entfernt dieses Präfix bei der Weiterleitung
an das Backend. Auf dem **vServer**:

```sh
cd /opt/libre-stage-score/frontend
VITE_API_URL=/api npm run build
cd ..
```

In einer separaten Administrator-Shell auf dem **vServer** die folgenden Dateien
anlegen. Pfade und Benutzernamen müssen zur tatsächlichen Installation passen.

`/etc/systemd/system/libre-stage-api.service`:

```ini
[Unit]
Description=Libre Stage Score API
After=network.target

[Service]
User=lss
Group=lss
WorkingDirectory=/opt/libre-stage-score
EnvironmentFile=/opt/libre-stage-score/.env
ExecStart=/opt/libre-stage-score/.venv/bin/uvicorn backend.main:app --host 127.0.0.1 --port 8000 --proxy-headers --forwarded-allow-ips=127.0.0.1
Restart=on-failure

[Install]
WantedBy=multi-user.target
```

`/etc/systemd/system/libre-stage-frontend.service`:

```ini
[Unit]
Description=Libre Stage Score Frontend
After=network.target

[Service]
User=lss
Group=lss
WorkingDirectory=/opt/libre-stage-score/frontend
Environment=HOST=127.0.0.1
Environment=PORT=3000
Environment=ORIGIN=https://hub.example.org
ExecStart=/usr/bin/node build
Restart=on-failure

[Install]
WantedBy=multi-user.target
```

`/usr/bin/node` gegebenenfalls an `command -v node` anpassen. Danach:

```sh
sudo systemctl daemon-reload
sudo systemctl enable --now libre-stage-api libre-stage-frontend
sudo systemctl status libre-stage-api libre-stage-frontend --no-pager
curl -fsS http://127.0.0.1:8000/health
```

## 4. HTTPS-Reverse-Proxy einrichten

Auf dem **vServer** `/etc/nginx/sites-available/libre-stage-score` anlegen:

```nginx
server {
    listen 80;
    server_name hub.example.org;
    client_max_body_size 500m;

    location /api/ {
        proxy_read_timeout 300s;
        proxy_pass http://127.0.0.1:8000/;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_set_header X-Forwarded-For $remote_addr;
    }

    location / {
        proxy_pass http://127.0.0.1:3000;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_set_header X-Forwarded-For $remote_addr;
    }
}
```

Der abschließende Schrägstrich in `proxy_pass http://127.0.0.1:8000/` ist wichtig:
Er ersetzt `/api/`, sodass beispielsweise `/api/health` beim Backend als `/health`
ankommt. Der Pfad `/api/` ist damit für die API reserviert.

Nginx überschreibt die Forwarded-Header; Uvicorn vertraut nur dem lokalen Proxy. Falls
ein weiterer Proxy vorgeschaltet ist, muss dessen Vertrauenskette gesondert abgesichert
werden. Beispiel für die Aktivierung und Zertifikatsausstellung:

```sh
sudo ln -s /etc/nginx/sites-available/libre-stage-score /etc/nginx/sites-enabled/libre-stage-score
sudo nginx -t
sudo systemctl reload nginx
sudo certbot --nginx -d hub.example.org --redirect
sudo nginx -t
sudo systemctl reload nginx
sudo certbot renew --dry-run
```

Jetzt `https://hub.example.org/api/health` und `https://hub.example.org` aufrufen und
mit dem angelegten Administrator anmelden. Dienste prüfen mit
`sudo journalctl -u libre-stage-api -u libre-stage-frontend -n 100 --no-pager`.
Nach Änderungen an `.env` die API neu starten; nach Änderungen an `VITE_API_URL` das
Frontend neu bauen und den Frontend-Dienst neu starten.

Bei der Umstellung einer bestehenden Installation auf diesen Aufbau müssen auch
vorhandene Hub-Peer-URLs auf `https://hub.example.org/api` geändert werden. Bestehende
Datenbanken dabei nicht neu initialisieren.

## Alternative zu den Schritten 1 bis 4: Hub mit Docker

Dieser Weg richtet einen **neuen** Hub mit dem Image aus der GitHub Container Registry
ein. Das Image (`linux/amd64`) enthält Frontend, API, Nginx und Poppler; Git, Node.js,
uv, Task und die systemd-Units werden auf dem vServer nicht benötigt. DNS und
Portfreigaben gelten wie oben beschrieben.

### Docker installieren und Konfiguration anlegen

```sh
sudo apt update
sudo apt install docker.io nginx certbot python3-certbot-nginx
sudo systemctl enable --now docker
sudo mkdir -p /opt/libre-stage-score
sudo install -m 600 /dev/null /opt/libre-stage-score/lss.env
sudoedit /opt/libre-stage-score/lss.env
```

Inhalt von `lss.env`, ohne Anführungszeichen. Für die beiden Schlüssel jeweils
unabhängig `openssl rand -hex 32` ausführen und beide dauerhaft sichern:

```dotenv
SECRET_KEY=<eigener-zufaelliger-hub-schluessel>
NODE_NAME=hub
ORIGIN=https://hub.example.org
FRONTEND_URL=https://hub.example.org
CORS_ORIGINS=https://hub.example.org
AUTH_COOKIE_SECURE=true
AUTH_COOKIE_SAMESITE=lax
PUBLIC_HUB_FRONTEND_URL=https://hub.example.org
MAGIC_LINK_SECRET_KEY=<eigener-zufaelliger-magic-link-schluessel>
SYNC_ENABLED=false
SYNC_PEERS=
```

### Container starten und Administrator anlegen

Ist das Paket in GitHub nicht öffentlich, zuerst `sudo docker login ghcr.io` mit dem
GitHub-Benutzernamen und einem Token (classic) mit `read:packages` ausführen. Dann:

```sh
sudo docker run -d --name lss --restart unless-stopped \
  -p 127.0.0.1:8080:8080 -v lss-data:/data \
  --env-file /opt/libre-stage-score/lss.env \
  ghcr.io/calphiko/libre-stage-score:latest
sudo docker logs lss
curl -fsS http://127.0.0.1:8080/api/health
```

Den Port ausschließlich an `127.0.0.1` binden. Beim ersten Start legt der Container eine
leere Datenbank ohne Benutzer im Volume `lss-data` an; `task node:init` entfällt. Die im
Log nach `Node initialized:` ausgegebene UUID als **Hub-UUID** notieren.

Für den ersten Administrator mit `sudo docker exec -it lss bash` eine Shell im Container
öffnen und dort den Python-Block aus [Schritt 2](#2-leere-hub-datenbank-und-administrator-anlegen)
ausführen, dabei die erste Zeile `uv run python - <<'PY'` durch `python - <<'PY'`
ersetzen. Danach die Shell mit `exit` verlassen.

### HTTPS einrichten

Nginx auf dem vServer übernimmt nur TLS; die Aufteilung auf `/` und `/api/` geschieht im
Container. `/etc/nginx/sites-available/libre-stage-score` anlegen:

```nginx
server {
    listen 80;
    server_name hub.example.org;
    client_max_body_size 500m;

    location / {
        proxy_read_timeout 300s;
        proxy_pass http://127.0.0.1:8080;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_set_header X-Forwarded-For $remote_addr;
    }
}
```

```sh
sudo ln -s /etc/nginx/sites-available/libre-stage-score /etc/nginx/sites-enabled/libre-stage-score
sudo nginx -t
sudo systemctl reload nginx
sudo certbot --nginx -d hub.example.org --redirect
sudo certbot renew --dry-run
```

Danach `https://hub.example.org` aufrufen und anmelden.

### Spokes mit dem Docker-Hub verbinden

Die Schritte 5 bis 7 gelten mit folgenden Abweichungen auf dem **vServer**. Die Befehle
auf dem Mac bleiben gleich.

- **Projektstand ermitteln:** statt `git rev-parse HEAD`

  ```sh
  sudo docker inspect -f '{{ index .Config.Labels "org.opencontainers.image.revision" }}' lss
  ```

- **Peer-Schlüssel ergänzen:** `MAC_SYNC_KEY` und `MAGIC_LINK_HUB_NODE_ID` in `lss.env`
  eintragen. `docker restart` liest die Datei nicht neu ein; den Container daher neu
  erzeugen (`sudo docker rm -f lss`, danach den obigen `docker run`-Befehl erneut
  ausführen). Die Daten im Volume bleiben erhalten. Das gilt für jede Änderung an
  `lss.env`.
- **Snapshot exportieren:**

  ```sh
  sudo docker exec lss sh -c 'umask 077; python -m backend.operations export-snapshot --output /data/hub-snapshot.zip'
  sudo docker exec lss python -c "import zipfile; print(zipfile.ZipFile('/data/hub-snapshot.zip').read('manifest.json').decode())"
  sudo docker cp lss:/data/hub-snapshot.zip /opt/libre-stage-score/hub-snapshot.zip
  sudo chown <ssh-benutzer> /opt/libre-stage-score/hub-snapshot.zip
  sudo chmod 600 /opt/libre-stage-score/hub-snapshot.zip
  sudo docker exec lss rm /data/hub-snapshot.zip
  ```

  Anschließend wie in Schritt 6 per `scp` übertragen.
- **Snapshot-Cursor bestätigen:**

  ```sh
  sudo docker exec lss python -m backend.operations ack-bootstrap --peer-id <standort-uuid> --cursor <change_cursor>
  ```

### Updates und Sicherung des Containers

Vor jedem Update das Volume bei gestopptem Container sichern. Migrationen müssen laufen,
**bevor** die neue API startet:

```sh
sudo docker pull ghcr.io/calphiko/libre-stage-score:latest
sudo docker stop lss
sudo install -d -m 700 /opt/libre-stage-score/backup
sudo docker run --rm --user root -v lss-data:/data:ro \
  -v /opt/libre-stage-score/backup:/backup \
  ghcr.io/calphiko/libre-stage-score:latest \
  tar -czf "/backup/lss-data-$(date +%F-%H%M).tar.gz" -C /data .
sudo docker run --rm -v lss-data:/data --env-file /opt/libre-stage-score/lss.env \
  ghcr.io/calphiko/libre-stage-score:latest alembic upgrade head
```

Nur wenn Sicherung und Migration erfolgreich waren, den alten Container mit
`sudo docker rm lss` entfernen und den `docker run`-Befehl von oben erneut ausführen.
Spokes anschließend auf denselben Projektstand bringen. Das Volume `lss-data` nicht
löschen. Die Sicherung enthält sensible Daten und sollte zusätzlich außerhalb des
vServers aufbewahrt werden.

## Spoke als macOS-App (Regelfall)

Spokes werden normalerweise als Desktop-App aus dem Branch
[`rust-spoke`](https://github.com/calphiko/libre-stage-score/tree/rust-spoke) betrieben.
Die App bringt Backend und Frontend mit; die manuellen Schritte 5 bis 7 weiter unten
entfallen. Jeder Mac ist ein eigener Spoke mit eigener Node-UUID und eigenem
Peer-Schlüssel.

### App bauen

Zuerst den Hub auf den aktuellen Stand von `main` bringen. Der Build verwendet immer den
dann aktuellen Commit von `origin/main`, unabhängig von lokalen Änderungen.

Zusätzlich zu den [macOS-Werkzeugen aus Schritt 5](#macos-vorbereiten) wird
[Rust](https://rustup.rs/) benötigt. Dann in einem neuen Verzeichnis:

```sh
git clone --branch rust-spoke https://github.com/calphiko/libre-stage-score.git libre-stage-desktop
cd libre-stage-desktop
task desktop:mac
cat desktop/target/main-build.json
```

`main_commit` mit dem Projektstand des Hubs vergleichen. Das Installationspaket liegt
unter `desktop/target/release/bundle/`. Sie ist nicht
signiert oder notarisiert; auf anderen Macs kann macOS den Start deshalb blockieren.
`poppler` muss auf jedem Mac installiert sein, der die PDF-Vorschau nutzt.

### App koppeln

1. Auf dem Hub als Administrator anmelden und unter
   **Systemeinstellungen → Synchronisation → Spoke koppeln** einen Kopplungscode
   erzeugen. Er gilt 10 Minuten und nur einmal; ein Neustart des Hubs verwirft ihn.
2. Die App installieren und starten. Vor dem Login die Hub-Adresse (z. B.
   `hub.example.org`) und den Code eingeben.
3. Mit einem Benutzer vom Hub anmelden.

Schlüsseltausch, Registrierung, Datenübernahme und Snapshot-Bestätigung erledigen Hub
und App selbst; `.env`, Peer-Variablen und Snapshot-Dateien sind nicht nötig. SMTP-
Zugangsdaten und Sitzungen werden nicht übertragen. PDFs folgen über die
Synchronisation, die nur bei laufender App stattfindet.

Der gemeinsame Schlüssel liegt auf beiden Seiten in `backend/db/peer-keys.json` im
jeweiligen Datenverzeichnis und gehört zur Sicherung. Wird der Peer auf dem Hub
entfernt, erlischt auch sein Schlüssel. Fehler stehen in `backend.log` unter
`~/Library/Application Support/org.librestage.score.spoke`. Nach Hub-Updates mit
Schema- oder Protokolländerungen die App neu bauen und installieren.

Eine bereits vorhandene Datenbank wird nie überschrieben. Um eine früher gestartete
App zu koppeln, die App beenden und das genannte Verzeichnis umbenennen. Soll die App
ohne Hub mit Demo-Daten laufen, in dessen `.env` vor dem ersten Start mit Datenbank
`NODE_ROLE=standalone` setzen.

Spokes ohne App (Server oder Kommandozeile) können mit leerer Datenbank und derselben
`.env` wie beim späteren Betrieb so gekoppelt werden:

```sh
uv run python -m backend.operations pair --hub-url hub.example.org --code XXXX-XXXX-XXXX
```

Danach mit `SYNC_ENABLED=true` starten. Die Schritte 5 und 6 entfallen.

## 5. Lokalen Standort am Hub registrieren

### macOS vorbereiten

Auf dem **Mac** das Terminal öffnen. Falls noch nicht vorhanden, die
[Xcode Command Line Tools](https://developer.apple.com/xcode/resources/) und
[Homebrew](https://brew.sh/) installieren. Anschließend die benötigten Werkzeuge
installieren:

```sh
brew install git node uv go-task poppler
git --version
node --version
npm --version
uv --version
task --version
pdftoppm -v
```

`uv` benötigt Python ab 3.11 und kann eine passende Version selbst bereitstellen.
Poppler stellt `pdftoppm` für die PDF-Vorschau bereit. Alle folgenden Befehle für den
lokalen Rechner werden auf dem Mac im Terminal ausgeführt; ein zweiter Terminal-Tab
wird erst zum Starten des Frontends benötigt. Der Mac muss den Hub per HTTPS und für
die Snapshot-Übertragung per SSH erreichen können.

### Spoke anlegen und registrieren

Auf dem **vServer** den aktuell installierten Projektstand ermitteln:

```sh
cd /opt/libre-stage-score
git rev-parse HEAD
```

Auf dem **Mac** in einem Verzeichnis ohne vorhandenen Checkout klonen und denselben
Commit auschecken. `<hub-commit>` durch die Ausgabe vom vServer ersetzen:

```sh
git clone https://github.com/calphiko/libre-stage-score.git
cd libre-stage-score
git switch --detach <hub-commit>
task install
cp .env.example .env
chmod 600 .env
```

Die folgenden lokalen Befehle im Projektverzeichnis ausführen. Einen vorhandenen
Spoke nicht erneut initialisieren oder dessen `.env` überschreiben.

Vor dem ersten Start eine neue Standort-UUID mit `python3 -c 'import uuid; print(uuid.uuid4())'`
erzeugen und notieren. Ein weiteres Mal `openssl rand -hex 32` ausführen: Das Ergebnis
ist der **gemeinsame Peer-Schlüssel** nur für dieses Hub-Standort-Paar. Den Wert über
einen geschützten Kanal auf beide Rechner bringen; nicht per Chat, Git oder als
Kommandozeilenargument weitergeben.

Auf dem **vServer** in `.env` ergänzen; vorhandene Einträge anderer Spokes beibehalten:

```dotenv
MAC_SYNC_KEY=<gemeinsamer-peer-schluessel>
MAGIC_LINK_HUB_NODE_ID=<hub-uuid>
```

Für jeden weiteren Spoke einen anderen Variablennamen und Schlüssel verwenden und
diesen Namen in dessen Peer-Konfiguration und lokaler `.env` eintragen. Die Hub-UUID
bleibt für alle Spokes dieselbe; eine bereits korrekt gesetzte
`MAGIC_LINK_HUB_NODE_ID` nicht duplizieren.

Die API neu starten: `sudo systemctl restart libre-stage-api`. Als Admin im
Hub-Frontend die Seite **Synchronisation** öffnen und unter **Peer hinzufügen** setzen:

- **Node-UUID des Gegenübers:** die neue Standort-UUID.
- **Basis-URL:** `https://spoke.example.invalid`
- **Schlüssel-Umgebungsvariable(n):** `MAC_SYNC_KEY`

Der `.invalid`-Name ist hier ein absichtlich nicht auflösbarer Platzhalter, **keine**
erreichbare Standortadresse. Er ist nur für diese Topologie mit deaktiviertem Hub-Worker
geeignet. Der Peer muss dennoch aktiv bleiben: Der Hub authentifiziert damit eingehende
Anfragen und hält dessen Cursor vor. Ein direkter Abruf fehlender PDFs vom Hub zum
Standort funktioniert damit nicht; der lokale Worker überträgt PDFs bei Strategie
`all` selbst.

## 6. Snapshot exportieren und lokal wiederherstellen

Den Standort zuerst wie oben registrieren, damit während des Transfers entstehende
Änderungen für ihn vorgehalten werden. Auf dem **vServer**:

```sh
cd /opt/libre-stage-score
umask 077
task snapshot:export OUTPUT=hub-snapshot.zip
unzip -p hub-snapshot.zip manifest.json
```

Den Wert `change_cursor` notieren. Das Archiv enthält sensible Daten einschließlich
Passwort-Hashes, aber keine PDF-Inhalte oder Secrets. Per verschlüsseltem `scp` auf den
lokalen Rechner übertragen, beispielsweise dort:

```sh
scp <ssh-benutzer>@<vserver>:/opt/libre-stage-score/hub-snapshot.zip ./hub-snapshot.zip
chmod 600 hub-snapshot.zip
```

Der SSH-Benutzer muss das Archiv lesen dürfen; den Zugriff nur gezielt gewähren.
Auf dem **lokalen Rechner** in `.env` die folgenden Werte setzen. Einen neuen,
eigenständigen `SECRET_KEY` mit `openssl rand -hex 32` erzeugen:

```dotenv
SECRET_KEY=<eigener-zufaelliger-lokaler-schluessel>
DATABASE_URL=sqlite:///./backend/db/app.db
NODE_ID=<standort-uuid>
NODE_NAME=standort
FRONTEND_URL=http://localhost:5173
CORS_ORIGINS=http://localhost:5173
AUTH_COOKIE_SECURE=false
AUTH_COOKIE_SAMESITE=lax
MAC_SYNC_KEY=<derselbe-gemeinsame-peer-schluessel>
SYNC_ENABLED=true
SYNC_PDF_STRATEGY=all
SYNC_PEERS=
```

Jetzt **vor dem ersten lokalen Backend-Start** und ohne `task node:init` auf dem
lokalen Rechner:

```sh
task node:restore-snapshot SNAPSHOT=hub-snapshot.zip \
  HUB_URL=https://hub.example.org/api \
  HUB_CREDENTIALS_REFERENCE=MAC_SYNC_KEY
```

Der Restore verlangt eine neue, leere Datenbank und überschreibt keine Datenbank mit
Tabellen. Er legt den Hub-Peer und dessen Empfangs-Cursor automatisch an. Die
Hub-URL enthält das `/api`-Präfix, damit auch die Synchronisationsanfragen das Backend
erreichen. Die Schlüsselreferenz ist der Name der lokalen Umgebungsvariable, nicht ihr
Wert.
Erst nach erfolgreichem Restore auf dem **vServer** den notierten Snapshot-Cursor
bestätigen:

```sh
task snapshot:ack-bootstrap PEER_ID=<standort-uuid> CURSOR=<change_cursor>
```

Snapshots anschließend nach dem eigenen Aufbewahrungskonzept geschützt löschen oder
aufbewahren; nicht ins Repository einchecken.

## 7. Lokal starten und Verbindung prüfen

Auf dem **lokalen Rechner** im Projektverzeichnis:

```sh
uv run uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

In einem zweiten lokalen Terminal-Tab ebenfalls in das Projektverzeichnis wechseln und
das Frontend starten:

```sh
cd ~/libre-stage-score
task frontend-dev
```

Falls der Checkout an einem anderen Ort liegt, den Pfad entsprechend anpassen.
`http://localhost:5173` öffnen und mit dem vom Hub übernommenen Administrator
anmelden. Die lokale API startet genau einen integrierten Worker; `task sync-worker`
nicht zusätzlich starten. Das lokale HTTP-Frontend ist nur für den Zugriff auf diesem
Rechner gedacht. Für Zugriff über das Netzwerk ist auch lokal ein abgesicherter
HTTPS-Aufbau erforderlich.

Die beiden Terminal-Tabs müssen geöffnet bleiben; mit `Ctrl+C` lassen sich die Dienste
jeweils beenden. Im Ruhezustand des Mac oder bei beendeter API läuft kein Abgleich.
Lokale Änderungen werden nach dem nächsten Start und bei erreichbarem Hub abgeglichen.
Dies ist ein manueller Start, kein automatischer macOS-Hintergrunddienst.

Unter **Synchronisation** auf dem Standort prüfen, ob beim Hub ein erfolgreicher
Abgleich erscheint. Eine Änderung am Hub und eine andere lokal anlegen und jeweils
auf der Gegenseite prüfen; danach eine PDF übertragen und öffnen. Der Standardabstand
zwischen erfolgreichen Abgleichen beträgt 60 Sekunden. Der Hub zeigt bei dieser
Topologie wegen seines deaktivierten Workers eine entsprechende Warnung; sein
Peer-Erreichbarkeitsstatus ist kein Nachweis für das Ergebnis des lokalen Workers.
`/health` prüft die Datenbank, nicht die Erreichbarkeit des Peers.

Bei Fehlern API-Logs und lokale Sync-Seite prüfen: stimmen UUIDs, identische
Peer-Schlüssel, Schlüsselreferenz, HTTPS-Zertifikat und Projektversion? HTTP 426 weist
auf inkompatible Protokoll- oder Schemaversionen hin. Die lokale Uhr und die Serveruhr
müssen stimmen. Änderungen an `.env` erfordern einen Neustart der jeweiligen API.

## Betrieb und Sicherung

Regelmäßig Snapshots **und separat** die Dateiablage sichern: Snapshots enthalten nur
einen Blob-Index, keine PDFs oder Original-Uploads. Die Standardablage liegt unter
`backend/storage`; ein gesetztes `LIBRE_STAGE_DATA_ROOT` verändert deren Wurzel.
Secrets getrennt und geschützt sichern. Besonders Dateien, die nur an einem Standort
existieren, müssen separat gesichert werden. Ein Snapshot-Restore erzeugt ein neues
Replikat, keinen getesteten Ersatz-Hub mit derselben Identität. Details zu Restore,
PDF-Strategien und Einschränkungen stehen in
[ADR Phase 8](ADR_DISTRIBUTED_SYNC_PHASE_8.md).

Optional können Magic-Link-Verwaltungsanfragen vom Standort an den Hub delegiert werden:
Auf dem Hub `MAGIC_LINK_ALLOWED_SPOKES=<standort-uuid>` setzen und die API neu starten.
Nur vertrauenswürdige Standorte freischalten. Der Hub benötigt weiterhin die oben
konfigurierte öffentliche Frontend-URL und den stabilen Magic-Link-Schlüssel; die
Verwaltung vom Standort setzt einen erfolgreichen aktuellen Abgleich voraus.
