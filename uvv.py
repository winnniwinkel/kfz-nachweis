"""UVV-Prüfung (wiederkehrende Prüfung nach BetrSichV § 14 / DGUV Vorschrift 1) – Prüflisten.

Jede Vorlage ist eine Liste von Abschnitten: (Abschnitt, [(Schlüssel, Prüfpunkt, Hinweis), ...]).
Die Schlüssel werden in der Datenbank gespeichert – nicht umbenennen, nur neue hinzufügen.
Abschnitte mit "nur_hebezeug" erscheinen nur, wenn die Maschine als Hebezeug eingesetzt wird.
"""

STATUS = {"io": "i. O.", "mangel": "Mangel", "na": "entfällt"}

ERGEBNISSE = {
    "ok": "Keine Mängel – Weiterbetrieb zulässig",
    "maengel": "Mängel festgestellt – Weiterbetrieb bis zur Behebung zulässig",
    "gesperrt": "Erhebliche Mängel – Betrieb erst nach Behebung und Nachprüfung",
}

GRUNDLAGE = ("Wiederkehrende Prüfung nach BetrSichV § 14 und DGUV Vorschrift 1, "
             "Prüfumfang angelehnt an die BG BAU Prüfhinweise Raupen-/Mobilbagger")

BAGGER = [
    {"titel": "Unterlagen und Kennzeichnung", "punkte": [
        ("typschild", "Typschild / CE-Kennzeichnung vorhanden und lesbar", ""),
        ("anleitung", "Betriebsanleitung an der Maschine", ""),
        ("letzte", "Nachweis der letzten Prüfung / Prüfplakette", ""),
        ("schilder", "Warn- und Hinweisschilder vollständig und lesbar", "Gefahrenbereich, Quetschgefahr, Motorhaube"),
    ]},
    {"titel": "Fahrerplatz und Schutzaufbau", "punkte": [
        ("schutzaufbau", "Kabine / Schutzdach (ROPS/TOPS/FOPS) unbeschädigt", "keine Risse, Verformungen, nicht angebohrt oder angeschweißt"),
        ("gurt", "Sicherheitsgurt, Gurtschloss, Aufroller", ""),
        ("sitz", "Fahrersitz, Verstellung, Befestigung", ""),
        ("scheiben", "Scheiben, Scheibenwischer und -waschanlage", ""),
        ("tuer", "Tür, Fenster und Arretierungen", ""),
        ("aufstieg", "Aufstiege und Haltegriffe, rutschfest", ""),
        ("sicht", "Spiegel / Kamera – Sichtfeld", "Person in 1 m Abstand vor, neben und hinter der Maschine sichtbar?"),
    ]},
    {"titel": "Bedien- und Sicherheitseinrichtungen", "punkte": [
        ("absperrhebel", "Steuerhebelsperre (Absperrhebel) sperrt alle Bewegungen", ""),
        ("nullstellung", "Bedienhebel gehen selbsttätig in Nullstellung", ""),
        ("anlassen", "Anlassen nur bei gesperrter Steuerung / Neutralstellung", ""),
        ("motorstopp", "Motor-Stopp / Not-Aus", ""),
        ("instrumente", "Kontroll- und Warnleuchten, Betriebsstundenzähler", ""),
        ("hupe", "Hupe / Signalhorn", ""),
        ("licht", "Arbeitsscheinwerfer, Rundumleuchte, Beleuchtung", ""),
        ("warner", "Fahr- / Rückfahrwarner, Sitzkontakt (falls vorhanden)", ""),
    ]},
    {"titel": "Hydraulik", "punkte": [
        ("schlaeuche", "Hydraulikschläuche: keine Scheuerstellen, Risse, Blasen", "Herstelldatum auf der Armatur – Richtwert 6 Jahre (DGUV Regel 113-020)"),
        ("leitungen", "Rohrleitungen und Verschraubungen dicht", ""),
        ("zylinder", "Zylinder, Kolbenstangen, Befestigungen, Dichtheit", ""),
        ("hydraulikoel", "Hydrauliköl: Stand, Tank, Filter", ""),
        ("absenken", "Absenkverhalten", "Ausleger anheben, Motor aus – kein merkliches Absinken"),
        ("notabsenkung", "Notabsenkung / Druckspeicher", "falls vorhanden"),
    ]},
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
    {"titel": "Motor und Antrieb", "punkte": [
        ("motor", "Motor: Öl- und Kühlmittelverlust, Keilriemen", ""),
        ("abgas", "Abgasanlage dicht und befestigt", ""),
        ("kraftstoff", "Kraftstoffanlage dicht, Tankdeckel", ""),
        ("abdeckungen", "Abdeckungen: heiße und bewegliche Teile abgedeckt", "Motorhauben schließen und verriegeln"),
    ]},
    {"titel": "Elektrik", "punkte": [
        ("batterie", "Batterie befestigt, Pluspolabdeckung", ""),
        ("kabel", "Kabel und Leitungen: keine Scheuerstellen, befestigt", ""),
        ("trennschalter", "Batterietrennschalter", "falls vorhanden"),
    ]},
    {"titel": "Sonstiges", "punkte": [
        ("feuerloescher", "Feuerlöscher geprüft", "falls vorhanden"),
        ("anschlagpunkte", "Anschlag- und Verzurrpunkte für Transport gekennzeichnet", ""),
        ("sauberkeit", "Fahrerplatz sauber, keine losen Gegenstände", ""),
    ]},
    {"titel": "Hebezeugeinsatz", "nur_hebezeug": True, "punkte": [
        ("lasthaken", "Lasthaken / Lastöse mit Sicherungsfalle, zulässige Last gekennzeichnet", ""),
        ("sbs", "Schlauchbruchsicherungen an Ausleger- und Stielzylinder", "bei Verstellausleger auch am Verstellzylinder"),
        ("ueberlast", "Überlastwarneinrichtung (optisch/akustisch) funktioniert", ""),
        ("lasttabelle", "Tragfähigkeitstabelle in der Kabine", ""),
    ]},
    {"titel": "Funktionsprüfung / Probelauf", "punkte": [
        ("bewegungen", "Alle Bewegungen ruckfrei: Heben, Senken, Stiel, Löffel, Schwenken, Schild", ""),
        ("endlagen", "Endlagen, Endlagendämpfung, keine auffälligen Geräusche", ""),
    ]},
]

VORLAGEN = {"bagger": ("Bagger / Minibagger (Erdbaumaschine)", BAGGER)}


def vorlage(name):
    return VORLAGEN.get(name) or VORLAGEN["bagger"]


def alle_punkte(name, hebezeug=False):
    """[(abschnitt, schluessel, text, hinweis)] in Reihenfolge – nur die, die für diese Prüfung gelten."""
    out = []
    for ab in vorlage(name)[1]:
        if ab.get("nur_hebezeug") and not hebezeug:
            continue
        for key, text, hinweis in ab["punkte"]:
            out.append((ab["titel"], key, text, hinweis))
    return out


def zaehlen(punkte_json, name, hebezeug=False):
    """(i.O., Mängel, entfällt, offen) für die geltenden Punkte."""
    z = {"io": 0, "mangel": 0, "na": 0, "offen": 0}
    for _ab, key, _t, _h in alle_punkte(name, hebezeug):
        s = (punkte_json.get(key) or {}).get("s")
        z[s if s in STATUS else "offen"] += 1
    return z
