# KFZ-Nachweis

Weboberfläche für Fahrzeuge, Kunden und Arbeitsnachweise (was wurde wann an welchem Fahrzeug gemacht).
Flask + SQLite, läuft in Docker.

## Starten (Server / Ubuntu / Proxmox-VM mit Docker)

```
cd kfz-nachweis
docker compose up -d --build
```

Dann im Browser: `http://<server-ip>:8080`

Die Datenbank liegt in `./daten/kfz.db`. **Backup = diese Datei kopieren.**

## Ohne Docker (zum Ausprobieren)

```
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
KFZ_DB=./daten/kfz.db python3 app.py
```

## Passwortschutz

Benutzername und Passwort stehen in der Datei `.env` neben der `docker-compose.yml` (Vorlage: `.env.beispiel`):

```
APP_USER='werkstatt'
APP_PASSWORD='ein-langes-passwort'
```

Die Werte in einfache Anführungszeichen setzen (dann sind `$`, `#`, Leerzeichen und Umlaute erlaubt). Danach
`sudo docker compose up -d`. Die `.env` ist nicht in der ZIP und wird bei Updates nicht überschrieben.
Kontrolle: `sudo docker exec kfz-nachweis printenv APP_USER` muss den Benutzernamen zeigen.

- Die Anmeldung läuft über eine normale Anmeldeseite (Passwortmanager wie Bitwarden füllen sie aus). „Abmelden“ steht oben rechts;
  angemeldet bleibt man 30 Tage. Der Etiketten-Abholer meldet sich weiter per Basic-Anmeldung (`--user`/`--passwort`).
- Ohne Passwort ist die Seite im Heimnetz offen. Kommt eine Anfrage über einen Proxy (Header `X-Forwarded-For`,
  also aus dem Internet) und es ist kein Passwort gesetzt, antwortet die App mit 403 und lässt niemanden hinein.
- Nach 8 falschen Anmeldungen von derselben Adresse gibt es 5 Minuten Pause.
- Der Etiketten-Abholer braucht dann die Zugangsdaten (`--user` / `--passwort`, siehe Abschnitt Drucker in anderem Netz).

## Paperless-ngx (Lieferschein-Scans automatisch ablegen)

Beim Import eines Lieferscheins wird das Original-PDF aufbewahrt (`./daten/lieferscheine/`, Knopf „Scan öffnen“ in der
Lieferscheinliste) und – wenn Paperless eingerichtet ist – gleich in Paperless-ngx abgelegt (Titel „Lieferschein <Nr> <Lieferant>“,
Datum = Lieferscheindatum, Schlagwort „Lieferschein“, Korrespondent nur wenn es ihn dort schon mit gleichem Namen gibt).
Einrichtung in der `.env` (neben der `docker-compose.yml`):

```
PAPERLESS_URL='http://PAPERLESS-IP:8000'
PAPERLESS_TOKEN='dein-token'
```

Token: in Paperless oben rechts auf den Benutzernamen > „Mein Profil“ > API-Token. Danach `sudo docker compose up -d`.
In der Lieferscheinliste prüft „Paperless testen“ die Verbindung; „Erneut an Paperless“ schickt einen Scan nochmal, falls es
einmal nicht geklappt hat. Optional: `PAPERLESS_TAGS` (mehrere mit Komma), `PAPERLESS_AUTO=0` (nicht automatisch, nur per Knopf),
`PAPERLESS_VERIFY_TLS=0` (bei selbst signiertem Zertifikat).

## Dokumente

Ersatzteillisten, Bedienungsanleitungen, Wartungspläne usw. hinterlegst du unter **Dokumente** im Menü oder direkt in der
Fahrzeugmaske (Abschnitt „Dokumente“). Ein Dokument gehört zu einem Fahrzeug oder ist „allgemein“; bei Fahrzeugen gleichen Modells
werden die Unterlagen der anderen Fahrzeuge mit angezeigt. Erlaubt: PDF, Bilder, Word, Excel, OpenOffice, TXT, CSV, ZIP (bis 200 MB).
Die Dateien liegen in `./daten/dokumente/` – das Backup von `./daten` enthält sie. Wird ein Fahrzeug gelöscht, bleiben seine
Dokumente als „allgemein“ erhalten. Größere Uploads über den Nginx Proxy Manager: im Proxy Host unter „Advanced“
`client_max_body_size 200m;` eintragen.

## Bereiche

- **Fahrzeuge** – Liste nach Kategorie gruppiert, Suche, Buchstabenleiste; Maske mit allen Feldern,
  „FIN auswerten“, HU +1/+2 Jahre, Alter, PS↔KW, Historie der Nachweise
- **Termine** – Monatsübersicht (HU, Sicherheitsprüfung SP und §57b), blättern mit ‹ ›,
  darunter „Überfällig“; Kategorie „Schrott/Verkauft“ wird ausgeblendet (in `app.py` → `INAKTIV`).
  **Keine HU (TÜV):** ganze Kategorien (z. B. Stampfer) über „Kategorien ohne HU“ abwählen,
  einzelne Fahrzeuge über den Haken „Keine HU (TÜV) erforderlich“ in der Fahrzeugmaske.
  SP und §57b pflegst du in der Fahrzeugmaske unter „weitere Termine“, die HU direkt darüber.
- **Excel-Import** – unten auf der Fahrzeugseite: `Fahrzeuge.xlsx` aus KFZ-Faktura hochladen
  (Kategorie, HU, Termine werden übernommen; das Datum 01.01.2000 gilt als „leer“)
- **Kunden** – Kundenstamm; wird in Fahrzeug (Halter) und Nachweis verwendet
- **Nachweise** – Arbeiten mit Positionen (Preise optional), Druckansicht / PDF über den Browser;
  der km-Stand wird am Fahrzeug nachgeführt, wenn er höher ist
- **Rechnungs-PDF importieren** – auf der Nachweise-Seite: PDF-Rechnungen aus KFZ-Faktura (mehrere gleichzeitig)
  werden zu Nachweisen mit Positionen; Zuordnung über Kennzeichen/FIN und Kunde, doppelte Rechnungsnummern werden übersprungen
- **Artikel** – eigene Artikelliste (Excel-Import aus KFZ-Faktura, jederzeit erweiterbar); fehlertolerante Suche
  (Tippfehler, Umlaute, „luft filter“ = „Luftfilter“). Im Nachweis erscheinen beim Tippen in „Bezeichnung“
  passende Artikel zur Auswahl, der VK-Preis wird übernommen.
- **Wartungs-Etikett** – im Nachweis Haken „Wartungs-Etikett drucken“ (bei Auftragsart Kundendienst/Wartung automatisch gesetzt)
  oder Knopf „Etikett drucken“; Layout wie dein Wartungsetikett (Datum, Stand in km oder h, Kästchen für Filter/Öle, nächste Wartung).
  Die Kästchen werden aus den Positionen erkannt (z. B. „Luftfilter“, „Motoren Öl“, „Kraftstoff Filter“ = Dieselfilter).
  Sendet ZPL direkt an den Zebra (`ZEBRA_HOST` in docker-compose.yml, Port 9100). Feinabstimmung per Umgebungsvariablen:
  `ETIKETT_LAENGE_MM` (45.16), `ETIKETT_VERSATZ_RECHTS_MM` (2.5), `ETIKETT_VERSATZ_UNTEN_MM` (0), `ETIKETT_VORSCHUB_MM` (-2),
  `ETIKETT_DREHUNG` (R oder B).
  Ist der Drucker nicht erreichbar (z. B. unterwegs), wird das Etikett vorgemerkt (Menü „Etiketten“) und automatisch gedruckt,
  sobald der Drucker wieder erreichbar ist. `ETIKETT_AUTODRUCK: "0"` schaltet das automatische Nachdrucken ab.
  „Nächste Wartung“: entweder Monat/Jahr oder „nach … Std./km“ (z. B. nach 500 h → auf dem Etikett steht der Zählerstand, bei dem die nächste Wartung fällig ist).
- **Lieferscheine** – PDF-Lieferscheine (auch Scans mit Texterkennung) unter Artikel → „Lieferschein importieren“: Du prüfst die erkannten
  Positionen, neue Artikel kommen in die Artikelliste (Einkaufspreis), bei vorhandenen Artikelnummern wird der Einkaufspreis aktualisiert.
  Im Nachweis zeigt „Lieferschein → Positionen auswählen“ die noch offenen Positionen: Haken setzen, bei mehreren Stück die Menge verkleinern, „Ausgewählte einfügen“ (Preis = Einkaufspreis laut Lieferschein). Der Rest bleibt für andere Fahrzeuge/Nachweise offen – ideal, wenn ein Lieferschein mehrere Maschinen betrifft. Unter Lieferscheine siehst du je Position, wo sie verwendet wurde.

## Fahrzeugschein
Im Fahrzeug (ganz unten, Abschnitt „Fahrzeugschein“) kannst du die Zulassungsbescheinigung Teil I als PDF oder Foto/Scan hochladen (mehrere Dateien möglich). Die Dateien liegen im Ordner `daten/scheine/` (im Backup enthalten). „Daten auslesen“ erkennt (bei Scans der Zulassungsbescheinigung Teil I feldweise) FIN, HSN, Marke, Modell, Erstzulassung, Hubraum, kW und Kraftstoff; unsichere Werte werden markiert; du prüfst die Werte und übernimmst sie in die Maske. Für Fotos wird Tesseract im Container verwendet (wird beim Bauen mit installiert).

## Klimaservice-Etikett
Im Nachweis gibt es neben dem Wartungs-Etikett den Bereich „Klimaservice-Etikett“: Füllmenge (g) und nächster Service (Vorschlag: in 2 Jahren) eintragen; Datum und Stand (km/h) kommen aus dem Nachweis. „Klima-Vorschau“ zeigt das Etikett, „beim Speichern drucken“ (wird bei Klima-Positionen von selbst vorgeschlagen) bzw. „Klima-Etikett drucken“ schickt es an den Zebra. Es läuft durch dieselbe Druckwarteschlange wie das Wartungs-Etikett (siehe „Etiketten“) und nutzt dieselben Druckeinstellungen. Das ZPL ist identisch mit dem bisherigen Generator `klimaservice-etikett.html`.

## Rechnungs-Import: Zuordnung zum Fahrzeug
Eine Rechnung wird zuerst über die FIN einem Fahrzeug zugeordnet, sonst über das Kennzeichen. Teilen sich mehrere Fahrzeuge dasselbe „Kennzeichen“ (z. B. einen Fahrer-Namen bei Baumaschinen), entscheiden Marke und Modell aus der Rechnung; ist auch das nicht eindeutig, steht im Import-Ergebnis ein Hinweis. Falsch zugeordnete Nachweise lassen sich in der Nachweis-Liste über die Haken sammelweise einem anderen Fahrzeug zuordnen.

## Drucker in einem anderen Netz (Meldung „Drucker … nicht erreichbar (timed out)“)
Der Server (NAS) erreicht den Zebra nur, wenn beide im selben Netz (oder per VPN/Routing verbunden) sind. Steht der NAS z. B. in 192.168.1.x und der Drucker in 192.168.2.x, läuft die Verbindung in ein Timeout. Die Etiketten bleiben dann unter „Etiketten“ vorgemerkt und gehen nicht verloren.

Lösung ohne Netzwerk-Umbau: Der Rechner neben dem Drucker (Ubuntu) **holt** die Etiketten vom Server ab:
1. In `docker-compose.yml`: `ZEBRA_HOST` leer lassen (`ZEBRA_HOST: ""`), `ETIKETT_ABHOLER: "1"` eintragen, dann `sudo docker compose up -d`.
2. Die Datei `etikett-abholer.py` auf den Ubuntu-Rechner kopieren und starten:
   `python3 etikett-abholer.py --server http://NAS-IP:8080 --zebra ZEBRA-IP`
   (oder statt `--zebra` die CUPS-Raw-Queue: `--cups ZD621`; mit Passwortschutz zusätzlich `--user NAME --passwort PASSWORT`)
3. Zum Dauerbetrieb als Dienst: Datei `~/.config/systemd/user/etikett-abholer.service` mit
   ```
   [Unit]
   Description=Etiketten abholen
   After=network-online.target
   [Service]
   ExecStart=/usr/bin/python3 %h/etikett-abholer/etikett-abholer.py --server http://NAS-IP:8080 --zebra ZEBRA-IP
   Restart=always
   [Install]
   WantedBy=default.target
   ```
   anlegen und `systemctl --user enable --now etikett-abholer` ausführen.
Der Ubuntu-Rechner muss dazu nur den Server erreichen können (nicht umgekehrt).

## Lieferschein scannen (Brother MFC-L3710CW) und fotografieren

**Kamera (Handy/Tablet):** Lieferschein importieren → „📷 Seite fotografieren“ (mehrere Seiten nacheinander) → Weiter.
Die Fotos werden zu einem PDF, per Texterkennung gelesen und – wie jeder Import – in Paperless abgelegt.

**Scanner in der Firma:** Der Server zuhause erreicht den Scanner nicht, deshalb holt `scan-abholer.py` auf dem Firmen-PC
(wie der Etiketten-Abholer) die Aufträge ab. Ablauf: „🖨️ Jetzt scannen“ im Lieferschein-Import → der Firmen-PC scannt →
PDF kommt automatisch in den Import.

1. Auf dem Firmen-PC: `sudo apt install python3-pypdf python3-pil` und `scan-abholer.py` dorthin kopieren.
2. Scanner-IP herausfinden (Display des Geräts oder Router) und testen:
   `python3 scan-abholer.py --scanner IP --test` → erzeugt `test-scan.pdf`.
   Klappt eSCL nicht, geht auch SANE: `sudo apt install sane-utils`, Brother-Treiber (brscan4/brscan5), `scanimage -L`,
   dann `--methode sane --sane "GERÄTENAME"`.
3. Dauerbetrieb: `python3 scan-abholer.py --server http://NAS-IP:8080 --scanner IP [--user NAME --passwort PW]`
   (als systemd-Dienst wie der Etiketten-Abholer, z. B. `scan-abholer.service`).
Papier im Einzug → Einzug (mehrere Seiten), sonst Glas.

## Aufträge
Unter „Aufträge“ trägst du Arbeiten ein, die noch zu tun sind (Fahrzeug, Kunde, optional Fälligkeit, geplante Arbeiten/Teile, Notiz).
Ist die Arbeit erledigt, öffnet „Als Nachweis fortführen“ einen Nachweis mit allen Angaben vorausgefüllt; nach dem Speichern gilt der Auftrag als
erledigt und verweist auf den Nachweis. Am Fahrzeug gibt es dafür „+ Auftrag für dieses Fahrzeug“. Offene Aufträge werden am Menüpunkt gezählt.

## KI-Fallback für unbekannte Lieferscheine
Für Lieferanten, deren Aufbau die App noch nicht kennt, kann Claude die Seite lesen. Dafür in der `.env` einen API-Schlüssel eintragen
(`ANTHROPIC_API_KEY='…'`, erstellt unter console.anthropic.com – getrennt vom Claude-Abo, abgerechnet wird pro Nutzung), danach `docker compose up -d`.
Ablauf: Erst lesen die festen Regeln; finden sie keine Positionen, schickt die App die Seite(n) an die Anthropic-API und zeigt das Ergebnis
mit dem Hinweis „von der KI gelesen“ an. Mit `KI_IMMER='1'` liest die KI jeden Lieferschein. Ohne Schlüssel bleibt alles wie bisher.
Beachten: Dabei verlässt die Lieferschein-Seite den eigenen Server Richtung Anthropic. Ergebnisse immer kurz prüfen.


## Externer Service – Nachweis zur Maschine scannen

Wenn ein Service von einer Fremdfirma gemacht wurde: am Fahrzeug / an der Maschine unter **Dokumente** auf
**„Externen Service erfassen / Nachweis einscannen“** klicken. Datum, Firma und was gemacht wurde eintragen, dann den Nachweis

* mit **🖨️ Jetzt scannen** vom Firmen-Scanner holen (Papier in den Einzug; braucht den laufenden `scan-abholer`, wie beim Lieferschein-Scan),
* mit **📷 Seite fotografieren** am Handy/Tablet aufnehmen oder
* als Datei (PDF, Bild …) auswählen.

Mehrere Seiten (Scan und Fotos gemischt) werden zu **einem PDF**. Gespeichert wird es als Dokument der Art
„Service-Nachweis (extern)“ mit dem Titel „Externer Service TT.MM.JJJJ – Firma – Was“ und ist auch unter „Dokumente“ im Menü zu finden.

## Filterlager

Menü **Filterlager**. Mit **📷 Filter fotografieren** (am Handy/Tablet öffnet das die Kamera) wird jeder Filter
aufgenommen. Die Beschriftung wird per Texterkennung gelesen (Tesseract, offline, kostenlos): Nummer, Hersteller und
Filterart werden vorgeschlagen, du prüfst kurz, gibst Anzahl und Lagerort an und tippst auf **Speichern & nächster Filter**.
Ist die Nummer schon im Lager, wird nur der Bestand erhöht. Kennt die Artikelliste die Nummer, wird die Bezeichnung übernommen.

Die Liste zeigt je Filter Foto, Bestand (mit − / + zum Ausbuchen), Lagerort und **wann er zuletzt in einem Nachweis verwendet wurde**.
„Nie gebraucht“ bedeutet: die Nummer kommt in keiner Position eines Nachweises vor; „lange nicht“ richtet sich nach der gewählten
Monatszahl (Standard 12). Mit dem Filter „nie oder lange nicht gebraucht“ siehst du, was aussortiert werden kann.
Auf der Detailseite stehen die Nachweise und Maschinen, bei denen der Filter verbaut wurde.
Fotos liegen in `daten/filterfotos/`.

Neu fotografierte Filter werden automatisch auch in der **Artikelliste** angelegt (Warengruppe „Filter“, Einheit Stk), damit sie
bei Nachweisen und Aufträgen per Suche gefunden werden. Für bereits erfasste Filter gibt es auf der Lagerseite den Knopf
**„Alle Filter in die Artikel übernehmen“** (vorhandene Artikel werden nur ergänzt, nichts überschrieben).

## App-Symbol

Die Seite bringt ein eigenes Symbol mit (Zahnrad mit Haken, `static/icon-*.png`, `favicon.ico`, `manifest.webmanifest`).
Browser-Tab, „Zum Startbildschirm hinzufügen“ und „App installieren“ nutzen es. Eine schon vorhandene Verknüpfung am Handy
zeigt weiter das alte Bild: einmal löschen und neu hinzufügen.

### Filter aus den Artikeln entfernen (vor dem Übernehmen aus dem Filterlager)

Artikel → **Filter aufräumen**: zeigt alle Artikel, in deren Warengruppe oder Bezeichnung „filter“ steht, alle vorausgewählt.
Haken entfernen, was bleiben soll, dann **Ausgewählte löschen**. Vorher wird die komplette Datenbank als
`daten/sicherung_vor_filter_loeschen_<Datum>.db` gesichert (zurückspielen = diese Datei als `kfz.db` einsetzen, Container gestoppt).
Nachweise und Lieferscheine bleiben unberührt. Reihenfolge: erst aufräumen, dann im Filterlager „Alle Filter in die Artikel übernehmen“.

**Gleiche Nummer, andere Schreibweise:** Beim Speichern und beim Übernehmen in die Artikel gelten Nummern als gleich, wenn sie sich nur in
Leerzeichen/Strichen, einem Herstellerzusatz davor („MANN W 712/52“) oder einem angehängten x/y/z („HU 945/2 x“) unterscheiden.
„W 712/5“ und „W 712/52“ bleiben verschieden. Bereits vorhandene Doppelte im Lager: Filterlager → **Doppelte zusammenführen**
(Vorschau, Bestände werden addiert). Doppelte in den Artikeln: Artikel → **Filter aufräumen**, danach im Filterlager erneut „Alle Filter in die Artikel übernehmen“.

## 3D-Modelle bei Artikeln

Jeder Artikel kann ein 3D-Modell bekommen (Artikel öffnen > Abschnitt „3D-Modell“ > Datei hochladen). Erfasst wird mit iPad/iPhone,
z. B. mit Scaniverse, Polycam oder KIRI Engine im Objekt-/Fotogrammetrie-Modus; exportieren als **GLB** (optional zusätzlich **USDZ**
für eine bessere AR-Ansicht auf Apple-Geräten). Die Ansicht ist drehbar/zoombar, auf iPad/iPhone gibt es „In AR ansehen“.
In der Artikelliste zeigt 🧊, dass ein Modell da ist; im Filterlager erscheint das Modell des Artikels mit gleicher Nummer.
Die Dateien liegen in `./daten/modelle/` (gehören also mit zum Backup), max. 100 MB je Datei. Der Viewer (`static/model-viewer.min.js`,
Google model-viewer 4.4, BSD-Lizenz) liegt lokal bei – es wird nichts aus dem Internet nachgeladen.

## UVV-Prüfung (Prüfliste am Handy)
Menü **UVV** oder in der Fahrzeugmaske Abschnitt „UVV-Prüfungen“ → „📋 UVV-Prüfung durchführen“. Die Prüfliste (Bagger/Minibagger,
angelehnt an die BG BAU Prüfhinweise) ist fürs Handy gemacht: je Punkt „i. O. / Mangel / entfällt“, bei einem Mangel Text und Foto,
„Rest i. O.“ setzt alle offenen Punkte auf in Ordnung. Der Abschnitt „Hebezeugeinsatz“ erscheint nur mit dem Haken „als Hebezeug eingesetzt“.
Unterschrift von Prüfer und Betreiber mit dem Finger. Ein halb ausgefülltes Formular merkt sich der Browser (Entwurf).
Beim Speichern entsteht das **Prüfprotokoll** (Drucken / als PDF speichern) und automatisch ein Nachweis „UVV-Prüfung“ in der Historie
der Maschine (Betriebsstunden werden übernommen). Fotos liegen in `./daten/uvv/` (im Backup enthalten).
**Prüflisten je Geräteart:** Bagger/Minibagger, Radlader, Walze, Straßenbaumaschine, Stampfer/Rüttelplatte, Motorsäge,
Motorflex, Fugenschneider, handgeführtes Gerät (Laubbläser, Hammer, Kleingerät), Kompressor, Stromerzeuger, Pumpe/Vakuumpumpe,
Kanalbaulaser, Anbaugerät, Fahrzeug (PKW/LKW/Bus, DGUV V70) und Anhänger/Tieflader. Die passende Liste wird aus der Kategorie der
Maschine gewählt (danach: wie bei der letzten Prüfung) und lässt sich oben in der Prüfung umstellen. Bei Geräten mit
verschiedenen Antrieben wählst du den Antrieb (Verbrenner, Elektro, Akku, Druckluft, Hydraulik) – es erscheinen nur die passenden Punkte.
Die Prüfpunkte und die Zuordnung Kategorie → Prüfliste (`KATEGORIEN`) stehen in `uvv.py` und lassen sich dort ergänzen (Schlüssel nicht umbenennen).

## Verbindung zur Aufgaben-App

Die Aufgaben-App (eigener Container) legt über diese Schnittstellen Aufträge an. **Bitte bei Änderungen erhalten**, sonst findet die Aufgaben-App keine Fahrzeuge mehr:

- `GET /api/fahrzeuge` – Fahrzeugliste für die Auswahl in der Aufgabe
- `POST /api/auftrag-import` – Auftrag anlegen/aktualisieren (JSON, Schlüssel `ext_id`)
- `POST /api/auftrag/<id>/dokument?name=…&art=…` – Datei als Dokument am Auftrag ablegen

Dazu gehören die Spalten `auftraege.ext_id`, `auftraege.quelle`, `dokumente.auftrag_id` und der Kasten „Aus der Aufgaben-App“ in `templates/auftrag_form.html`. Anmeldung per Basic-Auth (APP_USER/APP_PASSWORD).

### Aufträge → Aufgaben-App (Gegenrichtung)

Wird hier ein Auftrag angelegt oder geändert (oder erledigt/wieder geöffnet), meldet KFZ-Nachweis ihn an die Aufgaben-App (`POST <AUFGABEN_URL>/api/kfz/eingang`, Header `X-Token`).
Dort entsteht/aktualisiert sich eine Aufgabe (Titel, Fälligkeit, Fahrzeug, Notiz mit Positionen). Nötig: `AUFGABEN_URL` und `AUFGABEN_TOKEN` in der `.env`; in der Aufgaben-App derselbe Wert als `KFZ_TOKEN`.
Ist die Aufgaben-App gerade aus, wird es automatisch nachgeholt. Aufträge, die selbst aus der Aufgaben-App stammen (`ext_id` beginnt mit `aufgabe-`), werden nicht zurückgemeldet. **Bitte bei Änderungen erhalten.**

## Letzter Kundendienst

Am Fahrzeug/an der Maschine gibt es unter „weitere Daten“ das Feld **Letzter Kundendienst** (Datum, mit Knöpfen „Heute“ / „Leeren“);
in der Fahrzeugliste steht es als Spalte **Letzter KD**. Es wird automatisch gesetzt, wenn
* ein Nachweis mit der Auftragsart **Kundendienst** oder **Inspektion** gespeichert wird (Datum des Nachweises), oder
* ein **externer Service** erfasst wird (Haken „Zählt als Kundendienst“, standardmäßig an).

Automatisch überschrieben wird nur, wenn das neue Datum **jünger** ist als der bisherige Eintrag; von Hand lässt sich das Feld immer ändern.
Bestehende Datenbanken bekommen die neue Spalte beim Start von selbst.


### Letzter Kundendienst mit Stand
Zum Datum wird auch der km-/Std.-Stand gespeichert (Fahrzeugmaske, Liste „Letzter KD“). Er kommt automatisch aus dem Nachweis (Stand + Einheit) bzw. aus dem Feld „Stand beim Service“ beim externen Service-Nachweis und lässt sich in der Fahrzeugmaske von Hand ändern.
