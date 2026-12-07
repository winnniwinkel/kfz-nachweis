"""Tabellen mit festen Spalten (z. B. Heil: Pos. | EDV-Nr/Lagerort | Artikel-Nr/Bezeichnung | Menge | ME | gel. | Preis | PE) aus einem Scan lesen:
Kopfzeile per Texterkennung orten, Handschrift in blauer Tinte entfernen, jede Textzeile einzeln und Spalte für Spalte lesen.
Das ist bei Scans mit Handschrift und verrutschten Zeilen deutlich genauer als die ganze Seite auf einmal."""
import csv
import io
import os
import re
import subprocess
import tempfile

import schein_import as si


def _tsv(img):
    with tempfile.TemporaryDirectory() as d:
        pfad = os.path.join(d, "s.png")
        img.save(pfad, "PNG")
        for lang in ("deu", "eng"):
            p = subprocess.run(["tesseract", pfad, os.path.join(d, "o"), "--psm", "6", "-l", lang, "tsv"], capture_output=True, text=True, timeout=120)
            if p.returncode == 0:
                break
        else:
            return []
        rows = list(csv.DictReader(open(os.path.join(d, "o.tsv"), encoding="utf-8"), delimiter="\t", quoting=csv.QUOTE_NONE))
    out = []
    for r in rows:
        t = (r.get("text") or "").strip()
        if t:
            out.append({"t": t, "l": int(r["left"]), "tp": int(r["top"]), "w": int(r["width"]), "h": int(r["height"])})
    return out


def tinte_entfernen(img):
    """Blaue/farbige Handschrift (Kugelschreiber, Marker) weiß machen; schwarzer Druck bleibt."""
    import numpy as np
    from PIL import Image
    a = np.array(img.convert("RGB")).astype(int)
    m = (a[..., 2] - a[..., 0] > 18) & (a[..., 2] - a[..., 1] > 8)
    m2 = m.copy()                               # Rand der Tintenstriche mitnehmen
    for dy in (-2, -1, 0, 1, 2):
        for dx in (-2, -1, 0, 1, 2):
            m2 |= np.roll(np.roll(m, dy, 0), dx, 1)
    a[m2 & (a.sum(axis=2) > 3 * 120)] = 255     # dunkler (schwarzer) Druck bleibt auch unter der Tinte
    g = np.array(Image.fromarray(a.astype("uint8")).convert("L"))
    g[g > 185] = 255                            # Papier-Grau und Geisterstriche weg
    return Image.fromarray(g)


def streifen_entfernen(grau, y0, y1):
    """Senkrechte Scanner-/Falzstreifen im Tabellenbereich weiß machen (Spalten, die fast durchgehend dunkel sind)."""
    import numpy as np
    from PIL import Image
    g = np.array(grau)
    dunkel = (g[y0:y1] < 200).mean(axis=0)
    spalten = np.where(dunkel > 0.5)[0]
    for x in spalten:
        g[y0:y1, max(0, x - 2):x + 3] = 255
    return Image.fromarray(g)


def _baender(grau, x0, x1, y0, y1):
    """Textzeilen als (von, bis)-Bänder in y: Zeilen mit Druckerschwärze, durch Lücken getrennt."""
    import numpy as np
    a = np.array(grau.crop((x0, y0, x1, y1))) < 150
    tinte = a.sum(axis=1) >= 2
    baender, start, leer = [], None, 0
    for i, v in enumerate(tinte):
        if v:
            if start is None:
                start = i
            leer = 0
        elif start is not None:
            leer += 1
            if leer > 7:
                baender.append((start + y0, i - leer + y0 + 1))
                start, leer = None, 0
    if start is not None:
        baender.append((start + y0, len(tinte) + y0 - leer))
    ergebnis = []
    for b1, b2 in baender:                       # zu hohes Band = zwei zusammengelaufene Zeilen (Umlaut-Punkte, Unterlängen) → an der dünnsten Stelle trennen
        if b2 - b1 > 62:
            mitte = tinte[b1 - y0 + 22:b2 - y0 - 22]
            if len(mitte) > 0:
                dicht = a[b1 - y0 + 22:b2 - y0 - 22].sum(axis=1)
                t = b1 + 22 + int(dicht.argmin())
                ergebnis += [(b1, t), (t + 1, b2)]
                continue
        ergebnis.append((b1, b2))
    return [b for b in ergebnis if b[1] - b[0] >= 14]


def _lesen(grau, x0, x1, y0, y1, psm="7", wl=None, pad=6, skal=1):
    from PIL import ImageOps
    c = grau.crop((x0, max(0, y0 - pad), x1, y1 + pad))
    if skal != 1:
        c = c.resize((c.width * skal, c.height * skal))
    return si._ocr_pil(ImageOps.expand(c, border=20, fill=255), psm, wl).strip()


VARIANTEN = [(6, 1), (3, 1), (10, 1), (6, 2), (2, 2), (8, 3)]


def _abstimmen(grau, x0, x1, y0, y1, gueltig, psm="7", wl=None, normal=lambda t: t):
    """Zelle mit mehreren Zuschnitten lesen; häufigstes gültiges Ergebnis gewinnt (None, wenn keins gültig ist)."""
    stimmen = {}
    for pad, skal in VARIANTEN:
        t = normal(_lesen(grau, x0, x1, y0, y1, psm, wl, pad, skal))
        if t and gueltig(t):
            stimmen[t] = stimmen.get(t, 0) + 1
    return max(stimmen, key=lambda k: (stimmen[k], len(k))) if stimmen else None


def _menge_norm(t):
    t = t.strip()
    return "1" if t and not re.sub(r"[lI|i!]", "", t) else re.sub(r"[lI|i!]", "1", t)


def _preis_norm(t):
    t = re.sub(r"[lLIi|!]", "1", t)               # „1“ liest die Texterkennung gern als L/I/l
    return re.sub(r"[^\d,]", "", t.replace(".", ",")).strip(",")


def _art_norm(t):
    return re.sub(r"\s+", " ", t.strip(" _-|.:;'\"~")).strip()


ART_OK = re.compile(r"^[A-Z0-9]{1,6}(?:[ -]?[A-Z0-9/.\-]{1,12}){0,3}$")


def _wort(woerter, muster, ref_y=None):
    treffer = [w for w in woerter if re.match(muster, w["t"], re.I)]
    if not treffer:
        return None
    return treffer[0] if ref_y is None else min(treffer, key=lambda w: abs(w["tp"] - ref_y))     # Kopfzeile = die Treffer auf einer Höhe


def _kopf(w):
    art = _wort(w, r"^Artikel")
    ref = art["tp"] if art else None
    return {k: (art if k == "art" else _wort(w, m, ref)) for k, m in (("pos", r"^Pos\.?$"), ("edv", r"^EDV"), ("art", r"^Artikel"), ("menge", r"^Menge$"),
                                                                      ("me", r"^ME$"), ("preis", r"^Preis$"), ("pe", r"^PE$"))}


def _schiefe(w):
    """Neigung der Kopfzeile in Grad (positiv = rechts tiefer), per Ausgleichsgerade durch die Kopfwörter."""
    import numpy as np
    pts = [(k["l"] + k["w"] / 2, k["tp"] + k["h"] / 2) for k in _kopf(w).values() if k and k["h"] > 20]
    if len(pts) < 4:
        return 0.0
    x, y = np.array(pts).T
    return float(np.degrees(np.arctan(np.polyfit(x, y, 1)[0])))


def _gerade(bild):
    grau = tinte_entfernen(bild)
    w = _tsv(grau)
    winkel = _schiefe(w)
    if 0.12 < abs(winkel) < 6:
        from PIL import Image
        bild = bild.convert("RGB").rotate(winkel, resample=Image.BICUBIC, fillcolor=(255, 255, 255))
        grau = tinte_entfernen(bild)
        w = _tsv(grau)
    return grau, w


def kopfdaten(bild):
    """Lieferschein-Nr. und Datum der Heil-Kopfzone gezielt lesen (Zeile rechts neben „Nummer“ bzw. „Datum“)."""
    grau, w = _gerade(bild)
    out = {}
    for feld, muster, gueltig in (("nummer", r"^Nummer", r"\d{6,10}"), ("datum", r"^Datum", r"\d{2}\.\d{2}\.\d{4}")):
        k = next((x for x in w if re.match(muster, x["t"]) and x["l"] < grau.width * 0.7), None)
        if not k:
            continue
        for pad, skal in ((8, 1), (14, 1), (8, 2)):
            t = _lesen(grau, int(grau.width * 0.55), grau.width - 40, k["tp"] - 4, k["tp"] + k["h"] + 4, "7", None, pad, skal)
            t = t.replace(",", ".").replace(":", ".")
            m = re.search(gueltig, re.sub(r"(?<=\d)\s+(?=\d)", "", t)) if feld == "nummer" else re.search(r"(\d{2})\.(\d{2})\.(20\d{2})", t)
            if m:
                out[feld] = m.group(0)
                break
    return out


def lesen(bild):
    """Gibt [{pos, edv, artnummer, bezeichnung, menge, einheit, preis}] zurück oder None, wenn die Tabelle nicht erkannt wurde."""
    grau = tinte_entfernen(bild)
    w = _tsv(grau)
    winkel = _schiefe(w)
    if 0.12 < abs(winkel) < 6:                  # Scan liegt schief im Einzug → geradedrehen und neu lesen
        from PIL import Image
        bild = bild.convert("RGB").rotate(winkel, resample=Image.BICUBIC, fillcolor=(255, 255, 255))
        grau = tinte_entfernen(bild)
        w = _tsv(grau)
    kopf = _kopf(w)
    if not all(kopf.get(k) for k in ("pos", "edv", "art", "menge", "me", "preis")):
        return None
    ky = kopf["art"]["tp"]
    for k in kopf.values():                    # Kopfzeilen-Wörter müssen auf einer Zeile liegen
        if k and abs(k["tp"] - ky) > 40:
            return None
    pe_l = kopf["pe"]["l"] if kopf["pe"] else kopf["preis"]["l"] + kopf["preis"]["w"] + 200
    sp = {"pos": (kopf["pos"]["l"] - 25, kopf["edv"]["l"] - 15), "edv": (kopf["edv"]["l"] - 10, kopf["art"]["l"] - 15),
          "art": (kopf["art"]["l"] - 15, kopf["menge"]["l"] - 15), "menge": (kopf["menge"]["l"] + 40, kopf["me"]["l"] - 8),
          "preis": (kopf["preis"]["l"] - 70, pe_l - 8)}
    ende = next((x["tp"] for x in w if x["tp"] > ky + 100 and re.match(r"^(Folgeblatt|g[uü]ltigen|Summe|Gesamt|Endsumme)", x["t"], re.I)), grau.height - 50)
    y0 = ky + kopf["art"]["h"] + 40
    grau = streifen_entfernen(grau, y0, ende - 5)
    # Positionen anhand der linken Spalten (Pos. + EDV-Nr) erkennen – die Bezeichnungszeilen stören dort nicht
    links = _baender(grau, sp["pos"][0], sp["edv"][1], y0, ende - 5)
    starts = []
    for b1, b2 in links:
        edv = ""
        for pad, skal in ((6, 1), (10, 1), (6, 2)):
            edv = _lesen(grau, *sp["edv"], b1, b2, "7", "0123456789.,", pad, skal).replace(",", ".")
            if re.fullmatch(r"\d{5}\.\d{5}", edv):
                break
        if re.fullmatch(r"\d{5}\.\d{5}", edv):
            starts.append((b1, b2, edv))
    pos = []
    for n, (b1, b2, edv) in enumerate(starts):
        bis = starts[n + 1][0] - 4 if n + 1 < len(starts) else min(ende - 5, b1 + 170)
        nr = _abstimmen(grau, *sp["pos"], b1, b2, lambda t: t.isdigit(), "7", "0123456789") or str(len(pos) + 1)
        m = _abstimmen(grau, *sp["menge"], b1, b2, lambda t: t.isdigit() and len(t) <= 3, "7", "0123456789lI|i", _menge_norm)
        pr = next((_preis_norm(x["t"]) for x in w if sp["preis"][0] - 70 <= x["l"] and x["l"] + x["w"] <= sp["preis"][1] + 20
                   and b1 - 12 <= x["tp"] <= b2 and re.fullmatch(r"\d{1,6},\d{2}", _preis_norm(x["t"]))), None)
        pr = pr or _abstimmen(grau, *sp["preis"], b1, b2, lambda t: bool(re.fullmatch(r"\d{1,6},\d{2}", t)), "7", "0123456789,.", _preis_norm)
        zeilen = [b for b in _baender(grau, sp["art"][0], sp["art"][1], b1 - 6, bis)]
        a1, a2 = zeilen[0] if zeilen else (b1, b2)
        art = _abstimmen(grau, *sp["art"], a1, a2, lambda t: bool(ART_OK.match(t)) and len(t) >= 4, "7", None, _art_norm) \
            or _art_norm(_lesen(grau, *sp["art"], a1, a2))
        bez = []
        for c1, c2 in zeilen[1:]:
            zeile = _lesen(grau, *sp["art"], c1, c2).strip(" _-|")
            if len(re.findall(r"[A-Za-zÄÖÜäöüß]", zeile)) >= 3 and not re.search(r"Gesch\w*ftsbed|Allgemeinen|www\.", zeile, re.I):
                bez.append(zeile)
        pos.append({"pos": int(nr), "edv": edv, "artnummer": art, "bezeichnung": " ".join(bez),
                    "menge": float(m) if m else None, "preis": float(pr.replace(",", ".")) if pr else None})
    return pos or None


def mengen_nach_material(bild, spaltenkopf=r"^Menge$", bis=r"^Einzelgewicht"):
    """Mengen-Zelle (z. B. „1 ST“) jeder Zeile lesen, die mit einer 12-stelligen Materialnummer beginnt (Hatz). → {material: menge}"""
    grau, w = _gerade(bild)
    km = _wort(w, spaltenkopf)
    kb = _wort(w, bis)
    if not km or not kb:
        return {}
    x0, x1 = km["l"] - 30, kb["l"] - 10
    out = {}
    for x in w:
        if re.fullmatch(r"0{3,}\d{6,9}", x["t"]):
            stimmen = {}
            for pad, skal in VARIANTEN[:4]:
                t = _lesen(grau, x0, x1, x["tp"] - 2, x["tp"] + x["h"] + 2, "7", "0123456789STKGUlI ", pad, skal)
                m = re.search(r"(\d{1,3})\s*(?:ST|S?T|STK|KG|PC)?\s*$", t.strip(), re.I)
                if m:
                    stimmen[m.group(1)] = stimmen.get(m.group(1), 0) + 1
            if stimmen:
                out[x["t"]] = float(max(stimmen, key=stimmen.get))
    return out
