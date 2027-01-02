# Plan: PDF-Einzelseiten erkennen und auf A4 ausgeben

## Ziel und Ausgangslage

Beim Import sollen aus Noten-PDFs einzelne, lesbare Seiten entstehen. Jede gespeicherte Stimm-PDF enthält pro
erkannter Notenseite eine PDF-Seite im A4-Format. Das gilt auch für A3-Doppelseiten, andere Papierformate und
gemischte Dokumente. Die Erkennung darf eine einzelne Querformatseite nicht allein wegen ihrer Größe oder
Ausrichtung automatisch halbieren.

Vor der Umsetzung las der Import in `backend/routers/admin.py` PDF-Lesezeichen als Kapitel, schlug Stimmen vor
und übernahm die zugehörigen Quellseiten mit `pypdf` unverändert. Beide Vorschau-/Commit-Flows für bestehende
und neue Stücke verwendeten `_create_scores_from_chapters`; der direkte Endpunkt `/scores/upload` hatte einen
eigenen Pfad. Die Vorschau zeigte nur den oberen Bereich der ersten physischen Seite eines Kapitels. Das Original
wurde im Vorschau-/Commit-Flow separat archiviert.

## Umsetzungsstand

Die Importdialoge bieten inzwischen eine Seitenvorschau mit manueller Trennung links/rechts oder oben/unten,
Schnittposition, Reihenfolge und Kapitelzuordnung. Beide Commit-Flows und der direkte Upload erzeugen A4-Seiten;
der direkte Upload verweist bei mehrdeutigen Formaten auf die Vorschau. Die Erkennung ist bewusst nur ein
Vorschlag und muss bestätigt werden. Bestehende Upload-Sitzungen aus älteren Versionen müssen erneut angelegt werden.

Die heuristische Erkennung untersucht bei gerenderten Seiten mit mindestens 1,15:1 Seitenverhältnis den Bereich
von 40 bis 60 Prozent der Breite. Mindestens eine Seite muss dunkle Bildpunkte enthalten; die andere darf leer sein,
wenn ein schmaler Mittelstreifen weitgehend frei ist. Oben/unten wird nur bei Seiten ab 1000 PDF-Punkten Höhe
vorgeschlagen.
Die Werte sind bislang anhand synthetischer Beispiele, nicht repräsentativer Noten und Scans, geprüft; eine
manuelle Abnahme mit solchen Beispielen und Druck auf A4 steht noch aus. Verschlüsselte PDFs werden
abgelehnt; sichtbare Annotationen werden fest in den Seiteninhalt übernommen (ohne Darstellung: Ablehnung).
Die Tests ersetzen keine interaktive Prüfung der Dialoge.

## 1. Seitenmodell und Erkennung

- [ ] Eine gemeinsame Backend-Komponente für Analyse und PDF-Erzeugung einführen. Eine logische Seite beschreibt
  Quellseitenindex, sichtbaren Ausschnitt, Ausrichtung und Position in der Ausgabereihenfolge. Die Abbildung von
  Quellseite auf eine oder mehrere logische Seiten explizit erhalten.
- [ ] Pro Quellseite sichtbare Seitengrenzen und Rotation berücksichtigen (`CropBox`, `MediaBox`, `/Rotate`,
  gegebenenfalls `/UserUnit`); unterschiedliche Seitenformate innerhalb einer Datei unterstützen.
- [ ] A4-Einzelseiten, naheliegende Doppelseiten und andere Formate anhand von Proportionen und Inhalt analysieren.
  Für Doppelseiten zusätzlich Hinweise wie eine freie Mittellinie und getrennte Inhaltsbereiche heranziehen.
  Schwellwerte mit repräsentativen Noten und Scans festlegen und dokumentieren; Formatmaße allein sind kein Beweis.
- [ ] Unsichere Fälle als solche kennzeichnen statt stillschweigend zu schneiden. Leerseiten erhalten; Anschnitt,
  Bundsteg, unsymmetrische Ränder und Seiten ohne erkennbare Trennlinie berücksichtigen.
- [ ] Eine Korrektur pro Seite vorsehen: eine Seite belassen oder in zwei Seiten teilen, Trennposition ändern und
  Reihenfolge festlegen. Standard für sicher erkannte Doppelseiten ist links vor rechts; ausgeschossene
  Druckbögen und mehrdeutige Reihenfolgen benötigen eine explizite Korrektur.

## 2. A4-PDF erzeugen

- [ ] Jede bestätigte logische Seite unabhängig aus der Quellseite ausschneiden und proportional auf eine
  A4-Seite übertragen: 210 × 297 mm beziehungsweise 595,28 × 841,89 PDF-Punkte, bei Querformat vertauscht.
  Orientierung passend zur logischen Seite wählen, zentrieren, nicht verzerren und keinen Inhalt außerhalb des
  gewählten Ausschnitts abschneiden.
- [ ] Möglichst Vektoren, Text und eingebettete Bilder erhalten statt das Ergebnis standardmäßig zu rasterisieren.
  Mit `pypdf` umsetzen und an gerenderten Ergebnissen überprüfen; eine zusätzliche Bibliothek nur bei nachgewiesenem
  Bedarf und unter Berücksichtigung des Desktop-Builds einführen.
- [ ] Jede Ausgabe unabhängig erzeugen, damit das Zuschneiden einer Hälfte die andere oder die Originalseite nicht
  verändert. Seitenboxen, Transformationen und Rotation im Ergebnis konsistent setzen. Ungültige, verschlüsselte
  oder nicht verarbeitbare PDFs mit verständlicher Fehlermeldung ablehnen.
- [ ] Bei ausgeschlossenen Kapiteln nur die bestätigten Seiten der ausgewählten Stimmen ausgeben. Das Original
  unverändert archivieren; Hash und Sync-Blob aus der tatsächlich gespeicherten Stimm-PDF erzeugen.

## 3. Kapitel, Vorschau und Importvertrag

- [ ] Die Kapitelgrenzen aus Lesezeichen zunächst auf physische Quellseiten beziehen und anschließend in Bereiche
  logischer Seiten übersetzen. Wenn mehrere Kapitel auf derselben Quellseite beginnen oder ein Lesezeichen keine
  eindeutige Hälfte bezeichnet, Zuordnung zur Stimme explizit prüfen und korrigieren lassen statt Seiten
  stillschweigend zu verlieren. Quellseiten vor dem ersten Lesezeichen ebenfalls sichtbar und zuordenbar machen.
- [ ] Die Analyse vor der Stimmenzuordnung ausführen und Vorschau-API sowie `backend/schemas.py` um Quell- und
  Ausgabeseitenzahl, erkannte Ausschnitte, Reihenfolge, Warnungen und Korrekturmöglichkeiten erweitern.
  Bestehende Kapitel- und Stimmenvorschläge weiterhin unterstützen.
- [ ] In `frontend/src/routes/songs/+page.svelte` und
  `frontend/src/lib/components/NewSongFromPdfModal.svelte` eine zugängliche Vorschau der **gesamten logischen
  Seiten** ergänzen, nicht nur der oberen Kapitelbereiche. Trennung, Reihenfolge und betroffene Stimmen zeigen;
  unsichere Entscheidungen müssen vor dem Commit bestätigt oder korrigiert werden. Änderungen müssen die
  Vorschau und Kapitelzuordnung aktualisieren.
- [ ] Den bestätigten Seitenplan zusammen mit dem Upload-Token übertragen und serverseitig gegen die zugehörige
  Quelldatei validieren: Seitenindizes, Boxen, Reihenfolge, Kapitelzuordnung und vollständige Abdeckung. Vorschau
  und Commit müssen denselben bestätigten Plan verwenden; keine ungeprüften Dateipfade oder Koordinaten übernehmen.
  Bestehende API-Clients und während eines Deployments angelegte Upload-Sessions berücksichtigen.
- [ ] Beide Vorschau-/Commit-Endpunkte und den direkten Endpunkt `/scores/upload` auf die gemeinsame Verarbeitung
  führen. Für den direkten Endpunkt ohne interaktive Korrektur unsichere Fälle mit einer aussagekräftigen
  Fehlermeldung und Verweis auf den Vorschau-Flow ablehnen, nicht automatisch raten. API-Kompatibilität und
  Berechtigungen erhalten.
- [ ] Bei Fehlern keine unvollständigen Scores, Sync-Blobs oder temporären Dateien als erfolgreichen Import
  zurücklassen. Bestehende Dateien und archivierte Originale nicht verändern.

## 4. Tests und Abnahme

- [ ] Backend-Tests mit synthetischen PDFs und sichtbaren Markierungen für A4-Hoch- und Querformat, A3-Doppelseiten
  links/rechts, A3-Einzelseite, andere Formate, gemischte Größen, Rotation, abweichende Seitenboxen, Leerseiten,
  Scans und unklare Mittellinien ergänzen. Auch ungleiche Ränder und manuell korrigierte Schnittpositionen testen.
- [ ] Pro Ausgabe-PDF Seitenzahl, Reihenfolge, A4-Seitenmaße und Orientierung prüfen; gerenderte Seiten zusätzlich
  auf fehlende, vertauschte oder abgeschnittene Markierungen und korrekte Skalierung prüfen. Für A3-Doppelseiten
  müssen zwei getrennte A4-Seiten entstehen; eine echte Querformat-Einzelseite bleibt ungeteilt.
- [ ] Kapitelgrenzen, mehrere Lesezeichen auf einer Quellseite, Seiten vor dem ersten Lesezeichen, ausgeschlossene
  Kapitel und manuelle Reihenfolgeänderungen testen. Beide Commit-Flows und den direkten Endpunkt abdecken,
  einschließlich Fehlerfällen, Originalarchivierung, Dateihash und Sync.
- [ ] UI-Verhalten für Vorschau, Korrektur, Bestätigung unsicherer Seiten, Stimmenzuordnung und Fehlermeldungen
  prüfen. Repräsentative echte Noten- und Scanbeispiele manuell auf Lesbarkeit, Vollständigkeit und Druck auf A4
  kontrollieren.

## Abgrenzung und Entscheidungen vor Umsetzung

Der Plan betrifft neu importierte PDFs; bestehende gespeicherte Stimmen werden nicht automatisch verändert.
Eine spätere Nachbearbeitung benötigt einen eigenen, ausdrücklich bestätigten Migrations- oder Reimport-Flow.
Automatische Erkennung kann insbesondere bei ausgeschossenen Druckbögen die musikalische Reihenfolge nicht
zuverlässig bestimmen; die manuelle Korrektur ist deshalb Teil des Features. Das genaue Bedienkonzept für viele
Seiten und der Umgang mit nicht eindeutig zuordenbaren Lesezeichen sind vor der Umsetzung mit den Nutzenden
abzustimmen.
