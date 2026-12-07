"""UVV-Prüfung – Prüflisten je Geräteart.

Eine Vorlage hat: titel, grundlage, optional "hebezeug" (Haken „als Hebezeug eingesetzt“), optional "antriebe"
(Auswahl Verbrenner/Elektro/…; erster Eintrag = Vorgabe) und "abschnitte".
Ein Abschnitt: {"titel", "punkte": [(schluessel, prüfpunkt, hinweis), ...]} und optional
  "nur_hebezeug": True        → nur wenn als Hebezeug eingesetzt
  "antrieb": ["elektro", …]   → nur bei diesen Antriebsarten
Schlüssel werden in der Datenbank gespeichert – nicht umbenennen, nur neue hinzufügen.
Welche Vorlage zu welcher Fahrzeug-Kategorie passt, steht in KATEGORIEN (Teilwort im Kategorienamen).
"""
import re

STATUS = {"io": "i. O.", "mangel": "Mangel", "na": "entfällt"}

ERGEBNISSE = {
    "ok": "Keine Mängel – Weiterbetrieb zulässig",
    "maengel": "Mängel festgestellt – Weiterbetrieb bis zur Behebung zulässig",
    "gesperrt": "Erhebliche Mängel – Betrieb erst nach Behebung und Nachprüfung",
}

ANTRIEBE = {"verbrenner": "Verbrennungsmotor", "elektro": "Elektro (Netz)", "akku": "Akku",
            "druckluft": "Druckluft", "hydraulik": "Hydraulik"}

BETRSICHV = "Wiederkehrende Prüfung nach BetrSichV § 14 und DGUV Vorschrift 1"
DGUV_V3 = "elektrische Prüfung nach DGUV Vorschrift 3 (Elektrofachkraft)"

# ----------------------------------------------------------------------
#  Bausteine, die in mehreren Prüflisten vorkommen
# ----------------------------------------------------------------------
UNTERLAGEN = {"titel": "Unterlagen und Kennzeichnung", "punkte": [
    ("typschild", "Typschild / CE-Kennzeichnung vorhanden und lesbar", ""),
    ("anleitung", "Betriebsanleitung vorhanden", ""),
    ("letzte", "Nachweis der letzten Prüfung / Prüfplakette", ""),
    ("schilder", "Warn- und Hinweisschilder vollständig und lesbar", ""),
]}

VERBRENNER = {"titel": "Motor und Kraftstoff", "antrieb": ["verbrenner"], "punkte": [
    ("motor", "Motor: Öl-/Kraftstoffverlust, Befestigung", ""),
    ("abgas", "Auspuff / Schalldämpfer mit Berührungsschutz, befestigt", ""),
    ("kraftstoff", "Tank, Tankdeckel, Kraftstoffleitungen dicht", ""),
    ("starter", "Starter / Seilzug, Zündung", ""),
    ("stopp", "Stoppschalter stellt den Motor ab", ""),
    ("luftfilter", "Luftfilter vorhanden und sauber", ""),
]}

ELEKTRO = {"titel": "Elektrik (Netzbetrieb)", "antrieb": ["elektro"], "punkte": [
    ("e_leitung", "Anschlussleitung und Stecker unbeschädigt, Knickschutz", ""),
    ("e_gehaeuse", "Gehäuse ohne Risse, Schrauben vollständig", ""),
    ("e_schalter", "Schalter: Ein/Aus, Einschaltsperre / Totmann", ""),
    ("e_messung", "Elektrische Messung (Schutzleiter, Isolation, Ableitstrom) bestanden",
     "nach DGUV Vorschrift 3 – Messwerte bzw. Prüfprotokoll in die Notiz"),
]}

AKKU = {"titel": "Akku und Ladegerät", "antrieb": ["akku"], "punkte": [
    ("a_akku", "Akku: Gehäuse unbeschädigt, Kontakte, Verriegelung", ""),
    ("a_lader", "Ladegerät und Leitung unbeschädigt", "Ladegerät ist ein elektrisches Betriebsmittel (DGUV V3)"),
    ("a_schalter", "Schalter: Ein/Aus, Einschaltsperre", ""),
]}

DRUCKLUFT = {"titel": "Druckluft", "antrieb": ["druckluft"], "punkte": [
    ("d_kupplung", "Schlauchanschluss / Kupplung dicht, gesichert", ""),
    ("d_schlauch", "Druckluftschlauch: keine Risse, Scheuerstellen", ""),
    ("d_ventil", "Steuerventil schließt selbsttätig", ""),
]}

HYDRAULIK_ANTRIEB = {"titel": "Hydraulikanschluss", "antrieb": ["hydraulik"], "punkte": [
    ("h_kupplung", "Hydraulikkupplungen dicht, Staubkappen", ""),
    ("h_schlauch", "Hydraulikschläuche: keine Scheuerstellen, Alter", "Richtwert 6 Jahre (DGUV Regel 113-020)"),
]}

ANTRIEBS_ABSCHNITTE = [VERBRENNER, ELEKTRO, AKKU, DRUCKLUFT, HYDRAULIK_ANTRIEB]

FAHRERPLATZ = {"titel": "Fahrerplatz und Schutzaufbau", "punkte": [
    ("schutzaufbau", "Kabine / Schutzdach (ROPS/TOPS/FOPS) unbeschädigt", "keine Risse, Verformungen, nicht angebohrt oder angeschweißt"),
    ("gurt", "Sicherheitsgurt, Gurtschloss, Aufroller", ""),
    ("sitz", "Fahrersitz, Verstellung, Befestigung", ""),
    ("scheiben", "Scheiben, Scheibenwischer und -waschanlage", ""),
    ("tuer", "Tür, Fenster und Arretierungen", ""),
    ("aufstieg", "Aufstiege und Haltegriffe, rutschfest", ""),
    ("sicht", "Spiegel / Kamera – Sichtfeld", "Person in 1 m Abstand vor, neben und hinter der Maschine sichtbar?"),
]}

BEDIENUNG = {"titel": "Bedien- und Sicherheitseinrichtungen", "punkte": [
    ("absperrhebel", "Steuerhebelsperre (Absperrhebel) sperrt alle Bewegungen", ""),
    ("nullstellung", "Bedienhebel gehen selbsttätig in Nullstellung", ""),
    ("anlassen", "Anlassen nur bei gesperrter Steuerung / Neutralstellung", ""),
    ("motorstopp", "Motor-Stopp / Not-Aus", ""),
    ("instrumente", "Kontroll- und Warnleuchten, Betriebsstundenzähler", ""),
    ("hupe", "Hupe / Signalhorn", ""),
    ("licht", "Arbeitsscheinwerfer, Rundumleuchte, Beleuchtung", ""),
    ("warner", "Fahr- / Rückfahrwarner, Sitzkontakt (falls vorhanden)", ""),
]}

HYDRAULIK = {"titel": "Hydraulik", "punkte": [
    ("schlaeuche", "Hydraulikschläuche: keine Scheuerstellen, Risse, Blasen", "Herstelldatum auf der Armatur – Richtwert 6 Jahre (DGUV Regel 113-020)"),
    ("leitungen", "Rohrleitungen und Verschraubungen dicht", ""),
    ("zylinder", "Zylinder, Kolbenstangen, Befestigungen, Dichtheit", ""),
    ("hydraulikoel", "Hydrauliköl: Stand, Tank, Filter", ""),
    ("absenken", "Absenkverhalten", "Arbeitseinrichtung anheben, Motor aus – kein merkliches Absinken"),
    ("notabsenkung", "Notabsenkung / Druckspeicher", "falls vorhanden"),
]}

MASCHINE_MOTOR = {"titel": "Motor und Antrieb", "punkte": [
    ("motor", "Motor: Öl- und Kühlmittelverlust, Keilriemen", ""),
    ("abgas", "Abgasanlage dicht und befestigt", ""),
    ("kraftstoff", "Kraftstoffanlage dicht, Tankdeckel", ""),
    ("abdeckungen", "Abdeckungen: heiße und bewegliche Teile abgedeckt", "Motorhauben schließen und verriegeln"),
]}

MASCHINE_ELEKTRIK = {"titel": "Elektrik", "punkte": [
    ("batterie", "Batterie befestigt, Pluspolabdeckung", ""),
    ("kabel", "Kabel und Leitungen: keine Scheuerstellen, befestigt", ""),
    ("trennschalter", "Batterietrennschalter", "falls vorhanden"),
]}

MASCHINE_SONSTIGES = {"titel": "Sonstiges", "punkte": [
    ("feuerloescher", "Feuerlöscher geprüft", "falls vorhanden"),
    ("anschlagpunkte", "Anschlag- und Verzurrpunkte für Transport gekennzeichnet", ""),
    ("sauberkeit", "Fahrerplatz sauber, keine losen Gegenstände", ""),
]}

HEBEZEUG = {"titel": "Hebezeugeinsatz", "nur_hebezeug": True, "punkte": [
    ("lasthaken", "Lasthaken / Lastöse mit Sicherungsfalle, zulässige Last gekennzeichnet", ""),
    ("sbs", "Schlauchbruchsicherungen an den Hubzylindern", "Bagger: Ausleger- und Stielzylinder (ggf. Verstellzylinder); Lader: Hubzylinder"),
    ("ueberlast", "Überlastwarneinrichtung (optisch/akustisch) funktioniert", ""),
    ("lasttabelle", "Tragfähigkeitstabelle in der Kabine", ""),
]}

FAHRWERK_RAD = {"titel": "Fahrwerk und Bremsen", "punkte": [
    ("reifen", "Reifen, Räder, Radmuttern", ""),
    ("lenkung", "Lenkung: Spiel, Funktion, Knickgelenk", ""),
    ("bremse", "Betriebsbremse wirkt", ""),
    ("feststellbremse", "Feststellbremse hält am Gefälle", ""),
    ("achsen", "Achsen, Pendelachse, Rahmen: keine Risse", ""),
]}

# ----------------------------------------------------------------------
#  Prüflisten
# ----------------------------------------------------------------------
VORLAGEN = {
    "bagger": {
        "titel": "Bagger / Minibagger", "hebezeug": True,
        "grundlage": BETRSICHV + ", angelehnt an die BG BAU Prüfhinweise Raupen-/Mobilbagger",
        "abschnitte": [UNTERLAGEN, FAHRERPLATZ, BEDIENUNG, HYDRAULIK,
            {"titel": "Ausleger und Arbeitseinrichtung", "punkte": [
                ("ausleger", "Ausleger, Stiel, Schwenkbock: keine Risse, Schweißnähte i. O.", ""),
                ("bolzen", "Bolzen, Buchsen, Lagerspiel, Bolzensicherungen", ""),
                ("schnellwechsler", "Schnellwechsler: Verriegelung und zweite Sicherung", "Sicherungsbolzen / Federstecker, Anzeige, Funktion"),
                ("loeffel", "Löffel / Anbaugeräte: Zähne, Schneide, Aufnahme", ""),
                ("schild", "Planierschild und Schildzylinder", ""),
            ]},
            {"titel": "Unterwagen und Fahrwerk", "punkte": [
                ("ketten", "Ketten (Gummi/Stahl): Zustand, Risse, Spannung", ""),
                ("rollen", "Lauf- und Stützrollen, Leitrad, Turas", ""),
                ("reifen", "Reifen, Räder, Radmuttern (nur Mobilbagger)", ""),
                ("fahrantrieb", "Fahrantrieb vor/zurück, Lenken, Geradeauslauf", ""),
                ("bremse", "Fahr- und Haltebremse", "hält die Maschine am Gefälle"),
                ("rahmen", "Unterwagenrahmen: keine Risse oder Verformungen", ""),
            ]},
            {"titel": "Oberwagen und Drehwerk", "punkte": [
                ("drehkranz", "Drehkranz: Spiel, Befestigungsschrauben", ""),
                ("schwenkbremse", "Schwenk- / Drehwerksbremse hält", ""),
                ("drehwerk", "Drehwerk: Funktion, keine auffälligen Geräusche", ""),
                ("gegengewicht", "Gegengewicht fest", ""),
                ("arretierung", "Oberwagenarretierung für Transport", "falls vorhanden"),
            ]},
            MASCHINE_MOTOR, MASCHINE_ELEKTRIK, MASCHINE_SONSTIGES, HEBEZEUG,
            {"titel": "Funktionsprüfung / Probelauf", "punkte": [
                ("bewegungen", "Alle Bewegungen ruckfrei: Heben, Senken, Stiel, Löffel, Schwenken, Schild", ""),
                ("endlagen", "Endlagen, Endlagendämpfung, keine auffälligen Geräusche", ""),
            ]},
        ]},
    "lader": {
        "titel": "Radlader / Lader", "hebezeug": True,
        "grundlage": BETRSICHV + ", angelehnt an die BG BAU Prüfhinweise",
        "abschnitte": [UNTERLAGEN, FAHRERPLATZ, BEDIENUNG, HYDRAULIK,
            {"titel": "Hubgerüst und Arbeitseinrichtung", "punkte": [
                ("hubgeruest", "Hubgerüst / Schwinge: keine Risse, Schweißnähte i. O.", ""),
                ("bolzen", "Bolzen, Buchsen, Lagerspiel, Bolzensicherungen", ""),
                ("schnellwechsler", "Schnellwechsler: Verriegelung und Anzeige", ""),
                ("schaufel", "Schaufel / Gabel / Anbaugeräte: Zustand, Aufnahme", ""),
                ("knickschutz", "Knickgelenksperre für Transport/Wartung vorhanden", ""),
            ]},
            FAHRWERK_RAD, MASCHINE_MOTOR, MASCHINE_ELEKTRIK, MASCHINE_SONSTIGES, HEBEZEUG,
            {"titel": "Funktionsprüfung / Probelauf", "punkte": [
                ("bewegungen", "Heben, Senken, Kippen ruckfrei, Endlagen", ""),
                ("fahrt", "Fahrt vor/zurück, alle Gänge, Lenkung", ""),
            ]},
        ]},
    "walze": {
        "titel": "Walze", "grundlage": BETRSICHV + ", angelehnt an die BG BAU Prüfhinweise",
        "abschnitte": [UNTERLAGEN,
            {"titel": "Fahrerplatz", "punkte": [
                ("schutzaufbau", "ROPS-Bügel / Kabine unbeschädigt, ggf. Klappbügel verriegelt", ""),
                ("gurt", "Sicherheitsgurt", ""),
                ("sitz", "Sitz, Sitzkontakt / Totmann", ""),
                ("aufstieg", "Aufstiege und Haltegriffe", ""),
                ("sicht", "Spiegel, Sichtfeld", ""),
            ]},
            {"titel": "Bedien- und Sicherheitseinrichtungen", "punkte": [
                ("notaus", "Not-Aus / Motor-Stopp", ""),
                ("fahrhebel", "Fahrhebel geht in Neutralstellung, Anlassen nur in Neutral", ""),
                ("instrumente", "Kontrollleuchten, Betriebsstundenzähler", ""),
                ("hupe", "Hupe, Beleuchtung, Rundumleuchte", ""),
                ("warner", "Rückfahrwarner (falls vorhanden)", ""),
            ]},
            {"titel": "Bandagen und Fahrwerk", "punkte": [
                ("bandagen", "Bandagen / Räder: Zustand, Abstreifer", ""),
                ("vibration", "Vibration: Ein/Aus, Schwingungsdämpfer (Gummipuffer)", ""),
                ("berieselung", "Berieselungsanlage, Wassertank", ""),
                ("lenkung", "Lenkung / Knickgelenk, Knickgelenksperre", ""),
                ("bremse", "Fahr- und Feststellbremse hält am Gefälle", ""),
            ]},
            {"titel": "Hydraulik", "punkte": [
                ("schlaeuche", "Hydraulikschläuche: Scheuerstellen, Alter", "Richtwert 6 Jahre (DGUV Regel 113-020)"),
                ("leitungen", "Leitungen, Verschraubungen, Pumpen dicht", ""),
            ]},
            MASCHINE_MOTOR, MASCHINE_ELEKTRIK,
            {"titel": "Sonstiges", "punkte": [
                ("anschlagpunkte", "Anschlag- und Verzurrpunkte gekennzeichnet", ""),
                ("probelauf", "Probelauf: Fahrt vor/zurück, Vibration, Lenkung", ""),
            ]},
        ]},
    "baumaschine": {
        "titel": "Straßenbaumaschine (Fertiger, Fräse, Anlage)", "grundlage": BETRSICHV,
        "abschnitte": [UNTERLAGEN,
            {"titel": "Bedienstand", "punkte": [
                ("bedienstand", "Bedienstand, Geländer, Aufstiege, Haltegriffe", ""),
                ("sitz", "Sitz / Fahrerplatz, Wetterschutz", ""),
                ("sicht", "Spiegel / Kamera, Sichtfeld", ""),
            ]},
            {"titel": "Sicherheitseinrichtungen", "punkte": [
                ("notaus", "Not-Aus an allen Bedienstellen", ""),
                ("schutz", "Schutzeinrichtungen an Schnecken, Förderbändern, Walzen", ""),
                ("hupe", "Hupe, Warnleuchten, Beleuchtung", ""),
                ("warner", "Rückfahrwarner", ""),
                ("heizung", "Bohlenheizung (Gas/Elektro): Leitungen, Flaschen, Abschaltung", "Gasanlage: Prüfung nach DGUV Regel 110-010 beachten"),
            ]},
            HYDRAULIK, MASCHINE_MOTOR, MASCHINE_ELEKTRIK,
            {"titel": "Fahrwerk", "punkte": [
                ("fahrwerk", "Ketten / Reifen, Fahrantrieb", ""),
                ("bremse", "Fahr- und Feststellbremse", ""),
            ]},
            {"titel": "Funktionsprüfung", "punkte": [
                ("probelauf", "Alle Funktionen im Probelauf", ""),
            ]},
        ]},
    "verdichter": {
        "titel": "Stampfer / Rüttelplatte", "antriebe": ["verbrenner", "elektro", "akku"],
        "grundlage": BETRSICHV + ", angelehnt an die BG BAU Prüfhinweise handgeführte Verdichter",
        "abschnitte": [UNTERLAGEN,
            {"titel": "Führung und Bedienung", "punkte": [
                ("deichsel", "Führungsbügel / Deichsel: keine Risse, Befestigung", ""),
                ("daempfer", "Schwingungsdämpfer (Gummipuffer) am Bügel", ""),
                ("gashebel", "Gashebel / Fahrhebel geht selbsttätig zurück", ""),
                ("totmann", "Totmannschaltung / Stopp", "falls vorhanden"),
                ("rueckwaerts", "Vor-/Rückwärtsschaltung (Rüttelplatte)", ""),
            ]},
            {"titel": "Verdichtung und Gehäuse", "punkte": [
                ("platte", "Grundplatte / Stampffuß: Verschleiß, Risse", ""),
                ("schutz", "Riemenschutz / Abdeckungen vollständig", ""),
                ("erreger", "Erreger / Stampfwerk: Öl, Dichtheit, Geräusche", ""),
                ("faltenbalg", "Faltenbalg dicht (Stampfer)", ""),
                ("hebeoese", "Hebeöse / Kranöse, Transporträder", ""),
            ]},
            *ANTRIEBS_ABSCHNITTE[:3],
            {"titel": "Funktionsprüfung", "punkte": [
                ("probelauf", "Probelauf: Verdichtung, Vor-/Rückwärts, Abschalten", ""),
            ]},
        ]},
    "motorsaege": {
        "titel": "Motorsäge", "antriebe": ["verbrenner", "akku", "elektro"],
        "grundlage": BETRSICHV + ", angelehnt an DGUV Information 214-046 (Motorsäge)",
        "abschnitte": [UNTERLAGEN,
            {"titel": "Sicherheitseinrichtungen", "punkte": [
                ("kettenbremse", "Kettenbremse (Handschutz vorn) löst aus und hält", ""),
                ("fangbolzen", "Kettenfangbolzen vorhanden", ""),
                ("handschutz", "Hinterer Handschutz unbeschädigt", ""),
                ("gassperre", "Gashebelsperre funktioniert", ""),
                ("leerlauf", "Kette steht im Leerlauf still", ""),
                ("griffe", "Griffe und Antivibrationselemente", ""),
            ]},
            {"titel": "Schneidgarnitur", "punkte": [
                ("kette", "Sägekette: geschärft, Spannung, keine Risse", ""),
                ("schiene", "Führungsschiene: Nut, Umlenkstern", ""),
                ("ritzel", "Kettenrad / Ritzel", ""),
                ("schmierung", "Kettenschmierung fördert Öl", ""),
                ("schutz", "Kettenschutz (Transport) vorhanden", ""),
            ]},
            *ANTRIEBS_ABSCHNITTE[:3],
        ]},
    "trennschleifer": {
        "titel": "Motorflex / Trennschleifer", "antriebe": ["verbrenner", "elektro", "akku"],
        "grundlage": BETRSICHV,
        "abschnitte": [UNTERLAGEN,
            {"titel": "Schutzeinrichtungen", "punkte": [
                ("schutzhaube", "Schutzhaube vollständig, verstellbar, fest", ""),
                ("scheibe", "Trennscheibe: zulässige Drehzahl, Verfallsdatum, kein Riss", "Scheibe passend zur Maschine (Durchmesser, Aufnahme)"),
                ("flansch", "Spannflansche und Spindel", ""),
                ("gassperre", "Gashebelsperre", ""),
                ("griffe", "Griffe und Antivibrationselemente", ""),
                ("wasser", "Wasseranschluss / Nassschnitt", "falls vorhanden"),
                ("riemen", "Keilriemen und Riemenschutz", ""),
            ]},
            *ANTRIEBS_ABSCHNITTE[:3],
        ]},
    "fugenschneider": {
        "titel": "Fugenschneider", "antriebe": ["verbrenner", "elektro"],
        "grundlage": BETRSICHV,
        "abschnitte": [UNTERLAGEN,
            {"titel": "Schneideinrichtung", "punkte": [
                ("schutzhaube", "Blattschutzhaube vollständig, Klappe schließt", ""),
                ("blatt", "Sägeblatt: Drehzahl, Zustand, Segmente", ""),
                ("flansch", "Flansche, Welle, Lager", ""),
                ("tiefe", "Tiefenverstellung, Arretierung", ""),
                ("wasser", "Wasserkühlung, Tank, Schläuche", ""),
                ("riemen", "Keilriemen und Riemenschutz", ""),
            ]},
            {"titel": "Fahrgestell und Bedienung", "punkte": [
                ("fahrwerk", "Räder, Fahrgestell, Führungsholm", ""),
                ("notaus", "Not-Aus / Motor-Stopp", ""),
                ("hebeoese", "Hebeöse", ""),
            ]},
            *ANTRIEBS_ABSCHNITTE[:2],
        ]},
    "handgeraet": {
        "titel": "Handgeführtes Gerät (Laubbläser, Hammer, Kleingerät)",
        "antriebe": ["verbrenner", "elektro", "akku", "druckluft", "hydraulik"],
        "grundlage": BETRSICHV,
        "abschnitte": [UNTERLAGEN,
            {"titel": "Gerät", "punkte": [
                ("gehaeuse", "Gehäuse, Abdeckungen und Schutzgitter vollständig", "z. B. Ansauggitter beim Laubbläser"),
                ("griffe", "Griffe, Bügel, Antivibrationselemente", ""),
                ("bedienung", "Bedienhebel / Gashebel geht selbsttätig zurück, Sperre", ""),
                ("werkzeug", "Werkzeug / Einsteckwerkzeug, Aufnahme, Verriegelung", "z. B. Meißel beim Hammer, Rohr/Düse beim Bläser"),
                ("gurt", "Trage- / Rückengurt, Schnellverschluss", "falls vorhanden"),
                ("schrauben", "Schrauben und Verbindungen fest", ""),
            ]},
            *ANTRIEBS_ABSCHNITTE,
            {"titel": "Funktionsprüfung", "punkte": [
                ("probelauf", "Probelauf: Funktion, Abschalten, keine auffälligen Geräusche/Vibrationen", ""),
            ]},
        ]},
    "kompressor": {
        "titel": "Kompressor", "antriebe": ["verbrenner", "elektro"],
        "grundlage": BETRSICHV + "; Druckbehälter zusätzlich nach BetrSichV Anhang 2 Abschnitt 4",
        "abschnitte": [UNTERLAGEN,
            {"titel": "Druckanlage", "punkte": [
                ("behaelter", "Druckbehälter: Typschild, keine Korrosion/Beulen", "Prüffristen des Druckbehälters beachten"),
                ("sicherheitsventil", "Sicherheitsventil vorhanden, Funktion", ""),
                ("manometer", "Manometer / Druckanzeige", ""),
                ("abschaltung", "Druckschalter / Abschaltung bei Enddruck", ""),
                ("kupplungen", "Abgänge, Kupplungen, Absperrhähne dicht", ""),
                ("schlaeuche", "Druckluftschläuche, Schlauchsicherungen", ""),
                ("kondensat", "Kondensatablass", ""),
            ]},
            {"titel": "Gehäuse und Fahrwerk", "punkte": [
                ("haube", "Haube / Abdeckungen schließen, Riemenschutz", ""),
                ("fahrwerk", "Fahrgestell, Räder, Zugeinrichtung", "Straßenanhänger: HU gesondert"),
                ("notaus", "Not-Aus / Stopp", ""),
            ]},
            *ANTRIEBS_ABSCHNITTE[:2],
        ]},
    "stromerzeuger": {
        "titel": "Stromerzeuger (Notstrom)", "antriebe": ["verbrenner"],
        "grundlage": BETRSICHV + " sowie " + DGUV_V3 + ", angelehnt an DGUV Information 203-032",
        "abschnitte": [UNTERLAGEN,
            {"titel": "Elektrische Ausrüstung", "punkte": [
                ("steckdosen", "Steckdosen und Abdeckklappen unbeschädigt", ""),
                ("schutzmassnahme", "Schutzmaßnahme: Isolationsüberwachung bzw. FI/RCD", "Prüftaste betätigen"),
                ("schutzleiter", "Schutzleiter / Potentialausgleich, Erdungsanschluss", ""),
                ("messung", "Elektrische Messung bestanden", "Elektrofachkraft – Messwerte bzw. Protokoll in die Notiz"),
                ("anzeigen", "Spannungs-/Frequenzanzeige, Betriebsstundenzähler", ""),
            ]},
            {"titel": "Gehäuse und Fahrwerk", "punkte": [
                ("rahmen", "Rahmen / Gehäuse, Abdeckungen, Schwingungsdämpfer", ""),
                ("fahrwerk", "Fahrgestell / Tragegriffe", "Straßenanhänger: HU gesondert"),
                ("notaus", "Not-Aus / Stopp", ""),
            ]},
            VERBRENNER,
            {"titel": "Funktionsprüfung", "punkte": [
                ("probelauf", "Probelauf unter Last", ""),
            ]},
        ]},
    "pumpe": {
        "titel": "Pumpe / Vakuumpumpe", "antriebe": ["verbrenner", "elektro", "hydraulik"],
        "grundlage": BETRSICHV,
        "abschnitte": [UNTERLAGEN,
            {"titel": "Pumpe", "punkte": [
                ("gehaeuse", "Pumpengehäuse, Rahmen, Abdeckungen", ""),
                ("anschluesse", "Saug-/Druckanschlüsse, Kupplungen dicht", ""),
                ("schlaeuche", "Saug- und Druckschläuche, Seiher", ""),
                ("dichtung", "Wellendichtung / Öl", ""),
                ("vakuum", "Vakuum: Manometer, Sicherheitsventil, Filter/Wasserabscheider", "nur Vakuumpumpe / Vakuumheber"),
                ("tragegriff", "Tragegriffe, Hebeöse, Fahrgestell", ""),
            ]},
            *ANTRIEBS_ABSCHNITTE[:2], HYDRAULIK_ANTRIEB,
            {"titel": "Funktionsprüfung", "punkte": [
                ("probelauf", "Probelauf: Förderleistung / Unterdruck, Abschalten", ""),
            ]},
        ]},
    "laser": {
        "titel": "Kanalbaulaser / Messgerät", "antriebe": ["akku", "elektro"],
        "grundlage": BETRSICHV,
        "abschnitte": [
            {"titel": "Kennzeichnung", "punkte": [
                ("typschild", "Typschild, Laserklasse und Warnhinweis lesbar", ""),
                ("anleitung", "Betriebsanleitung vorhanden", ""),
                ("letzte", "Nachweis der letzten Prüfung / Kalibrierung", ""),
            ]},
            {"titel": "Gerät", "punkte": [
                ("gehaeuse", "Gehäuse dicht, Austrittsfenster sauber und unbeschädigt", ""),
                ("abschaltung", "Abschaltung / Warnanzeige funktioniert", ""),
                ("genauigkeit", "Genauigkeit / Neigung überprüft", "Kalibrierung laut Hersteller"),
                ("zubehoer", "Fernbedienung, Zieltafel, Halterungen", ""),
            ]},
            AKKU, ELEKTRO,
        ]},
    "anbaugeraet": {
        "titel": "Anbaugerät (Mischschaufel, Besen, Hammer)", "antriebe": ["hydraulik"],
        "grundlage": BETRSICHV,
        "abschnitte": [UNTERLAGEN,
            {"titel": "Anbaugerät", "punkte": [
                ("aufnahme", "Aufnahme / Adapter: Verschleiß, Risse, Bolzen", ""),
                ("verriegelung", "Verriegelung am Trägergerät sicher", ""),
                ("gewicht", "Eigengewicht gekennzeichnet, passend zum Trägergerät", ""),
                ("arbeitswerkzeug", "Arbeitswerkzeug: Schaufel, Mischwelle, Bürsten, Meißel", ""),
                ("schutz", "Schutzeinrichtungen (Gitter, Abdeckungen) vollständig", ""),
                ("antrieb", "Hydraulikmotor / Getriebe dicht", ""),
            ]},
            HYDRAULIK_ANTRIEB,
            {"titel": "Funktionsprüfung", "punkte": [
                ("probelauf", "Probelauf am Trägergerät", ""),
            ]},
        ]},
    "fahrzeug": {
        "titel": "Fahrzeug (PKW, LKW, Bus)",
        "grundlage": "Jährliche Prüfung durch Sachkundigen nach DGUV Vorschrift 70 § 57",
        "abschnitte": [
            {"titel": "Unterlagen", "punkte": [
                ("papiere", "Fahrzeugschein, HU/SP gültig", ""),
                ("letzte", "Nachweis der letzten UVV-Prüfung", ""),
            ]},
            {"titel": "Fahrerhaus", "punkte": [
                ("sitze", "Sitze und Sicherheitsgurte", ""),
                ("scheiben", "Scheiben, Wischer, Waschanlage", ""),
                ("spiegel", "Spiegel / Kamerasysteme", ""),
                ("instrumente", "Kontroll- und Warnleuchten, Tacho/Fahrtenschreiber", ""),
                ("hupe", "Hupe", ""),
                ("aufstieg", "Aufstiege, Haltegriffe, Türen", ""),
            ]},
            {"titel": "Fahrwerk, Lenkung, Bremsen", "punkte": [
                ("bremse", "Betriebsbremse wirkt gleichmäßig", ""),
                ("feststellbremse", "Feststellbremse hält", ""),
                ("lenkung", "Lenkung: Spiel, Funktion", ""),
                ("reifen", "Reifen: Profil, Beschädigung, Alter, Radmuttern", ""),
                ("fahrwerk", "Achsen, Federung, Stoßdämpfer", ""),
            ]},
            {"titel": "Beleuchtung", "punkte": [
                ("licht", "Scheinwerfer, Blinker, Brems-, Rück-, Kennzeichenlicht", ""),
                ("warnleuchten", "Rundumleuchte / Warnleuchten, Rückfahrwarner", "falls vorhanden"),
            ]},
            {"titel": "Aufbau und Ladung", "punkte": [
                ("aufbau", "Aufbau, Bordwände, Verschlüsse, Plane", ""),
                ("zurrpunkte", "Zurrpunkte, Ladungssicherungsmittel", ""),
                ("kipper", "Kipper / Ladebordwand / Ladekran: Funktion, Sicherungen", "Ladekran: Prüfung nach BetrSichV gesondert"),
                ("kupplung", "Anhängekupplung, Steckdose", ""),
            ]},
            {"titel": "Ausrüstung", "punkte": [
                ("verbandkasten", "Verbandkasten (Haltbarkeit)", ""),
                ("warndreieck", "Warndreieck, Warnleuchte, Warnwesten", ""),
                ("unterlegkeil", "Unterlegkeile (LKW)", ""),
                ("feuerloescher", "Feuerlöscher geprüft (Bus/LKW)", ""),
            ]},
            {"titel": "Motor und Abgas", "punkte": [
                ("motor", "Motor: Öl-, Kühlmittel-, Kraftstoffverlust", ""),
                ("abgas", "Abgasanlage dicht und befestigt", ""),
                ("batterie", "Batterie befestigt, Leitungen", ""),
            ]},
        ]},
    "anhaenger": {
        "titel": "Anhänger / Tieflader",
        "grundlage": "Jährliche Prüfung durch Sachkundigen nach DGUV Vorschrift 70 § 57",
        "abschnitte": [
            {"titel": "Unterlagen", "punkte": [
                ("papiere", "Fahrzeugschein, HU/SP gültig", ""),
                ("letzte", "Nachweis der letzten UVV-Prüfung", ""),
            ]},
            {"titel": "Zugeinrichtung", "punkte": [
                ("zugoese", "Zugöse / Kugelkopfkupplung: Verschleiß, Befestigung", ""),
                ("deichsel", "Deichsel / Zuggabel: keine Risse, Verformungen", ""),
                ("abreissseil", "Abreißseil bzw. Sicherungsseil", ""),
                ("stuetzrad", "Stützrad / Stützfüße", ""),
                ("stecker", "Stecker, Kabel, Druckluftkupplungen", ""),
            ]},
            {"titel": "Fahrwerk und Bremsen", "punkte": [
                ("bremse", "Betriebsbremse / Auflaufbremse", ""),
                ("feststellbremse", "Feststellbremse hält", ""),
                ("reifen", "Reifen: Profil, Beschädigung, Alter, Radmuttern", ""),
                ("achsen", "Achsen, Federung, Rahmen", ""),
            ]},
            {"titel": "Beleuchtung", "punkte": [
                ("licht", "Rück-, Brems-, Blinkleuchten, Kennzeichenlicht", ""),
                ("rueckstrahler", "Rückstrahler, Seitenmarkierung, Warntafeln", ""),
            ]},
            {"titel": "Aufbau und Ladung", "punkte": [
                ("aufbau", "Ladefläche, Bordwände, Verschlüsse", ""),
                ("rampen", "Auffahrrampen: Sicherung gegen Herunterfallen, Federunterstützung", ""),
                ("zurrpunkte", "Zurrpunkte und Ladungssicherungsmittel", ""),
                ("unterlegkeil", "Unterlegkeile", ""),
            ]},
        ]},
    "allgemein": {
        "titel": "Allgemeines Arbeitsmittel", "antriebe": ["verbrenner", "elektro", "akku", "druckluft", "hydraulik"],
        "grundlage": BETRSICHV,
        "abschnitte": [UNTERLAGEN,
            {"titel": "Zustand", "punkte": [
                ("zustand", "Allgemeiner Zustand, keine Beschädigungen", ""),
                ("schutz", "Schutzeinrichtungen vollständig und wirksam", ""),
                ("bedienung", "Bedienelemente, Not-Aus / Stopp", ""),
            ]},
            *ANTRIEBS_ABSCHNITTE,
            {"titel": "Funktionsprüfung", "punkte": [
                ("probelauf", "Probelauf", ""),
            ]},
        ]},
}

# Teilwort im Kategorienamen (klein, ohne Leerzeichen/Bindestriche) → Prüfliste. Reihenfolge zählt (erstes passt).
KATEGORIEN = [
    ("anhänger", "anhaenger"), ("anhaenger", "anhaenger"), ("tieflader", "anhaenger"),
    ("bagger", "bagger"), ("radlader", "lader"), ("lader", "lader"), ("walze", "walze"),
    ("fertiger", "baumaschine"), ("fertieger", "baumaschine"), ("fräse", "baumaschine"),
    ("stampfer", "verdichter"), ("rüttel", "verdichter"), ("ruettel", "verdichter"),
    ("motorsäge", "motorsaege"), ("kettensäge", "motorsaege"), ("motorflex", "trennschleifer"), ("trenn", "trennschleifer"),
    ("fugenschneider", "fugenschneider"), ("kompressor", "kompressor"), ("notstrom", "stromerzeuger"),
    ("stromerzeuger", "stromerzeuger"), ("aggregat", "stromerzeuger"), ("pumpe", "pumpe"), ("laser", "laser"),
    ("mischschaufel", "anbaugeraet"), ("besen", "anbaugeraet"), ("anbau", "anbaugeraet"),
    ("hammer", "handgeraet"), ("kleingerät", "handgeraet"), ("bläser", "handgeraet"), ("blaeser", "handgeraet"),
    ("lkw", "fahrzeug"), ("pkw", "fahrzeug"), ("bus", "fahrzeug"), ("transporter", "fahrzeug"),
]
# Vorgabe für die Antriebsart je Kategorie (sonst erster Eintrag der Vorlage)
KATEGORIE_ANTRIEB = [("hammer", "elektro"), ("vakuum", "elektro")]


def _norm(t):
    return re.sub(r"[\s\-_/.]", "", (t or "").lower())


def vorlage_fuer(kategorie="", fz_klasse=""):
    k = _norm(kategorie)
    for teil, name in KATEGORIEN:
        if teil in k:
            return name
    if fz_klasse in ("PKW", "Lkw"):
        return "fahrzeug"
    if fz_klasse == "Anhänger":
        return "anhaenger"
    return "allgemein"


def antrieb_fuer(name, kategorie=""):
    antriebe = vorlage(name).get("antriebe") or []
    k = _norm(kategorie)
    for teil, a in KATEGORIE_ANTRIEB:
        if teil in k and a in antriebe:
            return a
    return antriebe[0] if antriebe else ""


def vorlage(name):
    return VORLAGEN.get(name) or VORLAGEN["allgemein"]


def gilt(ab, hebezeug=False, antrieb=""):
    if ab.get("nur_hebezeug") and not hebezeug:
        return False
    if ab.get("antrieb") and antrieb not in ab["antrieb"]:
        return False
    return True


def alle_punkte(name, hebezeug=False, antrieb="", alle=False):
    """[(abschnitt, schluessel, text, hinweis)] in Reihenfolge – nur die, die für diese Prüfung gelten (alle=True: alle)."""
    out, gesehen = [], set()
    for ab in vorlage(name)["abschnitte"]:
        if not alle and not gilt(ab, hebezeug, antrieb):
            continue
        for key, text, hinweis in ab["punkte"]:
            if key not in gesehen:
                gesehen.add(key)
                out.append((ab["titel"], key, text, hinweis))
    return out


def zaehlen(punkte_json, name, hebezeug=False, antrieb=""):
    """(i.O., Mängel, entfällt, offen) für die geltenden Punkte."""
    z = {"io": 0, "mangel": 0, "na": 0, "offen": 0}
    for _ab, key, _t, _h in alle_punkte(name, hebezeug, antrieb):
        s = (punkte_json.get(key) or {}).get("s")
        z[s if s in STATUS else "offen"] += 1
    return z


def _pruefen():
    """Schlüssel dürfen innerhalb einer Vorlage nicht doppelt mit unterschiedlichem Text vorkommen."""
    for name, v in VORLAGEN.items():
        texte = {}
        for ab in v["abschnitte"]:
            for key, text, _h in ab["punkte"]:
                if key in texte and texte[key] != text:
                    raise ValueError(f"Prüfliste {name}: Schlüssel {key} doppelt")
                texte[key] = text


_pruefen()
