"""Filterlager: Filter fotografieren → Nummer per Texterkennung (Tesseract, kostenlos/offline) → Lagerliste.
Dazu: Auswertung, welche Filter in den Nachweisen noch vorkommen (nie / lange nicht gebraucht)."""
import io
import os
import re
import secrets
import time

# Typische Filter-Nummern (Mann, Mahle/Knecht, Bosch, Hengst, Filtron, Purflux, Hatz …)
MUSTER = [
    r"\b(?:OC|OX|KL|KX|LX|LAK|LA|AP|FP|LS|LC)\s?\d{1,4}(?:\s?/\s?\d{1,2})?(?:\s?(?:D\d?|ECO)\b)?",     # Mahle/Knecht „OX 123D“, „KL 99/1“
    r"\b(?:C|CF|CS|CP|CU|CUK|CK|H|HD)\s?\d{2,3}\s\d{3}(?:\s?/\s?\d{1,2})?(?:\s?[xyznhk]\b)?",   # Mann „C 34 540/1“
    r"\b(?:HU|W|WK|WP|WD|C|CU|CUK|CF|CS|CP|PU|H|HD|MD|FP|LC|LA|LAK|LS|OC|OX|KL|KX|LX|AP|AK|FB|CK)\s?\d{2,4}(?:\s?/\s?\d{1,3})?(?:\s?[xyznhk]\b)?",
    r"\b0\s?\d{3}\s?\d{3}\s?\d{3}\b",                 # Bosch 0 451 103 336
    r"\bF\s?026\s?\d{3}\s?\d{3}\b", r"\b[PNSF]\s?\d{4}\b",
    r"\b[EA]\s?\d{2,4}\s?[A-Z]{1,2}(?:\s?D\d{2,3})?\b",  # Hengst E123H / A1234L
    r"\b[A-Z]{1,4}[-]?\d{3,8}[A-Z]{0,3}\b",           # allgemein: 1–4 Buchstaben + Ziffern
    r"\b\d{2}[\s.]?\d{3}[\s.]?\d{3}\b",                  # 8-stellige Teilenummern (Hatz: 01679203)
]
UNSINN = re.compile(r"^(?:\d{1,3}|20\d{2}|MADE|EURO|ISO|DIN|LKW|PKW)$", re.I)


def norm(a):
    return re.sub(r"[^A-Z0-9]", "", (a or "").upper())


def ordner(db_pfad):
    o = os.path.join(os.path.dirname(db_pfad) or ".", "filterfotos")
    os.makedirs(o, exist_ok=True)
    return o


def foto_speichern(roh, ziel_ordner, prefix=""):
    """Handy-Foto → gedrehtes, verkleinertes JPEG + Vorschaubild. Gibt den Dateinamen zurück."""
    from PIL import Image, ImageOps
    im = ImageOps.exif_transpose(Image.open(io.BytesIO(roh))).convert("RGB")
    im.thumbnail((1600, 1600))
    name = f"{prefix}{secrets.token_hex(8)}.jpg"
    im.save(os.path.join(ziel_ordner, name), "JPEG", quality=82)
    kl = im.copy()
    kl.thumbnail((360, 360))
    kl.save(os.path.join(ziel_ordner, "k_" + name), "JPEG", quality=75)
    return name


def aufraeumen(ziel_ordner, max_alter=86400):
    jetzt = time.time()
    for f in os.listdir(ziel_ordner):
        if f.startswith(("tmp_", "k_tmp_")):
            p = os.path.join(ziel_ordner, f)
            try:
                if jetzt - os.path.getmtime(p) > max_alter:
                    os.unlink(p)
            except OSError:
                pass


def text_lesen(pfad):
    """Beschriftung auf Filter/Karton lesen: mehrere Bildvarianten, damit helle, dunkle und spiegelnde Etiketten klappen."""
    from PIL import Image, ImageOps
    import schein_import as si
    im = Image.open(pfad).convert("L")
    varianten = [im, ImageOps.autocontrast(im, cutoff=2), ImageOps.invert(ImageOps.autocontrast(im, cutoff=2))]
    teile = []
    for v in varianten:
        for psm in ("11", "6"):
            try:
                teile.append(si._ocr_pil(v.convert("RGB"), psm))
            except Exception:
                pass
    return "\n".join(teile)


def kandidaten(text, max_n=8):
    """Mögliche Teilenummern aus dem Text, die wahrscheinlichsten zuerst (bekannte Filter-Muster vor allgemeinen)."""
    gefunden, gesehen = [], set()
    for rang, m in enumerate(MUSTER):
        for t in re.finditer(m, text.replace("\n", " "), re.I):
            s = re.sub(r"\s+", " ", t.group(0)).strip(" -.")
            k = norm(s)
            if len(k) < 4 or k in gesehen or UNSINN.match(k) or not re.search(r"\d", k):
                continue
            gesehen.add(k)
            gefunden.append((rang, -len(k), s))
    gefunden.sort()
    # Dubletten, die nur Teilstrings voneinander sind, nach hinten
    ergebnis = []
    for _, _, s in gefunden:
        if not any(norm(s) in norm(e) and norm(s) != norm(e) for e in ergebnis):
            ergebnis.append(s)
    return ergebnis[:max_n]


def hersteller_raten(text):
    t = text.upper()
    for name, muster in (("Mann-Filter", r"MANN[\s-]*FILTER|MANN\+HUMMEL"), ("Mahle", r"MAHLE|KNECHT"), ("Bosch", r"\bBOSCH\b"),
                         ("Hengst", r"HENGST"), ("Filtron", r"FILTRON"), ("Purflux", r"PURFLUX"), ("Fram", r"\bFRAM\b"),
                         ("Hatz", r"\bHATZ\b"), ("Donaldson", r"DONALDSON"), ("Fleetguard", r"FLEETGUARD"), ("Baldwin", r"BALDWIN"),
                         ("Sofima", r"SOFIMA"), ("UFI", r"\bUFI\b"), ("Champion", r"CHAMPION"), ("Hifi", r"HIFI"), ("Wix", r"\bWIX\b")):
        if re.search(muster, t):
            return name
    return ""


def art_art(nr, text=""):
    """Grobe Filterart aus Nummer/Text (nur Vorschlag): Öl-, Luft-, Kraftstoff-, Innenraum-Filter."""
    t = (text + " " + nr).upper()
    k = norm(nr)
    if re.search(r"ÖL|OEL|\bOIL\b|HUILE", t) or re.match(r"(HU|W|OC|OX|PH)\d", k):
        return "Ölfilter"
    if re.search(r"INNENRAUM|POLLEN|CABIN", t) or re.match(r"(CUK|CU)\d", k):
        return "Innenraumfilter"
    if re.search(r"LUFT|\bAIR\b", t) or re.match(r"(C|CF|LX|LA|A)\d", k):
        return "Luftfilter"
    if re.search(r"KRAFTSTOFF|DIESEL|\bFUEL\b|\bGAS", t) or re.match(r"(WK|PU|KL|KX|FP|P)\d", k):
        return "Kraftstofffilter"
    return ""


def nutzung(positionen, filter_zeilen):
    """positionen: Zeilen mit nachweis_id, artnummer, bezeichnung, menge, datum, fahrzeug_id, nachweis_id.
    Rückgabe: {filter_id: {"anzahl": n, "zuletzt": 'YYYY-MM-DD', "liste": [(datum, nachweis_id, fahrzeug_id, menge)]}}"""
    idx = [(p, norm(p["artnummer"]), norm(p["bezeichnung"])) for p in positionen]
    out = {}
    for f in filter_zeilen:
        k = norm(f["artnummer"])
        liste = []
        if len(k) >= 4:
            for p, na, nb in idx:
                if na == k or (len(k) >= 5 and (k in na or k in nb)):
                    liste.append((p["datum"] or "", p["nachweis_id"], p["fahrzeug_id"], p["menge"]))
        liste.sort(reverse=True)
        out[f["id"]] = {"anzahl": len(liste), "zuletzt": liste[0][0] if liste else "", "liste": liste}
    return out


def gleich(a, b):
    """Ist das dieselbe Teilenummer, nur anders geschrieben? Leerzeichen/Striche egal, Herstellerzusatz vorn („MANN W 712/52“)
    und angehängter Buchstabe x/y/z (Mann „HU 945/2 x“) zählen nicht als Unterschied. „W 712/5“ und „W 712/52“ bleiben verschieden."""
    x, y = norm(a), norm(b)
    if len(x) < 3 or len(y) < 3:
        return False
    if x == y or x.lstrip("0") == y.lstrip("0"):
        return True
    def ohne_suffix(k):
        return k[:-1] if len(k) > 4 and k[-1] in "XYZ" and k[-2].isdigit() else k
    if ohne_suffix(x) == ohne_suffix(y):
        return True
    kurz, lang = sorted((x, y), key=len)
    return len(kurz) >= 5 and lang.endswith(kurz) and not lang[-len(kurz) - 1:-len(kurz)].isdigit()


def gruppen(zeilen):
    """Lagereinträge, die dieselbe Nummer in anderer Schreibweise tragen → Liste von Gruppen (je mind. 2 Einträge)."""
    gruppen, belegt = [], set()
    for i, a in enumerate(zeilen):
        if i in belegt:
            continue
        g = [a]
        for j in range(i + 1, len(zeilen)):
            if j not in belegt and gleich(a["artnummer"], zeilen[j]["artnummer"]):
                g.append(zeilen[j]); belegt.add(j)
        if len(g) > 1:
            gruppen.append(g)
    return gruppen
