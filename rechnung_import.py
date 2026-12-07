"""Liest Rechnungs-PDFs aus KFZ-Faktura (PDF mit Text, kein Scan) und liefert die Daten als dict."""
import io
import re
from datetime import datetime

ANREDEN = {"firma", "herr", "frau", "herr/frau", "familie", "eheleute", "herr und frau"}
BETRAG = r"-?(?:\d{1,3}(?:\.\d{3})+|\d+),\d{2}"
DATUM = r"(\d{1,2}\.\d{1,2}\.\d{4})"
LABELS = r"(?:EZ|HSN|TSN|HU|Km-Stand|F\.-Id\.-Nr\.|Marke|Modell|Kennzeichen):"

POSITION = re.compile(
    r"^\s*(?P<pos>\d{1,3})\s{2,}(?P<mitte>.+?)\s{2,}"
    r"(?P<menge>-?(?:\d{1,3}(?:\.\d{3})+|\d+),\d{1,3})"
    r"(?:\s+(?P<einheit>[A-Za-zÄÖÜäöüß][A-Za-zÄÖÜäöüß.%/]*))?"
    r"\s+(?P<ep>" + BETRAG + r")\s*€"
    r"(?:\s+(?P<rabatt>-?[\d.,]+)\s*%)?"
    r"\s+(?P<ges>" + BETRAG + r")\s*€"
    r"(?:\s+\S{1,3})?\s*$")

TABELLENENDE = re.compile(r"Der Betrag|Nettosumme|Zwischensumme|Zahlungsbedingung|Bankname|Gesamtbetrag|MwSt")
KEINE_FORTSETZUNG = re.compile(
    r"Seite \d+ von|Übertrag|Rechnung|Kontakt|Telefon|Bank|IBAN|BIC|BLZ|Konto|Inhaber|Datum|Kunden-Nr|"
    r"Nummer|Bezeichnung|Menge|E-Preis|Ges\. ?Preis|Einh\.")


def _zahl(text):
    return float(text.replace(".", "").replace(",", "."))


def _datum_iso(text):
    try:
        return datetime.strptime(text.strip(), "%d.%m.%Y").date().isoformat()
    except ValueError:
        return ""


def _feld(text, muster):
    m = re.search(muster, text, re.MULTILINE)
    return m.group(1).strip() if m else ""


def _kopfzeile(text, label, ende):
    """Wert hinter 'Label:' bis zur nächsten Spalte (2+ Leerzeichen), einem Folge-Label oder Zeilenende."""
    muster = (r"%s:[ \t]*(?!%s)([^\n]*?)(?=[ \t]{2,}|[ \t]+(?:%s):|[ \t]*\n|[ \t]*$)"
              % (re.escape(label), LABELS, ende))
    return _feld(text, muster)


def pdf_text(daten):
    from pypdf import PdfReader
    seiten = []
    for seite in PdfReader(io.BytesIO(daten)).pages:
        try:
            seiten.append(seite.extract_text(extraction_mode="layout") or "")
        except TypeError:  # ältere pypdf-Version ohne Layout-Modus
            seiten.append(seite.extract_text() or "")
    return "\n".join(seiten)


def _kunde(zeilen):
    """Adressblock links oben: [Anrede], Name(n), Straße, PLZ Ort."""
    start = next((i for i, z in enumerate(zeilen) if " • " in z), -1) + 1
    block = []
    for z in zeilen[start:start + 14]:
        if len(z) - len(z.lstrip()) > 20 or not z.strip():
            continue  # rechte Spalte (Kontakt, Rechnungsdaten) oder Leerzeile
        links = re.split(r"\s{3,}", z.strip())[0]
        if re.match(r"^Rechnung\b", links):
            break
        block.append(links)
        if re.match(r"^\d{5}\s+\S", links):
            break
    if len(block) < 2 or not re.match(r"^\d{5}\s+\S", block[-1]):
        return {}
    plz, ort = block[-1].split(None, 1)
    anrede = ""
    if block and block[0].lower() in ANREDEN:
        anrede = block.pop(0)
    namen = block[:-2] if len(block) >= 3 else block[:-1]
    strasse = block[-2] if len(block) >= 3 else ""
    return {"anrede": anrede, "firma": namen[0] if namen else "", "zusatz": " ".join(namen[1:]),
            "strasse": strasse, "plz": plz, "ort": ort}


def parse_text(text):
    zeilen = text.splitlines()
    r = {"warnungen": []}
    r["rechnung_nr"] = _feld(text, r"Rechnungs-Nr\.?:\s*(\S+)")
    datum = _feld(text, r"(?<![A-Za-z/-])Datum:\s*" + DATUM)
    leistung = _feld(text, r"Leistungsdatum:\s*" + DATUM)
    r["leistungsdatum"] = _datum_iso(leistung)
    r["datum"] = _datum_iso(datum or leistung)      # ursprüngliches Ausstelldatum der Rechnung
    r["rechnungsdatum"] = _datum_iso(datum)

    fin = _feld(text, r"F\.-Id\.-Nr\.:[ \t]*([A-Z0-9]{5,20})\b")
    if not fin:
        fin = _feld(text, r"\b([A-HJ-NPR-Z0-9]{17})\b")
    km = _feld(text, r"Km-Stand:[ \t]*([\d.]+)")
    hu = _feld(text, r"\bHU:[ \t]*(\d{1,2}\.\d{4})")
    ez = _feld(text, r"\bEZ:[ \t]*" + DATUM)
    r["fahrzeug"] = {
        "marke": _kopfzeile(text, "Marke", "HSN"), "modell": _kopfzeile(text, "Modell", "TSN"),
        "kennzeichen": _kopfzeile(text, "Kennzeichen", "EZ|Km-Stand"), "fin": fin,
        "erstzulassung": _datum_iso(ez), "km": int(km.replace(".", "")) if km else 0,
        "hu": (lambda m, j: f"{j}-{int(m):02d}")(*hu.split(".")) if hu else "",
    }
    r["kunde"] = _kunde(zeilen)

    pos, in_tabelle = [], False
    for z in zeilen:
        m = POSITION.match(z)
        if m:
            in_tabelle = True
            teile = [t for t in re.split(r"\s{2,}", m.group("mitte").strip()) if t]
            if len(teile) == 1:
                nummer, bez, beschr = "", teile[0], ""
            else:
                nummer, bez, beschr = teile[0], teile[1], " ".join(teile[2:])
            menge, ges = _zahl(m.group("menge")), _zahl(m.group("ges"))
            ep = _zahl(m.group("ep"))
            if menge and abs(menge * ep - ges) > 0.01:  # Rabatt o. Ä.: effektiven Einzelpreis nehmen
                ep = round(ges / menge, 4)
            pos.append({"pos": int(m.group("pos")), "nummer": nummer, "bezeichnung": bez,
                        "beschreibung": beschr, "menge": menge, "einheit": (m.group("einheit") or "").rstrip("."),
                        "einzelpreis": ep, "gesamt": ges})
        elif in_tabelle and z.strip():
            if TABELLENENDE.search(z):
                in_tabelle = False
            elif pos and not KEINE_FORTSETZUNG.search(z):
                pos[-1]["beschreibung"] = (pos[-1]["beschreibung"] + " " + z.strip()).strip()
    r["positionen"] = pos

    netto = _feld(text, r"Nettosumme:\s*(" + BETRAG + ")")
    brutto = _feld(text, r"Gesamtbetrag:\s*(" + BETRAG + ")")
    r["netto"] = _zahl(netto) if netto else None
    r["brutto"] = _zahl(brutto) if brutto else None
    if not r["rechnung_nr"] and not pos:
        raise ValueError("Keine Rechnung erkannt (weder Rechnungs-Nr. noch Positionen gefunden). "
                         "Gescannte PDFs ohne Text können nicht gelesen werden.")
    if not pos:
        r["warnungen"].append("Keine Positionen erkannt.")
    elif r["netto"] is not None:
        summe = round(sum(p["gesamt"] for p in pos), 2)
        if abs(summe - r["netto"]) > 0.02:
            r["warnungen"].append(f"Die Positionen ergeben {summe:.2f} €, die Rechnung nennt aber "
                                  f"{r['netto']:.2f} € netto – bitte prüfen.")
    if not r["datum"]:
        r["warnungen"].append("Kein Datum erkannt.")
    return r


def parse_rechnung(daten):
    return parse_text(pdf_text(daten))
