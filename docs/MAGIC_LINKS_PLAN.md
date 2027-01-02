# Plan: Magic-Links für Stücke und Stimmen

## Ziel und Rahmen

Admins und Editoren erstellen Links, über die Empfänger **ohne Benutzerkonto und ausschließlich lesend** auf
freigegebene Stücke und Noten zugreifen. Ein Link öffnet die gewohnte Stückoberfläche in einem separaten
Freigabemodus. Er gilt für eine Woche, zwei Wochen, einen Monat, ein Jahr (365 Tage) oder bis zu einem gewählten Datum; die
Datumsauswahl ist auf maximal 365 Tage begrenzt.

Der Ersteller ist verpflichtend. Klarname, E-Mail und Kommentar zum Empfänger sind jeweils optional und dürfen
auch alle leer sein. Sie dienen der Verwaltung, nicht der Identitätsprüfung: Wer den Link besitzt, kann ihn
weitergeben. Die gültigen Links und ihre Berechtigungen liegen in separaten SQL-Tabellen; ein neuer
Backend-Router `/magic-links` stellt den Zugriff ohne Benutzeranmeldung bereit.
Magic-Link-URLs verwenden immer die öffentlich erreichbare **Hub-URL**, unabhängig davon, wo die
Erstellung angestoßen wird. Wird sie auf einem Spoke angestoßen, erfolgt die Erstellung direkt auf dem
erreichbaren Hub; ohne Verbindung wird kein Link erzeugt. Die Erstellung und Verwaltung sollen dabei
auch in der Oberfläche des Spokes möglich sein, ohne zusätzliche Anmeldung am Hub.

## Verifizierungsstand

Abgleich mit dem Arbeitsstand vom 20.12.2026. Abgehakte Punkte beschreiben umgesetzte Teilfunktionen;
die gesonderten Testpunkte bleiben offen, solange ihre vollständige Abnahme fehlt.

- Erstellung und Verwaltung auf dem Spoke werden nach einem vollständigen Abgleich an den Hub delegiert;
  dieser erstellt, signiert und speichert den Link. Ohne erreichbaren Hub oder bei Sync-Konflikten wird kein
  lokaler Link erzeugt. Die Integrationstests verwenden zwei getrennte Datenbanken und unterschiedliche IDs.
- Der Hub akzeptiert nur explizit freigeschaltete Spokes und prüft die gebundene Delegation sowie den aktiven
  Benutzer und dessen Rolle. SQLite-Sperren sichern die Abgleichsgrenze während der Anfrage; andere Datenbanken
  werden für die Delegation derzeit abgelehnt. Die Konfiguration steht in `README.md`.
- Die Magic-Link-Tabellen werden nicht laufend repliziert. Der SQLite-Snapshot enthält die gesamte Datenbank
  einschließlich Empfänger- und Zugriffsdaten; beim Restore für einen neuen Spoke werden diese lokalen Daten
  entfernt. Ein getesteter Ersatz-Hub-Restore fehlt weiterhin.
- Der bisherige tabbezogene Share-Kontext wird vor Prüfung eines neuen Link-Fragments gelöscht. Die
  Verwaltung kann aktive Links erneut kopieren: Das Backend rekonstruiert dafür das Token.
- Die Modal- und Icon-Dateien sind im aktuellen Arbeitsverzeichnis noch untracked. Ihr beschriebener Stand
  gilt nur, solange sie Teil des Arbeitsverzeichnisses sind.

## Freigabemodell

Ein Link kann mehrere Freigaben unterschiedlicher Arten kombinieren. Die Berechtigungen sind die **Vereinigung
dieser einzelnen Freigaben**, nicht das Kreuzprodukt unabhängiger Stück- und Instrumentlisten:

1. **Ganzes Stück:** Ein Eintrag in `magic_link_song` gibt alle Stimmen genau dieses Stücks frei.
2. **Sammlung:** Ein Eintrag in `magic_link_collections` gibt für genau diese Sammlung die ausgewählten
   Instrumentengruppen und/oder einzelnen Instrumente frei. Beispiel: Sammlung „Konzert 2026“ und Gruppe
   „Flöten“ erlauben nur die zugehörigen Flötenstimmen der Stücke dieser Sammlung. Ein ausdrücklicher Modus
   „alle Instrumente“ ermöglicht die Freigabe sämtlicher Stimmen der Sammlung.
3. **Einzelne Stimme:** Ein Eintrag in `magic_link_song_instrument` gibt genau die ausgewählte Score-Datei
   eines Stücks frei, nicht alle Scores desselben Instruments.

Gruppen und Instrumente werden pro Sammlungsfreigabe gespeichert, nicht global pro Link. Die vorhandenen
`groups` und `group_instruments` als Grundlage für Instrumentengruppen prüfen. Ein gewähltes Instrument einer
Sammlung umfasst dort die zugehörigen Scores. Es gibt keine implizite Freigabe aller Instrumente bei leerer
Auswahl; für eine Sammlung ist mindestens eine Gruppe, ein Instrument oder „alle Instrumente“ erforderlich.

Die zentrale Berechtigungsprüfung für eine Score-Datei erlaubt den Zugriff genau dann, wenn der Link aktiv ist
und mindestens eine dieser Bedingungen zutrifft:

- Das Stück hat eine direkte Ganzstückfreigabe.
- Die konkrete Score-ID hat eine Einzelstimmenfreigabe.
- Das Stück gehört zu einer freigegebenen Sammlung und das Instrument des Scores ist für **diese** Sammlung
  direkt, über eine dort gewählte Gruppe oder durch „alle Instrumente“ freigegeben.

Stücke und Stimmen nur anzeigen, soweit sie von diesen Regeln gedeckt sind; insbesondere auf Listen,
verschachtelte Metadaten und den direkten PDF-Abruf dieselbe Regel anwenden. Eine direkte Ganzstückfreigabe ist
bewusst umfassender als eine Einzelstimmenfreigabe. Die UI zeigt vor dem Erstellen eine verständliche
Zusammenfassung der gewählten Freigaben.

### Verhalten bei Änderungen

Freigaben werden **dynamisch** anhand der aktuellen Daten ausgewertet: Neue Stücke in einer freigegebenen
Sammlung und neue Instrumente in einer dort freigegebenen Gruppe erweitern den Zugriff automatisch. Neue
passende Scores werden ebenfalls zugänglich; bei einer Ganzstückfreigabe gilt das für alle neuen Stimmen des
Stücks. Entfernte oder gelöschte Zuordnungen entziehen die daraus resultierende Berechtigung, sofern keine
andere Freigabe den Zugriff weiterhin erlaubt. Eine Einzelstimmenfreigabe bleibt auf ihre konkrete Score-ID
beschränkt. Vorschau und Verwaltung weisen auf die dynamische Erweiterung hin.

Die Auswertung erfolgt auf dem Hub anhand seines aktuellen Datenstands. Änderungen auf einem Spoke wirken
erst nach erfolgreicher Synchronisation zum Hub; bis dahin können auch entfernte Zuordnungen weiterhin Zugriff
gewähren. Die Oberfläche weist bei ausstehendem Sync darauf hin; ein sofortiger Entzug ist bei unterbrochener
Verbindung nicht garantiert.

### Mehrere Links im Browser

Jeder Tab führt seinen eigenen Share-Kontext. Zwei verschiedene Links in zwei Tabs dürfen sich nicht gegenseitig
ersetzen, und eine normale Anmeldung bleibt davon unabhängig. Ein gemeinsames Share-Cookie ist dafür nicht
geeignet; der Share-Kontext wird tabbezogen übermittelt, auch beim PDF-Abruf.

## Beschlossener Vorschlag für die noch offenen Designpunkte

Die folgenden Entscheidungen ergänzen die obigen Anforderungen und werden bei der Umsetzung verbindlich.

1. **Erstellerstatus:** Die Gültigkeit eines Links prüft den Ersteller nicht. Wird ein Benutzer deaktiviert,
   bleiben seine Links weiterhin bis Ablauf oder ausdrücklichem Widerruf gültig. Eine Reaktivierung hat keine
   Auswirkung. Admins und Editoren können eigene beziehungsweise alle Links widerrufen. Der Ersteller bleibt
   als UUID und als verwaltungsrelevante Metadaten nachvollziehbar; bei einem Soft-Delete wird die Zuordnung
   nicht stillschweigend entfernt.
2. **Spoke-Delegation:** Erstellung, Liste und Widerruf laufen über einen separaten, kurzen
   `/sync/magic-links/delegate`-Endpunkt des Hubs. Neben der normalen Peer-JWT-Authentifizierung enthält die
   Anfrage eine zusätzliche Delegationsbestätigung mit Hub-ID, Spoke-ID, Benutzer-UUID, Aktion, kanonisch
   gehashtem Request-Payload, Zufalls-ID (`jti`), `iat`, `exp` und einem einmaligen Ablauf von höchstens fünf
   Minuten. Das vorhandene Peer-Signatursystem signiert die Bestätigung; der Peer-Key wird niemals als
   Benutzeridentität behandelt. Der Hub prüft Peer-Status, Freischaltung, Benutzer-UUID, aktiven Benutzerstatus
   und aktuelle Rolle in seiner eigenen Datenbank. Eine erfolgreiche Bestätigung ist nur für die gebundene
   Aktion und den gebundenen Payload wiederverwendbar. `jti` wird kurzzeitig serverseitig dedupliziert.
3. **Abgleichsgrenze:** Vor jeder Delegation führt der Spoke einen vollständigen Sync-Durchlauf für den
   vorgesehenen Hub aus. Die Anfrage enthält den eigenen Push- und Pull-Cursor sowie den letzten erfolgreichen
   Sync-Zeitpunkt. Der Hub akzeptiert nur, wenn seine Cursor für den Spoke beide Richtungen abgedeckt haben,
   der letzte erfolgreiche Sync innerhalb eines konfigurierbaren Fensters liegt und keine offenen Outbound-
   Änderungen für den Spoke mehr vorhanden sind. Die Hub-Änderungskonfiguration wird zusätzlich auf den
   Vergleichszeitpunkt eingefroren und der betroffene Inhalt durch UUID geprüft. Bei Fehlern oder Konflikten
   wird die Verwaltung abgewiesen; UI und API zeigen einen verständlichen Abgleichsfehler.
4. **Auswirkungen auf mehrere Knoten:** Die Abgleichsgrenze garantiert nur den Stand des anfragenden Spokes
   und des Hubs. Änderungen anderer getrennter Spokes können noch nicht synchronisiert sein. Das wird in der
   Oberfläche nicht als rückwirkende Zusage dargestellt; Lesezugriffe auf dem Hub verwenden jederzeit seinen
   aktuellen Datenstand.
5. **Zugriffsaggregation:** `magic_link_access` verwendet einen berechneten eindeutigen Bereichsschlüssel:
   Für `redeem` ist `score_id = NULL` und der Bereichsschlüssel `0`; für `score_document` ist der Bereichsschlüssel
   die Score-ID. Unique-Constraint beziehungsweise passende partial indexes sichern
   `(magic_link_id, event_type, utc_day, score_scope_key)`. Der Name `score_scope_key` ist technisch, wird nicht
   als personenbezogene Nutzerdaten gespeichert und bleibt intern.
6. **PDF-Deduplizierung:** Eine temporäre Tabelle `magic_link_document_operations` speichert
   `magic_link_id`, `score_id`, `operation_id`, `expires_at` und `succeeded_at`. Der eindeutige Schlüssel ist
   `(magic_link_id, operation_id)`; Einträge laufen nach 24 Stunden ab. Der Zähler wird erst bei erfolgreicher
   vollständiger Nicht-Range-Antwort atomar mit einem Insert in diese Tabelle erhöht. Bei parallelen Wiederholungen
   gewinnt genau ein erfolgreicher Vorgang; die Antwort wird weiterhin ausgeliefert, wenn die Statistik oder
   Deduplizierung fehlschlägt.

## 1. Datenmodell und Migration

Die Namen verwenden SQL-übliche Unterstriche statt Bindestriche. Die Tabellen werden zunächst per neuer
Alembic-Revision angelegt; bestehende Installationen und leere Datenbanken unterstützen.

- [x] `magic_links`: ID, eindeutige zufällige Token-ID (`jti`), eindeutiger Token-Hash, verpflichtende
  Ersteller-ID, Erstellzeit, Ablaufzeit, optional Widerrufszeit und letzte Nutzungszeit sowie optionale
  Empfängerfelder `name`, `email`, `comment`. Fremdschlüssel- und Löschverhalten für den Ersteller so
  festlegen, dass die Erstellerzuordnung nachvollziehbar bleibt. Der Erstellerstatus ist keine Gültigkeitsbedingung;
  ein deaktivierter oder soft-gelöschter Ersteller darf bestehende Links nicht ungültig machen.
- [x] Bei Deaktivierung eines Erstellers keine Link-Widerrufe erzeugen oder replizieren. Eine spätere
  Reaktivierung darf die Gültigkeit nicht verändern. Ein bloßer Entzug der Editor-/Admin-Rolle widerruft
  bestehende Links ebenfalls nicht; diese bleiben bis Ablauf oder ausdrücklichem Widerruf gültig.
- [x] `magic_link_song`: `magic_link_id`, `song_id`, eindeutige Kombination.
- [x] `magic_link_collections`: eigene ID, `magic_link_id`, `collection_id`, expliziter Modus
  `all_instruments`, eindeutige Link-/Sammlungskombination.
- [x] Zusätzliche Zuordnungen pro Sammlungsfreigabe, beispielsweise `magic_link_collection_groups` und
  `magic_link_collection_instruments`, mit Fremdschlüsseln auf die Freigabe und jeweilige Gruppe bzw. das
  Instrument. Modus und zugehörige Auswahl konsistent validieren.
- [x] `magic_link_song_instrument`: `magic_link_id`, `score_id`, eindeutige Link-/Score-Kombination. Dieselbe
  Score-ID darf in mehreren Links vorkommen.
  `scores` enthält `song_id` und `instrument_id`, aber keine Eindeutigkeit für diese Kombination: Eine Score-ID
  ist nötig, damit eine Einzelnotenfreigabe nicht versehentlich mehrere Dateien einschließt.
- [x] `magic_link_access` für das nachfolgend vorgeschlagene, begrenzte Zugriffsprotokoll. Indizes,
  Fremdschlüssel, eindeutige Kombinationen und Löschregeln in der Migration festlegen.
- [x] Soft-Deletes von Stücken, Scores, Sammlungen, Instrumenten, Gruppen und ihren Zuordnungen bei jeder
  Berechtigungsprüfung beachten. Ein gelöschtes Objekt darf nicht über eine noch vorhandene Freigabe lesbar sein.
- [ ] Alle neuen Tabellen zunächst **lokal und nicht laufend repliziert**, ohne `ReplicatedMixin`. Ein
  Ersatzknoten übernimmt beim Snapshot-Restore Links, Freigaben und Zugriffsprotokolle. Bestehende Links
  müssen dort mit demselben Magic-Link-Signaturschlüssel und der bisherigen öffentlichen Link-Adresse
  funktionieren. Der neue Knoten ersetzt den bisherigen; paralleler Betrieb mit synchronisierten Links oder
  Widerrufen ist nicht vorgesehen.
  **Teilstand:** Tabellen ohne `ReplicatedMixin` sind vorhanden. Beim Spoke-Restore werden die lokalen
  Magic-Link-Daten entfernt; ein gesonderter Hub-Ersatz-Workflow fehlt.
- [ ] Snapshot-Export und -Restore einschließlich `backend/operations.py` sowie
  `backend/schema.py`, Startup und Outbox berücksichtigen. Snapshots enthalten Empfängerinformationen und
  Zugriffsdaten und sind entsprechend zu schützen. Ein Restore stellt nur den Snapshot-Stand wieder her:
  Nach dessen Erstellung erfolgte Widerrufe können verloren gehen und sind vor erneuter Freigabe des Dienstes
  abzugleichen.
  **Teilstand:** `backend/operations.py` sichert und restauriert die vollständige SQLite-Datenbank; ein
  dedizierter Hub-Ersatz-Workflow und Tests für Magic-Links, Schlüssel und Widerrufe fehlen.
- [x] Auf dem Spoke angestoßene Erstellung durch den Hub durchführen lassen, einschließlich Signierung,
  Validierung und Speicherung sämtlicher Freigaben. Der Spoke speichert keinen separaten Link und benötigt
  keinen Magic-Link-Signaturschlüssel. Bei nicht erreichbarem Hub eine verständliche Fehlermeldung anzeigen;
  keinen lokal ausgestellten oder später stillschweigend synchronisierten Link vortäuschen.
- [x] Für Erstellung, Liste und Widerruf vom Spoke den lokal angemeldeten Benutzer ohne zusätzliche
  Hub-Anmeldung delegieren. Nur ausdrücklich am Hub dafür freigeschaltete, authentifizierte Spokes dürfen
  Identitäten übermitteln; der Hub prüft Peer-Status und Freischaltung sowie den aktiven Benutzer und dessen
  aktuelle Rolle anhand seiner eigenen Daten. Ein solcher Spoke ist für die behauptete Identität
  vertrauenswürdig; eine Kompromittierung kann deshalb Identitätsmissbrauch ermöglichen.
- [x] Ein eigenständiges Delegationsprotokoll mit kurzlebiger kryptografisch abgesicherter Benutzerbestätigung,
  Bindung an den vorgesehenen Hub und die Anfrage sowie Schutz vor Wiederverwendung entwerfen. Vorhandene
  Peer-Authentifizierung und Schlüsselverwaltung wiederverwenden, ohne Peer-Token als Benutzeridentität zu
  behandeln. Ohne gültige Bestätigung oder bei unbekanntem, deaktiviertem oder unzureichend berechtigtem
  Benutzer muss der Hub ablehnen.
  Der Hub prüft unter anderem Peer-JWT, explizite Freischaltung, Bindung an Hub, Aktion und Payload,
  maximale Laufzeit, Benutzerstatus, Rolle und Wiederverwendung der JTI.
- [ ] Replizierte Benutzer und Freigabeobjekte über stabile UUIDs statt lokale Datenbank-IDs zuordnen. Hub und
  Spoke können unterschiedliche Datenstände haben: Fehlende oder abweichende Objekte und Berechtigungen
  explizit behandeln und keine stillschweigende Erweiterung des Freigabeumfangs zulassen.
- [x] Magic-Link-Verwaltungsanfragen eines Spokes erst nach erfolgreichem Abgleich mit dem Hub erlauben;
  bei ausstehendem oder fehlgeschlagenem Abgleich keine Verwaltung ausführen und einen verständlichen Fehler
  anzeigen. Eine nachprüfbare Abgleichsgrenze und den Umgang mit gleichzeitigen Änderungen festlegen; der
  Abgleich mit dem anfragenden Spoke garantiert nicht, dass andere getrennte Knoten bereits synchronisiert sind.
  Spoke und Hub sperren ihre SQLite-Datenbanken für die Prüfung und delegierte Aktion; offene Konflikte und
  ausstehende Änderungen führen zur Ablehnung. Für andere Datenbanken ist die Delegation noch nicht freigegeben.

## 2. Token, Sitzung und Sicherheit

- [x] Signiertes JWT mit eigenem `scope = "magic_link"`, zufälligem `jti`, Ersteller-ID, `iat` und `exp`
  erzeugen. Optionale Empfängerangaben im Token nur, sofern vorhanden; Kommentar nicht unnötig im Token
  verbreiten. JWT-Inhalt ist **lesbar, nicht verschlüsselt**. Die Ersteller- und Empfängerangaben sind
  dokumentierte Metadaten, keine Identitätsprüfung des Linkinhabers.
- [x] Serverseitig nur den SHA-256-Hash des Tokens speichern. Bei
  jedem Zugriff Signatur, Token-Typ, `exp`, Hash, Datenbankeintrag, dortigen Ablauf und Widerruf sowie
  die Ersteller-ID prüfen. Der aktuelle Aktivierungsstatus oder die Rolle des Erstellers darf die Gültigkeit nicht
  beeinflussen. Ein gültig signiertes Token ohne passenden Tabelleneintrag gewährt keinen Zugriff.
  Berechtigte können über den Copy-Endpunkt das Token für aktive Links erneut rekonstruieren.
- [x] Link als `/magic#<token>` erzeugen. Das Frontend entfernt das Fragment umgehend aus der Adresszeile und
  übermittelt das Token an den Einlöseendpunkt. Weder Token noch vollständige URL protokollieren; Antworten mit
  Zugangsdaten und geschützte Inhalte einschließlich PDFs gegen Caching absichern.
- [ ] Link-URLs anhand einer explizit konfigurierten öffentlichen Hub-Frontend-Basis-URL erzeugen, nicht aus
  einem Request-Host oder der lokalen API-Adresse. Hub-Frontend und Share-API müssen zum Hub führen; korrekte
  Konfiguration und Weiterleitung beim Ersatz des Hub-Knotens dokumentieren und testen.
  **Teilstand:** Die URL wird explizit konfiguriert; die Hub-Konfiguration muss sicherstellen, dass Frontend
  und Share-API zum Hub führen. Die Weiterleitung beim Ersatz des Hub-Knotens ist noch nicht getestet.
- [x] Nach erfolgreicher Einlösung das Link-Token ausschließlich im `sessionStorage` des jeweiligen Tabs
  halten und für Share-Anfragen im `Authorization`-Header übermitteln; kein gemeinsames Share-Cookie und kein
  Refresh-Token. Nach einem Reload im selben Tab bleibt der Share-Kontext erhalten; beim Verlassen des
  Share-Modus wird er entfernt. HTTPS und CORS für die vorhandenen Deployment-Varianten prüfen.
  `sessionStorage` ist für JavaScript derselben Origin lesbar: XSS-Schutz und der Umgang mit dem
  Bearer-Token sind ausdrücklich sicherheitsrelevant.
- [x] Share-Endpunkte ausschließlich anhand des übermittelten Magic-Link-Tokens autorisieren, auch wenn
  gleichzeitig ein Benutzer-Cookie vorhanden ist. Beim Logout aus dem Share-Modus nur dessen tabbezogenen
  Kontext entfernen; die normale Anmeldung und andere Tabs bleiben unverändert. Verhalten beim Duplizieren
  eines Tabs berücksichtigen, da Browser dessen `sessionStorage` initial kopieren können.
- [x] Wird in einem Tab ein neuer Link geöffnet, den bisherigen Share-Kontext dieses Tabs vor dessen Prüfung
  beenden. Ist der neue Link ungültig, abgelaufen oder widerrufen, einen Fehler anzeigen und nicht auf die
  alte Freigabe zurückfallen; andere Tabs und die normale Anmeldung bleiben unverändert.
- [x] Bestehende Benutzerauthentifizierung akzeptiert keine Magic-Link-Tokens. Share-Sitzungen erhalten nur
  Zugriff auf ausdrücklich dafür vorgesehene Leseendpunkte. Verwaltung benötigt weiterhin normale Anmeldung und
  eine explizite Editor-/Admin-Rollenprüfung; öffentliche Einlösung verleiht keine Schreibrechte.
- [ ] Einlösung darf weder Benutzer-Cookies setzen oder löschen noch eine globale Share-Sitzung verändern.
  Origin-/CSRF-Verhalten für die Einlösung und die angemeldete Linkverwaltung ausdrücklich prüfen; keine
  pauschale Ausnahme einführen. Rate-Limits und generische Fehler für ungültige, abgelaufene und widerrufene
  Tokens vorsehen.
  **Teilstand:** Die Einlösung verändert keinen Share-Cookie; `/magic-links/redeem` ist allerdings explizit
  von der CSRF-Prüfung ausgenommen. Origin-Verhalten und Rate-Limits sind noch zu prüfen bzw. umzusetzen.
- [x] Bei Ablauf keinen automatischen Refresh oder Rückfall auf die normale Benutzersitzung durchführen. Der
  bisherige Refresh-Mechanismus in `frontend/src/lib/api.js` muss im Share-Modus entsprechend umgangen werden.
- [ ] Widerruf wird bei jeder neuen Anfrage wirksam; bereits heruntergeladene oder geöffnete PDFs lassen sich
  nicht zurückholen. Für den Ersatzknoten den Magic-Link-Signaturschlüssel sicher und separat vom Snapshot
  bereitstellen; Schlüsselverlust oder -wechsel invalidiert bestehende Links. Ein eigener
  `MAGIC_LINK_SECRET_KEY` wird bereits verwendet; fehlt er, wird die Erstellung abgewiesen.

## 3. API und Berechtigungen

Neuen Router `backend/routers/magic_links.py` in `backend/main.py` einbinden. Verwaltungs- und Share-Zugriffe
innerhalb des Routers klar trennen:

- [x] `POST /magic-links`: nur Editor/Admin. Request enthält optionale Empfängerangaben, eine der fünf
  Ablaufoptionen und mindestens eine konkrete Freigabe: ganze Stücke, Sammlungen mit jeweils eigener Auswahl
  oder einzelne Score-IDs. Existenz, aktive Objekte, Grenzen, gültige E-Mail und widersprüchliche/leere
  Sammlungsfilter prüfen; Transaktion für Link und sämtliche Zuordnungen. Antwort enthält den einmalig
  angezeigten Link und Verwaltungsmetadaten.
- [x] `GET /magic-links`: aktive Links mit Ersteller, optionalen Empfängerdaten, Ablauf und
  Freigabezusammenfassung auflisten; Editoren sehen nur eigene, Admins alle. Token und vollständige URL nicht
  ausgeben. Optionalen Filter für abgelaufene/widerrufene Links nur bei Bedarf vorsehen.
- [x] `DELETE /magic-links/{id}`: widerrufen; Editoren nur eigene Links, Admins alle. Existenz und Rechte
  explizit prüfen.
- [x] `POST /magic-links/redeem` und `GET /magic-links/session`: Einlösung bzw. Prüfung des tabbezogenen
  Share-Kontexts ohne Benutzeranmeldung, aber mit gültigem Magic-Link-Nachweis. Fehlermeldungen für ungültige
  Links vereinheitlichen. Die Einlösung dient Oberfläche und Statistik, ist aber keine technische
  Voraussetzung für weitere Lesezugriffe: Share-Endpunkte prüfen das Link-Token direkt bei jeder Anfrage.
- [x] Eigene lesende Share-Endpunkte unter `/magic-links` für Sammlungen, Stücke, Scores und
  `scores/{score_id}/document` bereitstellen. Bestehende `/admin`- und Benutzerendpunkte bleiben für
  Magic-Link-Prinzipale geschlossen. Die gemeinsame Berechtigungslogik und bestehende PDF-Dateiauflösung
  einschließlich Peer-Nachladen wiederverwenden, ohne auf normale Benutzerrechte auszuweichen.
- [x] Die Stückoberfläche benötigt auch Instrumente, Gruppen und Metadaten: separate Share-Responses für
  freigegebene Inhalte und die dafür nötigen Filter definieren. Keine allgemeinen Verwaltungslisten,
  fremden Gruppen, Sammlungen oder sonstigen nicht benötigten Metadaten bereitstellen.
- [ ] Auch bei direkten IDs, Filterparametern und verschachtelten Antwortfeldern keine Informationen außerhalb
  der Freigaben ausgeben. Fehlende PDF-Dateien und Sync-/Storage-Fehler wie bisher explizit behandeln.
  **Teilstand:** `/magic-links/collections` gibt nur ausdrücklich freigegebene Sammlungen mit erlaubten Scores
  aus. Die vollständige Prüfung aller verschachtelten Antworten und Filter benötigt weitere Tests.
- [x] Pydantic-Request-/Response-Schemata und Fehlercodes definieren. Server berechnet 7 bzw. 14 Tage und einen
  Kalendermonat; für die Datumsauswahl Zukunft und die Grenze von 365 Tagen prüfen. Das gewählte Datum endet
  am Tagesende in der konfigurierten Hub-Zeitzone, standardmäßig UTC; die Oberfläche zeigt die Zeitzone
  ausdrücklich an. Maximal auswählbar ist das Datum 365 Kalendertage nach dem heutigen Datum in dieser
  Zeitzone. Umrechnung einschließlich Sommerzeit und den Grenzfall an Tag 365 in UI und API testen.

## 4. Zugriffserfassung

**Ziel:** nachvollziehen, welcher Link wann für welche Inhalte genutzt wurde, ohne jeden Listenabruf oder
PDF-Range-Request als eigenen Datensatz zu speichern. Dies ist keine vollständige
personenbezogene Audit-Spur.

- [x] Erfolgreiches Einlösen je Link und UTC-Tag als `redeem` erfassen.
- [ ] Erfolgreiche PDF-Öffnungsvorgänge als `score_document` je Link, Score-ID und UTC-Tag erfassen. Die
  Oberfläche erzeugt pro Öffnung eine zufällige Vorgangs-ID und übermittelt sie beim PDF-Abruf; Wiederholungen
  desselben Vorgangs verwenden dieselbe ID. Der Server zählt den Vorgang nach Abschluss des Sendens einer
  vollständigen PDF-Antwort; reine Teilanfragen, abgebrochene und fehlgeschlagene Übertragungen zählen nicht.
  Es gibt keinen gesonderten Bestätigungsendpunkt. Der serverseitig beobachtete Abschluss ist kein sicherer
  Nachweis, dass der Browser die gesamte Datei erhalten oder jemand die Noten gelesen hat.
  **Teilstand:** Die Erfassung wird als Background-Task an vollständige Nicht-Range-Antworten gehängt;
  das Verhalten bei Abbrüchen und parallelen Zugriffen ist noch nicht ausreichend abgesichert.
- [x] Ein direkter Share-Aufruf kann den Einlöseendpunkt umgehen; daher ist `redeem` kein vollständiger
  Nachweis aller Linknutzungen. Direkte PDF-Abrufe ohne Vorgangs-ID werden ebenfalls ausgeliefert; jeder
  vollständig gesendete Abruf wird ohne Deduplizierung gezählt. Mögliche Mehrfachzählungen in der Statistik
  kenntlich machen.
- [x] `magic_link_access`: `magic_link_id`, Ereignistyp, nullable `score_id`, UTC-Tag, `first_access_at`,
  `last_access_at`, `access_count` und internen `score_scope_key`. Atomarer Upsert pro Link/Ereignis/Score/Tag;
  `redeem` und `score_document` mit einem eindeutigen Schlüssel sichern, der `NULL` über den Bereichsschlüssel
  `0` abbildet.
  Der atomare Upsert unterstützt SQLite und PostgreSQL; parallele Zugriffe sind gezielt getestet.
- [ ] `magic_link_document_operations`: Vorgangs-IDs 24 Stunden zur Deduplizierung speichern und an Link und
  Score binden. Atomar nur beim ersten erfolgreich abgeschlossenen vollständigen Abruf erfassen und den
  Tageszähler erhöhen; parallele Wiederholungen desselben Vorgangs dürfen nicht doppelt zählen. Cleanup und
  Mengenbegrenzung für die temporären Zusatzdaten vorsehen. Nach 24 Stunden kann eine sehr späte Wiederholung
  erneut zählen.
  **Teilstand:** Persistenz, Ablauf und Unique-Constraint sind vorhanden; parallele Vorgänge, Score-Bindung,
  Mengenbegrenzung und tatsächliche Abbrüche müssen noch abgesichert und getestet werden.
- [x] Listen-, Metadaten-, Session-, fehlgeschlagene und verweigerte Requests nicht in dieser Tabelle erfassen;
  Missbrauchs-/Fehlerdiagnose getrennt und ohne Tokens behandeln. Reine PDF-/Range-Requests zählen nicht als
  vollständige Öffnung; dies in der Statistik kenntlich machen. Kein IP-, User-Agent-, Name- oder
  E-Mail-Duplikat speichern.
- [x] Die Protokollierung ist ausschließlich ein interner Schreibvorgang des Servers und verleiht dem
  Linkinhaber keine Schreibrechte. Kann ein PDF-Zugriff nicht protokolliert werden, das PDF dennoch ausliefern
  und den Protokollfehler deutlich über die Betriebsprotokollierung melden; die Zugriffserfassung ist dann
  unvollständig.
- [x] Aggregierte Einträge nach **90 Tagen** automatisch löschen, mit indexiertem Cleanup und
  dokumentierter Löschregel. Der Umfang ist damit zeitlich begrenzt, aber nicht absolut: Er wächst mit der Zahl
  unterschiedlicher Links und Scores pro Tag. Bei hohem Volumen Limits und Betriebskonfiguration prüfen.
- [ ] Verwaltungssicht: Ersteller sieht Zugriffsdaten eigener Links, Admins aller Links; falls die UI zunächst nur
  `last_used_at` zeigt, den Zugriff auf detaillierte Daten separat autorisieren. Bei Widerruf bleiben die
  Aggregationen bis zum Ablauf der Aufbewahrung erhalten; Löschen eines Links und seiner Daten ausdrücklich
  regeln.
  **Teilstand:** Autorisierter Access-Endpunkt und Anzeige für aktive Links sind vorhanden; die Anzeige
  widerrufener Links und die vollständige Löschregel sind noch offen.

## 5. Frontend und Teilen-Buttons

- [x] Gemeinsames dreistufiges Modal für Admins/Editoren: **1. Empfänger** (Name, E-Mail, Kommentar optional),
  **2. Gültigkeit** (1 Woche, 2 Wochen, 1 Monat, 1 Jahr, Datum), **3. Inhalt** (ganze Stücke, Sammlungen mit
  zugehöriger Stimmen-/Gruppenauswahl und Einzelnoten). Rückwärtsnavigation erhält Eingaben; Abschluss zeigt
  Freigabeübersicht und den kopierbaren Link.
  Aktive Links sind später erneut kopierbar; die Browser-Abnahme bleibt offen.
- [x] Teilen-Button neben einem Stück in der Stücktabelle: Modal mit einer Ganzstückfreigabe vorbelegen;
  Erstellen schreibt `magic_link_song`.
- [x] Teilen-Button neben einer Stimme eines Stücks: Modal mit genau dieser Score-ID vorbelegen; Erstellen
  schreibt `magic_link_song_instrument`.
- [x] Teilen-Button neben einer Sammlung: Modal mit der Sammlung vorbelegen und im Inhaltsdialog die Auswahl
  einzelner Stimmen/Instrumente, Instrumentengruppen oder „alle Instrumente“ anbieten; Erstellen schreibt
  `magic_link_collections` und die zugehörige Auswahl.
- [x] Schnellaktionen verwenden dasselbe Modal und dieselbe API wie die allgemeine Erstellung. Weitere
  Freigaben dürfen ergänzt werden, ohne versehentliche Kreuzprodukte; Änderung der Vorbelegung wird angezeigt.
  Stück, Stimme und Sammlung nutzen dasselbe Modal und dieselbe API.
- [x] Verwaltungsansicht mit aktiven Links, Kopieren, Bearbeiten, Zugriffsaggregationen und Widerruf; Editoren
  sehen eigene, Admins alle. Der Copy-Endpunkt rekonstruiert die URL aktiver Links trotz reiner Hash-Speicherung.
- [ ] Route `/magic` löst das Fragment ein und öffnet die normale Stückansicht im expliziten Share-Modus. Die
  vorhandene Ansicht und PDF-Öffnung auf Share-Endpunkte umstellen; PDFs mit dem tabbezogenen
  Authorization-Header abrufen und im Browser anzeigen, ohne Zugangsdaten in URLs zu setzen. Entstehende
  Blob-URLs bei Nichtgebrauch freigeben. Bearbeitungs- und Admin-Aktionen ausblenden. Zugriffsschutz bleibt
  serverseitig. Verständliche Zustände für leere Auswahl, Ablauf, Widerruf und nicht verfügbare PDFs anzeigen.
  **Teilstand:** Einlösung, eigene Share-Ansicht und PDF-Abruf sind vorhanden; `/magic` verwendet eine separate
  vereinfachte Stückansicht statt der normalen Stückoberfläche.
- [x] Im Share-Modus nur freigegebene Stücke und Stimmen sowie die dafür nötigen Metadaten und Filter anzeigen;
  die bisherigen Aufrufe für Benutzer- und Admin-Daten nicht voraussetzen.
- [ ] Layout und API-Client an getrennte Sitzungen anpassen; wenn kein Empfänger angegeben ist, neutrale
  Bezeichnung anzeigen. Barrierearme Bedienung des Modals und Kopierfunktion vorsehen.

## 6. Tests und Dokumentation

- [ ] Backend-Tests für alle drei Freigabearten, deren Kombination, mehrere Sammlungen mit unterschiedlichen
  Gruppen sowie „alle Instrumente“. Insbesondere mehrere Scores mit gleicher Stück-/Instrumentkombination und
  direkte PDF-IDs außerhalb der Freigabe testen. Keine unerwünschten Kreuzprodukte oder Metadatenlecks.
- [ ] Dynamische Erweiterung und Entzug durch Änderungen und Soft-Deletes an Sammlungen, Stücken, Gruppen,
  Instrumenten, Zuordnungen und Scores testen; alternative Freigaben müssen weiterhin wirksam bleiben.
  Änderungen auf einem getrennten Spoke vor und nach Synchronisation zum Hub einschließlich
  Sync-Verzögerungshinweis testen.
- [ ] Alle Ablaufvarianten, Monatsende, Datum/Zeitzone und 365-Tage-Grenze; optionale Empfängerfelder einzeln
  und zusammen leer; Token-Claims, Manipulation, fehlender DB-Eintrag, Widerruf, Deaktivierung des Erstellers
  sowie Entzug seiner Editor-/Admin-Rolle. Deaktivierung und Rollenentzug dürfen bestehende Links nicht widerrufen.
- [ ] Rollen für Erstellen, Liste und Widerruf; jeder Share-Endpunkt ohne Benutzerkonto mit gültigem Token,
  alle Schreib- und sonstigen Benutzer-/Admin-Endpunkte für Magic-Link-Tokens verweigert. Gleichzeitige normale
  Anmeldung, Share-Logout, Reload, Refresh und zwei gleichzeitig geöffnete Links im Browser einschließlich
  tabbezogenem PDF-Abruf und dupliziertem Tab testen. Einen ungültigen, abgelaufenen oder widerrufenen neuen
  Link in einem Tab mit bestehender Freigabe öffnen und prüfen, dass nur dessen alte Freigabe beendet wird.
- [ ] Zugriffserfassung: erfolgreiche Einlösung und vollständige PDF-Antworten, Abbruch, reine Range-Requests,
  Wiederholungen und parallele Aufrufe mit derselben Vorgangs-ID, Tageswechsel, 24-Stunden-Deduplizierung,
  direkte Abrufe ohne Vorgangs-ID, fehlgeschlagene Zugriffe, Protokollfehler und Cleanup testen. Keine Tokens
  oder unnötigen personenbezogenen Daten.
- [ ] Alembic-Upgrade auf leerer und bestehender Datenbank sowie Downgrade; lokale Tabellen erzeugen keine
  Outbox-Einträge. Snapshot-Restore auf Ersatzknoten mit übernommenem Schlüssel und öffentlicher Adresse,
  Erhalt der Daten und Gültigkeit von Links sowie Widerrufe und abweichenden Schlüssel testen.
  Backend-Testabdeckung gemäß `../agents/AGENTS.md` mindestens 80 %.
- [ ] Erstellen, Auflisten und Widerrufen vom Spoke über den Hub testen: Rollenprüfung am Hub, stabile
  Objektidentitäten bei unterschiedlichen lokalen IDs, abweichende Sync-Stände und nicht erreichbarer Hub.
  Nicht freigeschaltete oder deaktivierte Peers, manipulierte, abgelaufene, wiederverwendete und an einen
  anderen Hub gebundene Delegationen ablehnen. Bei ausstehendem oder fehlgeschlagenem Abgleich ablehnen;
  gleichzeitige Änderungen und getrennte weitere Knoten berücksichtigen. Erzeugte URLs müssen immer auf den
  öffentlichen Hub zeigen und dort einlösbar sein.
- [ ] Frontend-Tests für alle drei Schnellaktionen, Vorbelegung und Auswahl je Sammlung, Modalvalidierung,
  leere Empfängerangaben, Einlösung und Lesemodus. Integration/End-to-End für Anzeige und PDF-Abruf vorsehen.
- [ ] `docs/API.md` und `docs/ROLES.md` um Rollen, Endpunkte, Freigabelogik und Fehler ergänzen;
  Sync-Dokumentation und README um Ersatzknoten, Schlüsselrotation, Snapshot-Schutz, Linkweitergabe und
  Aufbewahrung ergänzen.

## Umsetzungsreihenfolge

1. Hub-Ersatz-Restore und Tests für Schlüssel, Widerrufe und die bisherige öffentliche Adresse ergänzen.
2. Verbleibende Sicherheits- und Korrektheitsfragen, PDF-Abbrüche und weitere parallele Zugriffsfälle testen.
3. Share-Oberfläche vervollständigen sowie Browser-/E2E-Abnahme ergänzen.
4. Delegation bei Bedarf für andere Datenbanken als SQLite unterstützen und die gesamte Checkliste abnehmen.
