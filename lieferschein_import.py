"""Liest Lieferschein-PDFs (z. B. Heil Kfz-Teile; auch Scans mit Texterkennung) und liefert die Positionen."""
import io
import re
from datetime import datetime

EINHEITEN = {"st": "Stk", "stk": "Stk", "stück": "Stk", "stueck": "Stk", "satz": "Satz", "l": "Liter", "ltr": "Liter",
             "liter": "Liter", "m": "m", "std": "Std", "fl": "Fl", "pa": "Paar", "kt": "Kt", "dos": "Dose", "pc": "Stk", "pcs": "Stk"}
EINH_RE = "|".join(sorted(EINHEITEN, key=len, reverse=True))
BETRAG = r"\d{1,3}(?:\.\d{3})*,\d{2}"

ART = r"(?P<art>\d(?: \d{3}){2,3}(?=\s)|\S+)"          # z. B. Bosch "0 986 479 058" oder "094935"
KOPF = re.compile(                                          # Pos., [EDV-Nr], Artikelnummer, Rest, Preis [PE]
    r"^\s*(?P<pos>\d{1,3})\s+(?:(?P<edv>\d{3,6}[.\-/]\d{2,6})\s+)?" + ART + r"\s+(?P<rest>.*?)\s*"
    r"(?P<preis>" + BETRAG + r")\s*(?P<pe>St|Stk|\d{1,4})?\s*$", re.I)
KOPF_TOL = re.compile(                                      # wie KOPF, aber für schlecht gelesene Scans (z. B. „1:0:“ statt „10“, „26005::00755“)
    r"^\s*(?P<pos>[\dOo:;.,]{1,6})\s+(?P<edv>\d{3,6}\s*[:.;,\-/]{1,2}\s*\d{2,6})\s+" + ART + r"\s+(?P<rest>.*?)\s*"
    r"(?P<preis>" + BETRAG + r")\s*(?P<pe>St|Stk|\d{1,4})?\s*$", re.I)
PACKUNG = re.compile(r"^(?:\d|\S{1,4}\))?[\s=]*\d+\s*Stk[.:]?\s*", re.I)   # „1 = 2 Stk.“ (Packungsinhalt) gehört nicht zur Bezeichnung
MENGE = re.compile(r"(?<![\d.,])(?P<menge>\d+(?:,\d{1,3})?)\s+(?P<einheit>(?:" + EINH_RE + r"))\.?(?![A-Za-zÄÖÜäöü])", re.I)
LAGERORT = re.compile(r"^\s*[A-Z][O\d]{1,3}[-–][O\d]{1,3}[-–][O\d]{1,4}\b\s*")
# Eggers-Format: "Artikel bestellt offen Lagerort Menge" – ohne Positionsnummer und ohne Preis
EGGERS_KOPF = re.compile(r"^\s*Artikel\s+bestellt\s+offen", re.I)
EGGERS = re.compile(
    r"^\s*(?P<art>[A-Za-z]*\d{4,}[\w./-]*)\s+(?P<bez>.+?)\s+(?P<best>\d+(?:,\d+)?)\s+(?P<einh>" + EINH_RE + r")\.?\s+"
    r"(?P<offen>\d+(?:,\d+)?)\s+(?:(?P<lager>[A-Za-z]{1,4}\d*)\s+)?(?P<menge>\d+(?:,\d+)?)\s*$", re.I)
# Bomag-Format: "Pos. Materialnummer Menge/ME Gewicht Packnr. Beschreibung" – ohne Preis
BOMAG_KOPF = re.compile(r"Menge/ME.*Packnr|Packnr.*Menge/ME", re.I)
BOMAG = re.compile(
    r"^\s*(?P<pos>\d{1,3})\s+(?P<mitte>.*?)\s*(?P<menge>\d+(?:[.,]\d+)?)\s*(?P<einh>" + EINH_RE + r")\s+"
    r"[\d.,]+\s*(?:KG|G)\s+(?P<pack>\d{8,})\s+(?P<bez>.+?)\s*$", re.I)
# Granit-Format: "Pos Artikelnummer Beschreibung Menge Einheit EAN Bruttopreis pro Einheit"
GRANIT_KOPF = re.compile(r"Pos\s+Artikelnummer\s+Beschreibung\s+Menge\s+Einheit", re.I)
GRANIT = re.compile(
    r"^\s*(?P<pos>\d{1,3})\s+(?P<art>\d{6,})\s+(?P<bez>.+?)\s+(?P<menge>\d+(?:,\d+)?)\s+(?P<einh>" + EINH_RE + r")\b"
    r"(?:\s+\d{8,})?(?:\s+(?P<preis>" + BETRAG + r"))?\s*$", re.I)
ENDE = re.compile(r"BOMAG GmbH|Commerzbank|Kto\.-Nr|Die gültigen|Allgemeinen Gesch|Ware erhalten|Kommanditgesellschaft|Summe|Gesamt|Unterschrift|Seite \d", re.I)


def pdf_text(daten):
    from pypdf import PdfReader
    r = PdfReader(io.BytesIO(daten))
    teile = []
    for seite in r.pages:
        t = seite.extract_text() or ""            # Texterkennungs-Schicht von Scans liest der normale Modus zuverlässiger
        if len(t.strip()) < 40:
            try:
                t = seite.extract_text(extraction_mode="layout") or t
            except TypeError:
                pass
        teile.append(t)
    return "\n".join(teile)


def _datum(text):
    try:
        return datetime.strptime(text, "%d.%m.%Y").date().isoformat()
    except ValueError:
        return ""


def _sauber(s):
    return re.sub(r"\s+", " ", s).strip()


def _hersteller(mitte):
    teile = [t for t in mitte.split() if not (len(t) == 1 and not t.isalnum()) and t not in ("B",)]   # OCR-Krümel
    text = " ".join(teile).strip(" .,-")
    return text.title() if text.isupper() and len(text) > 3 else text


# Winkler-Fahrzeugteile-Format: "Lieferschein-Nr/Datum 8050342898 04.11.2026"; Positionszeile "1 ST 722 950 090 00", darunter die Bezeichnung – ohne Preis
WINKLER_KOPF = re.compile(r"Lieferschein\s*-?\s*Nr\.?\s*/\s*Datum\D{0,6}(\d{6,})\s+(\d{2}\.\d{2}\.\d{4})", re.I)
WINKLER = re.compile(
    r"^\W*(?:[\dOo]{2,3}\W+)?(?P<menge>\d+(?:,\d{1,3})?)\s*(?P<einh>" + EINH_RE + r")\.?\s+(?P<art>[\dOo][\dOo ]{3,}[\dOo])\W*$", re.I)
WINKLER_ART = re.compile(r"(?<![\dOo])([\dOo]{3}\s[\dOo]{3}\s[\dOo]{3}\s[\dOo]{2})(?![\dOo])")   # 722 950 090 00 (auch mit O statt 0)


def _parse_winkler(text, zeilen):
    m = WINKLER_KOPF.search(text)
    r = {"warnungen": [], "positionen": [], "nummer": m.group(1), "datum": _datum(m.group(2)),
         "lieferant": "Winkler Fahrzeugteile GmbH", "empfaenger": ""}
    # Empfänger: die zwei Zeilen über der Straßenzeile („… Lieferschein“)
    ie = next((i for i, z in enumerate(zeilen) if re.search(r"\bLieferschein\s*$", z)), -1)
    if ie >= 2:
        teile = []
        for z in zeilen[ie - 2:ie]:
            z = re.sub(r"\s+(will|j|Bch|\W)+$", "", z.rstrip(), flags=re.I)
            z = re.sub(r"^(?:.*\|\s*)", "", z)
            teile.append(_sauber(re.sub(r"(Co\.\s*KG).*$", r"\1", z)))
        r["empfaenger"] = _sauber(" ".join(t for t in teile if t))[:120]
    kopf = next((i for i, z in enumerate(zeilen) if re.search(r"Menge\s+ME\s+Artikelnummer", z)), -1)
    pos = None
    for z in zeilen[kopf + 1:] if kopf >= 0 else zeilen:
        if re.search(r"Hinweis zu Retouren|Blatt \d+ von", z, re.I):
            break
        mw = WINKLER.match(z)
        ma = None if mw else WINKLER_ART.search(z)
        if mw or ma:
            if mw:
                art, menge, einh = _sauber(mw.group("art")), float(mw.group("menge").replace(",", ".")), mw.group("einh")
            else:                         # Zeile schlecht gelesen: Artikelnummer gefunden, Menge/Einheit davor suchen
                art, vor = ma.group(1), z[:ma.start()]
                mm = MENGE.search(vor)
                if mm:
                    menge, einh = float(mm.group("menge").replace(",", ".")), mm.group("einheit")
                else:
                    menge, einh = 1.0, "St"
                    r["warnungen"].append(f"Menge zu {art} nicht lesbar – auf 1 gesetzt, bitte prüfen.")
            art = art.replace("O", "0").replace("o", "0")
            pos = {"pos": len(r["positionen"]) + 1, "edv": "", "artnummer": art, "hersteller": "",
                   "bezeichnung": "", "menge": menge,
                   "einheit": EINHEITEN.get(einh.lower(), einh), "preis": 0.0}
            r["positionen"].append(pos)
        elif pos is not None and not pos["bezeichnung"] and re.search(r"[A-Za-zÄÖÜäöüß]{4,}", z) \
                and not re.match(r"^\W*Position\W*$", z) and not re.search(r"Artikelbezeichnung|Lagerplatz", z):
            pos["bezeichnung"] = _sauber(re.sub(r"[|]+\s*$", "", z))
    for p in r["positionen"]:
        if not p["bezeichnung"]:
            p["bezeichnung"] = p["artnummer"]
    if r["positionen"]:
        r["warnungen"].append("Auf diesem Lieferschein stehen keine Preise – bitte den Einkaufspreis von Hand eintragen.")
    else:
        r["warnungen"].append("Keine Positionen erkannt – bitte unten von Hand eintragen.")
    return r


# Vergölst-Format: "Belegnummer D371048941", "Beleg-Datum 04.11.26"; Positionen "1 195/70R15 … Menge", darunter "Artikelnummer HERSTELLER" – ohne Preis
VERGOELST_KOPF = re.compile(r"Beleg-?\s*Datum", re.I)
VERGOELST_NAME = re.compile(r"Verg\w{1,2}lst|vergoelst", re.I)
VG_ENDE = re.compile(r"Nutzfahrzeug-Notruf|ACHTUNG|WARE ERHALTEN|Buch\.-Vermerke", re.I)
VG_RAUSCH = {"i", "l", "il", "li", "|", "!", "I", "1l", "il.", "i."}


def _parse_vergoelst(text, zeilen):
    r = {"warnungen": [], "positionen": [], "lieferant": "Vergölst GmbH", "empfaenger": ""}
    m = re.search(r"Belegnummer\s+([A-Z]?\d{6,})", text)
    r["nummer"] = m.group(1) if m else ""
    m = re.search(r"Beleg-?\s*Datum\D{0,4}(\d{2}\.\d{2}\.(?:\d{4}|\d{2}))", text, re.I)
    d = m.group(1) if m else ""
    if len(d) == 8:
        d = d[:6] + "20" + d[6:]
    r["datum"] = _datum(d) if d else ""
    # Empfänger: Zeilen unter der Absenderzeile bis zur PLZ-Zeile (letzte davor = Straße)
    i0 = next((i for i, z in enumerate(zeilen) if re.search(r"HAMMERSTEINPLATZ.*UELZEN", z, re.I)), -1)
    if i0 >= 0:
        teile = []
        for z in zeilen[i0 + 1:i0 + 7]:
            z = re.split(r"\s+(?:==|=—|—|--|LIEFERSCHEIN|Es gelten)", z.rstrip())[0].strip(" -—=")
            if re.match(r"^(?:DE\s+)?\d{5}\s", z) or re.search(r"\s\d{1,3}[a-z]?$", z):      # Straßenzeile bzw. PLZ → Ende des Namens
                break
            if z:
                teile.append(_sauber(z))
        r["empfaenger"] = _sauber(" ".join(teile))[:120]
    i0 = next((i for i, z in enumerate(zeilen) if re.search(r"^\s*Pos\s+Artikel", z)), -1)
    pos, geraten = None, False
    for z in zeilen[i0 + 1:] if i0 >= 0 else zeilen:
        if VG_ENDE.search(z):
            break
        mp = re.match(r"^\s*(\d{1,2})\s+(\S.*?)\s*$", z)
        if mp and int(mp.group(1)) == len(r["positionen"]) + 1:
            rest = mp.group(2)
            menge = None
            mm = re.search(r"\s+(\d+(?:,\d{1,3})?)\s*$", rest)
            if mm:
                menge, rest = float(mm.group(1).replace(",", ".")), rest[:mm.start()]
            else:
                toks = rest.split()
                if len(toks) > 1 and toks[-1] in VG_RAUSCH:
                    menge, rest = 1.0, " ".join(toks[:-1])
                else:
                    menge = 1.0
                geraten = True
            pos = {"pos": len(r["positionen"]) + 1, "edv": "", "artnummer": "", "hersteller": "", "bezeichnung": _sauber(rest),
                   "menge": menge, "einheit": "Stk", "preis": 0.0}
            r["positionen"].append(pos)
            continue
        if pos is None or not z.strip():
            continue
        ma = re.match(r"^\s*(\d{6,})\s+(.*?)\s*$", z)
        if ma and not pos["artnummer"]:
            pos["artnummer"] = ma.group(1)
            her = _sauber(re.sub(r"\(\d+\)", "", ma.group(2)))
            pos["hersteller"] = "" if her.upper() == "DIENSTLEISTUNG" else (her.title() if her.isupper() else her)
        elif re.search(r"[A-Za-zÄÖÜäöü]{3,}", z) and not pos["artnummer"]:
            pos["bezeichnung"] = _sauber(pos["bezeichnung"] + " " + z)
    for p in r["positionen"]:
        if not p["artnummer"]:
            p["artnummer"] = ""
    if geraten:
        r["warnungen"].append("Bei mindestens einer Position war die Menge nicht lesbar – auf 1 gesetzt, bitte prüfen.")
    if r["positionen"]:
        r["warnungen"].append("Auf diesem Lieferschein stehen keine Preise – bitte den Einkaufspreis von Hand eintragen. "
                              "Dienstleistungen (Montage, Entsorgung) kannst du mit × entfernen.")
    else:
        r["warnungen"].append("Keine Positionen erkannt – bitte unten von Hand eintragen.")
    if not r["nummer"]:
        r["warnungen"].append("Keine Lieferschein-Nummer erkannt.")
    return r


# Hatz-Format: "Pos Material Bezeichnung Menge Einzelgewicht Gesamtgewicht", Zeile "X10 000001679203 D-SATZ ZYL-K.1 B40 1 ST 0,165 KG …" – ohne Preis
HATZ_ZEILE = re.compile(r"^(?P<vor>.{0,30}?)(?<![\d])(?P<mat>0{4,}\d{6,9})\s+(?P<rest>.+?)\s+\d+,\d{3}\s*KG\b", re.I)
HATZ_KRUEMEL = re.compile(r"\s(?:\d+S|\w*:|Test|ARS\s?E|ARSON)\s*$")


def _parse_hatz(text, zeilen):
    r = {"warnungen": [], "positionen": [], "lieferant": "Motorenfabrik Hatz GmbH & Co. KG", "empfaenger": ""}
    m = re.search(r"Lieferschein\s*\n?\s*(\d{6,})", text) or re.search(r"Delivery:?\s*(\d{6,})", text)
    r["nummer"] = m.group(1) if m else ""
    m = re.search(r"(\d{2}\.\d{2}\.\d{4})", text)
    r["datum"] = _datum(m.group(1)) if m else ""
    i = next((i for i, z in enumerate(zeilen) if re.search(r"Im\s+R\S{1,2}tzen", z)), -1)
    if i >= 2:
        teile = [re.sub(r"\s+[:;|]?\s*\d?\s*[a-z]{0,3}$", "", zeilen[j].strip()) for j in (i - 2, i - 1)]
        r["empfaenger"] = _sauber(" ".join(teile).replace("StraRen", "Straßen").replace("Stra&en", "Straßen"))[:120]
    for z in zeilen:
        mz = HATZ_ZEILE.match(z)
        if not mz:
            continue
        nrs = re.findall(r"\d{2,6}", mz.group("vor"))
        pos = int(nrs[-1]) if nrs else (len(r["positionen"]) + 1) * 10
        if pos >= 900000 or re.search(r"karton|palette|verpackung", mz.group("rest"), re.I):          # 900001 = Verpackung
            continue
        rest = " " + mz.group("rest")
        mm = re.search(r"\s(\d{1,3})\s*ST\b\s*$", rest, re.I)
        if mm:
            menge, bez = float(mm.group(1)), _sauber(rest[:mm.start()])
        else:                                                       # Menge von der Texterkennung zerhackt („ARS E“, „LESH:“, „12S“)
            menge, bez = None, _sauber(HATZ_KRUEMEL.sub("", rest))
        r["positionen"].append({"pos": pos, "artnummer": mz.group("mat")[-8:], "hersteller": "Hatz", "bezeichnung": bez,
                                "menge": menge, "einheit": "Stk", "preis": 0.0, "material": mz.group("mat")})
    if not r["positionen"]:
        r["warnungen"].append("Keine Positionen erkannt – bitte unten von Hand eintragen.")
    r["warnungen"].append("Auf diesem Lieferschein stehen keine Preise – bitte den Einkaufspreis von Hand eintragen.")
    if not r["nummer"]:
        r["warnungen"].append("Keine Lieferschein-Nummer erkannt.")
    return r


def parse_text(text):
    zeilen = [z.rstrip() for z in text.splitlines()]
    if VERGOELST_KOPF.search(text) and VERGOELST_NAME.search(text) and re.search(r"Belegnummer", text):
        return _parse_vergoelst(text, zeilen)
    if WINKLER_KOPF.search(text) and re.search(r"winkler", text, re.I):
        return _parse_winkler(text, zeilen)
    if re.search(r"MOTORENFABRIK\s+HATZ|hatz-diesel", text, re.I) and re.search(r"\b0{4,}\d{6,9}\b", text):
        return _parse_hatz(text, zeilen)
    r = {"warnungen": [], "positionen": []}
    m = re.search(r"Nummer\s*(?:\([^)]{0,3}\))?\s*[:;.]\s*(\d{5,})", text) or re.search(r"Lieferschein(?:\s*-?\s*Nr\.?)?\D{0,12}(\d{5,})", text, re.I)
    granit = bool(GRANIT_KOPF.search(text))
    if granit:
        m = re.search(r"Packst\w*nummer\s+(\d{6,})", text) or m
    if not m:
        m = re.search(r"Nummer\s+(\d{6,})", text)
    r["nummer"] = m.group(1) if m else ""
    m = (re.search(r"Datum\s*-\s*Zeit\D{0,8}(\d{2}\.\d{2}\.\d{4})", text) or re.search(r"Lieferdatum\D{0,10}(\d{2}\.\d{2}\.\d{4})", text)
         or re.search(r"(\d{2}\.\d{2}\.\d{4})", text))
    if m:
        r["datum"] = _datum(m.group(1))
    else:                                       # Datum von der Texterkennung zerlegt ("10:.11,2026")
        m = re.search(r"Datum\D{0,20}?(\d{2})\D{1,3}(\d{2})\D{1,3}(20\d{2})", text)
        r["datum"] = _datum(f"{m.group(1)}.{m.group(2)}.{m.group(3)}") if m else ""
    lieferant = ""
    for z in zeilen:
        if "Postfach" in z or re.search(r"\b(GmbH|KG|AG|OHG|e\.K\.)\b", z) and re.search(r"[+·•»]", z):
            lieferant = _sauber(re.split(r"\s[+·•»]\s|\s[-–]\s*Postfach", z)[0]).replace("HEIL&", "HEIL &")
            break
    if not lieferant and re.search(r"BOMAG", text):
        lieferant = "BOMAG GmbH"
    if not lieferant and granit:
        lieferant = "Wilhelm Fricke SE (GRANIT)"
    r["lieferant"] = lieferant
    i0 = next((i for i, z in enumerate(zeilen) if re.search(r"^\s*Pos\.?\s", z)), -1)
    # Empfänger: Zeilen nach der Absenderzeile bis zur PLZ-Zeile (letzte Zeile davor = Straße)
    start = next((i for i, z in enumerate(zeilen) if lieferant and lieferant.split()[0] in z and "Postfach" in z), -1) + 1
    empf = []
    for z in zeilen[start:start + 8]:
        if re.match(r"^\s*\d{5}\s", z):
            break
        if re.match(r"^\s*(Telefon|Tel\.?|Fax)\b", z, re.I) or re.search(r"E-?Mail:", z, re.I):
            z = re.sub(r"^.*?@\S+\s*\S{0,3}\s*", "", z) if "@" in z else ""
            if not z.strip():
                continue
        if z.strip():
            empf.append(_sauber(re.sub(r"\s+[a-zäöü]$", "", re.sub(r"[‘’'.,]+\s*$", "", z.rstrip()))))   # OCR-Krümel am Zeilenende weg
    if len(empf) >= 2:
        empf = empf[:-1]              # Straße weglassen
    r["empfaenger"] = _sauber(re.sub(r"\s+[;:,]\s", " ", " ".join(empf).replace("StraSen", "Straßen").replace("Stra&en", "Straßen").replace("StraRen", "Straßen")))[:120] if start else ""

    bomag = bool(BOMAG_KOPF.search(text))
    if bomag:
        i0 = next((i for i, z in enumerate(zeilen) if BOMAG_KOPF.search(z)), i0)
        if not r["empfaenger"]:
            for i, z in enumerate(zeilen):
                if re.match(r"^\s*\d{5}\s", z) and i > 0:
                    vor = [_sauber(re.sub(r"\s*Lieferschein\s*$", "", x)) for x in zeilen[max(0, i - 3):i - 1] if x.strip()]
                    r["empfaenger"] = _sauber(" ".join(vor[:1]))[:120]
                    break
    if granit:
        i0 = next((i for i, z in enumerate(zeilen) if GRANIT_KOPF.search(z)), i0)
        if not r["empfaenger"]:
            erste = next((_sauber(z) for z in zeilen if re.match(r"^\s*Dieter|^\s*\S.*(Tiefbau|GmbH)", z) and "|" not in z), "")
            rest = next((_sauber(re.sub(r"\s*Packst.*$", "", z)) for z in zeilen if re.match(r"^\s*GmbH", z)), "")
            r["empfaenger"] = _sauber(f"{erste} {rest}")[:120]
    eg = next((i for i, z in enumerate(zeilen) if EGGERS_KOPF.match(z)), -1)
    if eg >= 0:
        i0 = eg
        if not r["lieferant"]:
            m = re.search(r"Firma\s+([^,\n]+?)\s*,", text)
            r["lieferant"] = _sauber(m.group(1)) if m else ""
        if not r["empfaenger"]:
            kopf = []
            for z in zeilen:
                if re.search(r"LIEFERSCHEIN", z) or re.match(r"^\s*\d{5}\s", z):
                    break
                if z.strip():
                    kopf.append(_sauber(z))
            r["empfaenger"] = _sauber(" ".join(kopf[:-1] if len(kopf) >= 2 else kopf))[:120]

    pos = None
    for z in zeilen[i0 + 1 if i0 >= 0 else 0:]:
        if ENDE.search(z):
            break
        mg = GRANIT.match(z) if granit else None
        if mg:
            pos = {"pos": int(mg.group("pos")), "edv": "", "artnummer": mg.group("art"), "hersteller": "GRANIT",
                   "bezeichnung": _sauber(mg.group("bez")), "menge": float(mg.group("menge").replace(",", ".")),
                   "einheit": EINHEITEN.get(mg.group("einh").lower(), mg.group("einh")),
                   "preis": float(mg.group("preis").replace(".", "").replace(",", ".")) if mg.group("preis") else 0.0}
            r["positionen"].append(pos)
            continue
        if granit and pos is not None and re.fullmatch(r"\s*\d{5,}\s*", z):     # HTN-Nummer unter der Position
            continue
        mb = BOMAG.match(z) if bomag else None
        if mb:
            art = (mb.group("mitte").split() or [""])[-1]
            art = art if re.fullmatch(r"\d{5,}", art) else ""
            pos = {"pos": int(mb.group("pos")), "edv": "", "artnummer": art, "hersteller": "BOMAG",
                   "bezeichnung": _sauber(mb.group("bez")), "menge": float(mb.group("menge").replace(",", ".")),
                   "einheit": EINHEITEN.get(mb.group("einh").lower(), mb.group("einh")), "preis": 0.0}
            r["positionen"].append(pos)
            continue
        me = EGGERS.match(z) if eg >= 0 else None
        if me:
            n = len(r["positionen"]) + 1
            pos = {"pos": n, "edv": "", "artnummer": me.group("art"), "hersteller": "", "bezeichnung": _sauber(me.group("bez")),
                   "menge": float(me.group("menge").replace(",", ".")),
                   "einheit": EINHEITEN.get(me.group("einh").lower(), me.group("einh")), "preis": 0.0}
            r["positionen"].append(pos)
            continue
        m = KOPF.match(z) or KOPF_TOL.match(z)
        if m:
            posnr = int(re.sub(r"\D", "", m.group("pos").replace("O", "0").replace("o", "0")) or 0)
            edv = re.sub(r"\s*[:;,\-/]{1,2}\s*|\s+", ".", m.group("edv") or "") if m.group("edv") else ""
            pe = m.group("pe") or ""
            preis = float(m.group("preis").replace(".", "").replace(",", "."))
            if pe.isdigit() and int(pe) > 1:
                preis = preis / int(pe)
            rest = m.group("rest")
            mm = MENGE.search(rest)
            if mm:
                menge, einheit, mitte = float(mm.group("menge").replace(",", ".")), mm.group("einheit"), rest[:mm.start()]
            else:                         # Menge/Einheit von der Texterkennung nicht lesbar
                erst = rest.split()[0] if rest.split() else ""
                menge, einheit, mitte = 1.0, "St", (erst if erst.isalpha() and len(erst) >= 2 else "")
                r["warnungen"].append(f"Pos. {posnr}: Menge nicht lesbar – auf 1 gesetzt, bitte prüfen.")
            pos = {"pos": posnr, "edv": edv, "artnummer": m.group("art"),
                   "hersteller": _hersteller(mitte), "bezeichnung": "", "menge": menge,
                   "einheit": EINHEITEN.get(einheit.lower().rstrip("."), einheit), "preis": round(preis, 4)}
            r["positionen"].append(pos)
        elif pos is not None and z.strip() and not re.match(r"^\W*$", z):
            z = PACKUNG.sub("", re.sub(r"\s+\d$", "", LAGERORT.sub("", z)))   # einzelne Ziffer am Ende = Handschrift-Krümel
            #                    # Lagerort (z. B. A17-06-003) gehört nicht zur Bezeichnung
            if z.strip():
                pos["bezeichnung"] = _sauber((pos["bezeichnung"] + " " + z))
    for p in r["positionen"]:
        if not p["bezeichnung"]:
            p["bezeichnung"] = p["hersteller"] or p["artnummer"]
    if (eg >= 0 or bomag or (granit and all(p["preis"] == 0 for p in r["positionen"]))) and r["positionen"]:
        r["warnungen"].append("Auf diesem Lieferschein stehen keine Preise – bitte den Einkaufspreis von Hand eintragen.")
    if not r["positionen"]:
        r["warnungen"].append("Keine Positionen erkannt – bitte unten von Hand eintragen.")
    if not r["nummer"]:
        r["warnungen"].append("Keine Lieferschein-Nummer erkannt.")
    return r


def _worte(t):
    return len(re.findall(r"[A-Za-zÄÖÜäöüß]{4,}", t))


def _lage_punkte(img):
    """Wie gut lässt sich das (verkleinerte) Bild lesen? Summe der Wortsicherheiten – nur die richtige Lage liest sich sicher."""
    import csv, os, subprocess, tempfile
    k = img.copy()
    k.thumbnail((1100, 1100))
    with tempfile.TemporaryDirectory() as d:
        pf = os.path.join(d, "s.png")
        k.convert("L").save(pf)
        p = subprocess.run(["tesseract", pf, os.path.join(d, "o"), "--psm", "6", "-l", "deu", "tsv"], capture_output=True, text=True, timeout=120)
        if p.returncode != 0:
            p = subprocess.run(["tesseract", pf, os.path.join(d, "o"), "--psm", "6", "tsv"], capture_output=True, text=True, timeout=120)
        try:
            rows = list(csv.DictReader(open(os.path.join(d, "o.tsv"), encoding="utf-8"), delimiter="\t", quoting=csv.QUOTE_NONE))
        except OSError:
            return 0
    return sum(float(r["conf"]) for r in rows if (r.get("text") or "").strip().__len__() >= 3 and float(r.get("conf") or -1) > 60)


def _schiefe_winkel(img):
    """Neigung der Textzeilen in Grad (Projektionsprofil: bei geraden Zeilen sind die Zeilensummen am ungleichmäßigsten)."""
    import numpy as np
    from PIL import Image
    k = img.convert("L")
    k.thumbnail((900, 1400))
    a = np.array(k) < 140
    if a.sum() < 500:
        return 0.0
    def wert(w):
        r = np.array(Image.fromarray((a * 255).astype("uint8")).rotate(w, resample=Image.BILINEAR)) > 100
        z = r.sum(axis=1).astype(float)
        return float(np.var(z))
    grob = max((x * 0.5 for x in range(-12, 13)), key=wert)
    fein = max((grob + x * 0.1 for x in range(-4, 5)), key=wert)
    return fein


def _ocr_gerade(b):
    """Seite lesen; liegt sie gedreht/auf dem Kopf (Einzug, Foto), die beste der vier Lagen nehmen. → (Bild, Text)"""
    import schein_import as si
    punkte = {0: _lage_punkte(b)}
    if punkte[0] < 1500:                                    # sieht schon gut lesbar aus → nicht drehen
        for g in (90, 180, 270):
            punkte[g] = _lage_punkte(b.rotate(g, expand=True, fillcolor=(255, 255, 255)))
        grad = max(punkte, key=punkte.get)
        if grad and punkte[grad] > punkte[0] * 1.5 + 50:
            b = b.rotate(grad, expand=True, fillcolor=(255, 255, 255))
    w = _schiefe_winkel(b)
    if 0.3 <= abs(w) <= 6:                                  # leicht schief eingezogen → geradedrehen
        b = b.convert("RGB").rotate(w, resample=2, expand=False, fillcolor=(255, 255, 255))
    return b, si._ocr_pil(b)


def parse_lieferschein(daten):
    text = pdf_text(daten)
    ocr = False
    if len(text.strip()) < 40:                                 # Scan/Foto ohne Textschicht → Texterkennung über die Seitenbilder
        import schein_import as si
        bilder, _ = si.bilder_aus_datei(daten, "x.pdf")
        paare = [_ocr_gerade(b) for b in bilder]
        bilder = [b for b, _ in paare]
        text = "\n".join(t for _, t in paare)
        ocr = True
        if len(text.strip()) < 40:
            raise ValueError("Es konnte kein Text gelesen werden. Bitte schärfer, gerade und gut ausgeleuchtet fotografieren/scannen.")
    r = parse_text(text)
    if ocr:
        r["ocr_text"] = text
        r["warnungen"].insert(0, "Text per Texterkennung gelesen – bitte alle Werte besonders sorgfältig prüfen.")
        if any(p.get("material") and p["menge"] is None for p in r["positionen"]):
            try:
                import spalten_scan
                mg = spalten_scan.mengen_nach_material(bilder[0])
            except Exception:
                mg = {}
            for p in r["positionen"]:
                if p.get("material") and p["menge"] is None and p["material"] in mg:
                    p["menge"] = mg[p["material"]]
        for p in r["positionen"]:
            if p.get("material") is not None:
                if p["menge"] is None:
                    p["menge"] = 1.0
                    r["warnungen"].append(f"Pos. {p['pos']}: Menge nicht lesbar – auf 1 gesetzt, bitte prüfen.")
                p.pop("material", None)
        if re.search(r"EDV-?\s*Nr", text) and re.search(r"Artikel-?\s*Nr", text):       # Tabelle mit festen Spalten (Heil): spaltenweise lesen
            try:
                import spalten_scan
                gelesen = [p for b in bilder for p in (spalten_scan.lesen(b) or [])]
                kopf = spalten_scan.kopfdaten(bilder[0]) if gelesen else {}
            except Exception:
                gelesen, kopf = [], {}
            if kopf.get("nummer"):
                r["nummer"] = kopf["nummer"]
            if kopf.get("datum"):
                r["datum"] = _datum(kopf["datum"])
            if gelesen:
                r["positionen"], r["warnungen"] = [], [r["warnungen"][0]]
                for p in gelesen:
                    if p["menge"] is None:
                        r["warnungen"].append(f"Pos. {p['pos']}: Menge nicht lesbar – auf 1 gesetzt, bitte prüfen.")
                    if p["preis"] is None:
                        r["warnungen"].append(f"Pos. {p['pos']}: Preis nicht lesbar – bitte eintragen.")
                    r["positionen"].append({"pos": p["pos"], "edv": p["edv"], "artnummer": p["artnummer"], "hersteller": "",
                                            "bezeichnung": p["bezeichnung"] or p["artnummer"], "menge": p["menge"] or 1.0,
                                            "einheit": "Stk", "preis": p["preis"] or 0.0})
    import ki_lesen
    if ki_lesen.konfiguriert() and (ki_lesen.immer() or not r["positionen"]):      # Format unbekannt → Claude liest die Seite
        try:
            import schein_import as si
            bilder, _ = si.bilder_aus_datei(daten, "x.pdf")
            k = ki_lesen.als_ergebnis(ki_lesen.lesen(bilder, text))
            if k["positionen"]:
                for feld in ("nummer", "datum", "lieferant", "empfaenger"):       # Kopfdaten: was die Regeln gefunden haben, bleibt, sonst KI
                    if r.get(feld) and not ki_lesen.immer():
                        k[feld] = r[feld]
                k["ocr_text"] = r.get("ocr_text", "")
                k["warnungen"] = ["Positionen von der KI (Claude) gelesen – bitte alle Werte prüfen."]
                if all(p["preis"] == 0 for p in k["positionen"]):
                    k["warnungen"].append("Auf diesem Lieferschein sind keine Preise erkannt worden – bitte den Einkaufspreis von Hand eintragen.")
                return k
            r["warnungen"].append("Auch die KI-Auswertung hat keine Positionen gefunden.")
        except Exception as ex:
            r["warnungen"].append(f"KI-Auswertung nicht möglich ({str(ex)[:120]}).")
    if any(not p["artnummer"] for p in r["positionen"]):       # Materialnummer fehlt in der Textschicht → Seite per Texterkennung lesen
        try:
            import schein_import as si
            bilder, _ = si.bilder_aus_datei(daten, "x.pdf")
            nummern = []
            for b in bilder:
                o = si._ocr_pil(b)
                i = o.find("Materialnummer")
                nummern += re.findall(r"^\s*(\d{6,10})\s*$", o[i:] if i >= 0 else o, re.M)
            for p, n in zip([p for p in r["positionen"] if not p["artnummer"]], nummern):
                p["artnummer"] = n
        except Exception:
            pass
        if any(not p["artnummer"] for p in r["positionen"]):
            r["warnungen"].append("Materialnummer nicht lesbar – bitte prüfen.")
    return r


def bilder_zu_pdf(bilder_bytes, max_kante=2600):
    """Fotos (Bytes) → ein mehrseitiges PDF (Bytes). Handy-Fotos werden gedreht und verkleinert."""
    import io
    from PIL import Image, ImageOps
    seiten = []
    for b in bilder_bytes:
        im = ImageOps.exif_transpose(Image.open(io.BytesIO(b))).convert("RGB")
        if max(im.size) > max_kante:
            im.thumbnail((max_kante, max_kante))
        seiten.append(im)
    if not seiten:
        raise ValueError("Kein Bild übergeben.")
    out = io.BytesIO()
    seiten[0].save(out, "PDF", save_all=True, append_images=seiten[1:], resolution=200.0)
    return out.getvalue()
