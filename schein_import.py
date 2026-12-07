"""Fahrzeugschein (Zulassungsbescheinigung Teil I) auslesen: PDF mit Text, PDF-Scan oder Foto (per Tesseract-Texterkennung)."""
import io
import os
import re
import shutil
import subprocess
import tempfile
from datetime import datetime

KRAFTSTOFF = {"diesel": "Diesel", "benzin": "Benzin", "elektro": "Elektro", "hybrid": "Hybrid", "gas": "Erdgas (CNG)",
              "lpg": "Autogas (LPG)", "wasserstoff": "Wasserstoff"}


def ocr_verfuegbar():
    return shutil.which("tesseract") is not None


def _tesseract(pfad, psm="6", whitelist=None):
    if not ocr_verfuegbar():
        raise ValueError("Texterkennung (Tesseract) ist nicht installiert – Container neu bauen: docker compose up -d --build")
    for lang in (("eng", "deu") if whitelist else ("deu", "eng")):      # Zeichenvorrat-Felder getestet mit eng
        cmd = ["tesseract", pfad, "stdout", "-l", lang, "--psm", psm]
        if whitelist:
            cmd += ["-c", "tessedit_char_whitelist=" + whitelist]
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        if p.returncode == 0:
            return p.stdout
    return ""


def _ocr_pil(img, psm="6", whitelist=None):
    with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as f:
        img.save(f, "PNG")
    try:
        return _tesseract(f.name, psm, whitelist)
    finally:
        os.unlink(f.name)


def bilder_aus_datei(daten, name):
    """Liefert (Bilder, Text): Bilder aus Foto/Scan bzw. eingebettete Scan-Bilder im PDF, dazu die vorhandene PDF-Textschicht."""
    from PIL import Image
    if os.path.splitext(name)[1].lower() == ".pdf":
        from pypdf import PdfReader
        r = PdfReader(io.BytesIO(daten))
        text = "\n".join((s.extract_text() or "") for s in r.pages)
        bilder = []
        for s in r.pages:
            for img in s.images:
                try:
                    bilder.append(Image.open(io.BytesIO(img.data)).convert("RGB"))
                except Exception:
                    pass
        return bilder, text
    from PIL import ImageOps
    return [ImageOps.exif_transpose(Image.open(io.BytesIO(daten))).convert("RGB")], ""


# --- Feldweise Erkennung: Lage der Felder auf der Zulassungsbescheinigung Teil I (Anteile der Kartenfläche) ---
REF_W, REF_H, REF_Y = 1100.0, 545.0, 22.0         # Referenz-Koordinaten (Karte 1100 x 545)
FELDER = {   # Name: (x0, y0, x1, y1, Varianten Skalierung/Schwelle, Zeichenvorrat, psm)
    "fin": ((355, 83, 615, 99), [(3, 110), (3, 130), (3, 140), (3, 160), (3, 175), (2, 130), (2, 160)], "ABCDEFGHJKLMNPRSTUVWXYZ0123456789", "7"),
    "kennzeichen": ((32, 255, 290, 282), [(3, 130), (3, 150), (3, 170), (2, 140), (3, None)], "ABCDEFGHIJKLMNOPQRSTUVWXYZÄÖÜ0123456789 -", "7"),
    "erstzulassung": ((353, 36, 490, 58), [(3, None), (2, 150)], "0123456789.", "7"),
    "hsn": ((497, 36, 572, 58), [(3, None), (2, 150)], "0123456789", "7"),
    "tsn": ((585, 36, 705, 58), [(3, None), (2, 150)], "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789", "7"),
    "marke": ((355, 104, 470, 122), [(3, None), (3, 140), (3, 160), (2, 150)], None, "7"),
    "modell": ((353, 212, 705, 234), [(3, None), (3, 140), (2, 150)], None, "7"),
    "kraftstoff": ((353, 346, 520, 368), [(3, None), (2, 150)], None, "7"),
    "hubraum": ((585, 368, 705, 390), [(3, None), (2, 150)], "0123456789", "7"),
    "kw": ((865, 36, 1020, 58), [(3, None), (2, 150)], "0123456789/", "7"),
}


def _karte(img):
    """Findet die farbige Fläche der Zulassungsbescheinigung im Bild: (x0, y0, x1, y1) oder None."""
    import numpy as np
    a = np.array(img.convert("RGB")).astype(int)
    farbig = (a.max(axis=2) - a.min(axis=2)) > 12
    zeilen = np.where(farbig.mean(axis=1) > 0.3)[0]
    if len(zeilen) < 50:
        return None
    y0, y1 = int(zeilen.min()), int(zeilen.max())
    spalten = np.where(farbig[y0:y1 + 1].mean(axis=0) > 0.3)[0]
    if len(spalten) < 50:
        return None
    x0, x1 = int(spalten.min()), int(spalten.max())
    w, h = x1 - x0, y1 - y0
    return (x0, y0, x1, y1) if w > 500 and 1.4 < w / max(h, 1) < 2.6 else None


def _abstimmung(kandidaten, gueltig):
    """Wertet mehrere Erkennungsversuche aus: gleich lange gültige Treffer werden Zeichen für Zeichen per Mehrheit zusammengeführt."""
    ok = [k for k in kandidaten if k and gueltig(k)]
    if not ok:
        return ""
    haeufigste = max(set(len(k) for k in ok), key=lambda n: sum(1 for k in ok if len(k) == n))
    gleich = [k for k in ok if len(k) == haeufigste]
    return "".join(max(set(z), key=z.count) for z in zip(*gleich))


def _feldweise(img):
    from concurrent.futures import ThreadPoolExecutor
    from PIL import Image, ImageOps
    karte = _karte(img)
    if not karte:
        return {}
    x0, y0, x1, y1 = karte
    w, h = x1 - x0, y1 - y0
    grau = img.convert("L")

    def lies(name, box, skala, schwelle, wl, psm):
        fx0, fy0, fx1, fy1 = box
        b = tuple(int(v) for v in (x0 + fx0 / REF_W * w, y0 + (fy0 - REF_Y) / REF_H * h,
                                   x0 + fx1 / REF_W * w, y0 + (fy1 - REF_Y) / REF_H * h))
        c = grau.crop(b)
        c = ImageOps.autocontrast(c.resize((c.width * skala, c.height * skala), Image.LANCZOS), cutoff=2)
        if schwelle:
            c = c.point(lambda p: 255 if p > schwelle else 0)
        c = ImageOps.expand(c, border=20, fill=255)
        return name, re.sub(r"[|\[\]{}_~]", " ", _ocr_pil(c, psm, wl)).strip()

    auftraege = [(n, box, sk, sw, wl, psm) for n, (box, var, wl, psm) in FELDER.items() for sk, sw in var]
    roh = {n: [] for n in FELDER}
    with ThreadPoolExecutor(4) as ex:
        for n, t in ex.map(lambda a: lies(*a), auftraege):
            roh[n].append(t)

    f, unsicher = {}, []
    fin = _abstimmung([re.sub(r"\s", "", t) for t in roh["fin"]], lambda t: re.fullmatch(r"[A-HJ-NPR-Z0-9]{17}", t))
    if fin:
        f["fin"] = fin
        if len({re.sub(r"\s", "", t) for t in roh["fin"] if re.fullmatch(r"[A-HJ-NPR-Z0-9]{17}", re.sub(r"\s", "", t))}) > 1:
            unsicher.append("fin")           # Versuche waren sich nicht einig (z. B. 6 / G)
    kz = _abstimmung([re.sub(r"\s+", " ", t).strip() for t in roh["kennzeichen"]],
                     lambda t: re.fullmatch(r"[A-ZÄÖÜ]{1,3} [A-Z]{1,2} ?\d{1,4}[HE]?", t))
    if kz:
        f["kennzeichen"] = re.sub(r"^([A-ZÄÖÜ]{1,3}) ([A-Z]{1,2}) ?(\d)", r"\1-\2 \3", kz)
        if len({re.sub(r"\s+", " ", t).strip() for t in roh["kennzeichen"]}) > 1:
            unsicher.append("kennzeichen")
    for t in roh["erstzulassung"]:
        m = re.search(r"(\d{2})\.(\d{2})\.(\d{4}|\d{2})", t)
        if m:
            j = m.group(3) if len(m.group(3)) == 4 else str((2000 if int(m.group(3)) <= datetime.now().year % 100 else 1900) + int(m.group(3)))
            d = _datum(f"{m.group(1)}.{m.group(2)}.{j}")
            if d:
                f["erstzulassung"] = d
                break
    hsn = _abstimmung([re.sub(r"\D", "", t) for t in roh["hsn"]], lambda t: len(t) == 4)
    if hsn:
        f["hsn"] = hsn
    tsn = _abstimmung([re.sub(r"[^A-Z0-9]", "", t) for t in roh["tsn"]], lambda t: len(t) == 3)
    if tsn:
        f["tsn"] = tsn
    marken = []
    for t in roh["marke"]:
        m = re.search(r"[A-Za-zÄÖÜäöüß][A-Za-zÄÖÜäöüß\-]{1,24}", t)
        if m and len(m.group(0)) >= 3:
            marken.append(m.group(0).title() if m.group(0).isupper() else m.group(0))
    if marken:
        f["marke"] = max(set(marken), key=lambda x: (marken.count(x), -marken.index(x)))
        if len(set(m.lower() for m in marken)) > 1:
            unsicher.append("marke")
    modelle = []
    for t in roh["modell"]:
        toks = [x for x in re.sub(r"[^A-Za-z0-9ÄÖÜäöüß/.\- ]", " ", t).split() if len(x) > 1 or x.isdigit() or x.isupper()]
        if toks and len(" ".join(toks)) >= 2:
            modelle.append(" ".join(toks))
    if modelle:
        f["modell"] = max(set(modelle), key=lambda x: (modelle.count(x), -modelle.index(x)))
        if len(set(modelle)) > 1:
            unsicher.append("modell")
    for t in roh["kraftstoff"]:
        for k, v in KRAFTSTOFF.items():
            if k in t.lower():
                f["kraftstoff"] = v
        if "kraftstoff" in f:
            break
    hub = _abstimmung([re.sub(r"\D", "", t) for t in roh["hubraum"]], lambda t: 2 <= len(t) <= 5)
    if hub:
        f["hubraum"] = int(hub)
    for t in roh["kw"]:
        m = re.search(r"(\d{1,3})\s*/\s*\d{3,4}", t)
        if m:
            f["kw"] = int(m.group(1))
            f["ps"] = round(int(m.group(1)) / 0.73549875)
            break
    f["_unsicher"] = unsicher
    return f


def auslesen(daten, name):
    """Liest einen Fahrzeugschein (PDF/Foto/Scan). Rückgabe: (Felder, Rohtext)."""
    bilder, text = bilder_aus_datei(daten, name)
    felder, roh, unsicher = {}, text, []
    for img in bilder:
        gefunden = _feldweise(img)
        unsicher += gefunden.pop("_unsicher", [])
        felder.update({k: v for k, v in gefunden.items() if k not in felder})
    if not felder or "fin" not in felder:                 # Fallback: Gesamttext (Textschicht bzw. Texterkennung der ganzen Seite)
        if len(text.strip()) < 40 or not parse(text):
            text = "\n".join(_ocr_pil(img) for img in bilder) or text
            roh = text
        for k, v in parse(text).items():
            felder.setdefault(k, v)
    return felder, roh, [k for k in unsicher if k in felder]


def _datum(t):
    try:
        return datetime.strptime(t, "%d.%m.%Y").date().isoformat()
    except ValueError:
        return ""


def parse(text):
    """Liefert {Formularfeld: Wert} für alles, was sicher erkannt wurde."""
    t = text.replace("\r", "")
    f = {}
    m = re.search(r"\b([A-HJ-NPR-Z0-9]{17})\b", t.replace(" ", " "))
    if m:
        f["fin"] = m.group(1)
    m = re.search(r"(?m)^\W{0,3}A\s*[:.]?\s+([A-ZÄÖÜ]{1,3}\s?[-–·.]?\s?[A-Z]{1,2}\s?[-·.]?\s?\d{1,4}\s?[HE]{0,2})\s*$", t)
    if m:
        f["kennzeichen"] = re.sub(r"[·.–]", "-", re.sub(r"\s+", " ", m.group(1)).strip()).replace(" - ", "-")
    m = re.search(r"\bB\s*[:.]?\s*(\d{2}\.\d{2}\.\d{4})", t)
    if m and _datum(m.group(1)):
        f["erstzulassung"] = _datum(m.group(1))
    m = re.search(r"\b2\.1\s*[:.]?\s*(\d{4})\b", t)
    if m:
        f["hsn"] = m.group(1)
    m = re.search(r"\b2\.2\s*[:.]?\s*([A-Z0-9]{3})\b", t)
    if m:
        f["tsn"] = m.group(1)
    m = re.search(r"\bD\.1\s*[:.]?\s*(.+)", t)
    if m:
        f["marke"] = re.sub(r"\s+", " ", m.group(1)).strip().title()
    m = re.search(r"\bD\.3\s*[:.]?\s*(.+)", t) or re.search(r"\bD\.2\s*[:.]?\s*(.+)", t)
    if m:
        f["modell"] = re.sub(r"\s+", " ", m.group(1)).strip()
    m = re.search(r"\bP\.1\s*[:.]?\s*(\d{2,5})\b", t)
    if m:
        f["hubraum"] = int(m.group(1))
    m = re.search(r"\bP\.2\s*[:.]?\s*(\d{1,3})\b", t)
    if m:
        f["kw"] = int(m.group(1))
        f["ps"] = round(int(m.group(1)) / 0.73549875)
    m = re.search(r"\bP\.3\s*[:.]?\s*([A-Za-zÄÖÜäöü/ ]+)", t)
    if m:
        w = m.group(1).lower()
        for k, v in KRAFTSTOFF.items():
            if k in w:
                f["kraftstoff"] = v
                break
    return f
