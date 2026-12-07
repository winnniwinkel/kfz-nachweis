"""Wartungsetikett (72 x 42 mm, hochkant gelesen) für den Zebra ZD621.
Layout und ZPL entsprechen dem bisherigen Wartungsetikett-Generator (wartung-etikett.html)."""
import html
import json
import math
import os
import re
import socket
import unicodedata
from datetime import datetime

LEFT = ["Motorölfilter", "Luftfilter", "Motoröl", "Getriebeöl"]
RIGHT = ["Dieselfilter", "Hydraulikfilter", "Hydrauliköl"]
W = 850                 # Seitenbreite in Punkten (72 mm quer zur Rolle)
CW, CH = 496, 850       # Etikett hochkant gelesen: 42 mm breit, 72 mm hoch
K = CW / 850
DOTS_MM = 300 / 25.4


def _runden(x):
    return int(math.floor(x + 0.5))   # wie JavaScript Math.round


def _einstellung(name, standard):
    try:
        return float(os.environ.get(name, standard))
    except ValueError:
        return float(standard)


def _norm(text):
    t = str(text or "").lower()
    for a, b in {"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss"}.items():
        t = t.replace(a, b)
    t = unicodedata.normalize("NFKD", t)
    return re.sub(r"[^a-z0-9]+", "", "".join(c for c in t if not unicodedata.combining(c)))


def haken_aus_positionen(positionen):
    """Welche Kästchen werden angekreuzt? Erkennung über die Bezeichnungen der Positionen."""
    an = {n: False for n in LEFT + RIGHT}
    for p in positionen:
        t = _norm(re.sub(r"\s*\([^)]*\)\s*$", "", p))      # Artikelnummer in Klammern ignorieren
        filter_ = "filter" in t or "ilter" in t
        if re.search(r"(kraf?t?stof|diesel)f?(wechsel)?filter", t):
            an["Dieselfilter"] = True
        elif "hydraulik" in t and filter_:
            an["Hydraulikfilter"] = True
        elif "luftfilter" in t:
            an["Luftfilter"] = True
        elif "oelfilter" in t or "motorfilter" in t:
            an["Motorölfilter"] = True
        elif "hydraulik" in t and "oel" in t:
            an["Hydrauliköl"] = True
        elif "getriebe" in t and "oel" in t:
            an["Getriebeöl"] = True
        elif re.search(r"motor(en)?oel", t) or t in ("oel", "motoroel"):
            an["Motoröl"] = True
    return an


def _haken(n, positionen):
    """Von Hand gesetzte Kästchen (im Nachweis gespeichert) haben Vorrang vor der Erkennung aus den Positionen."""
    roh = (n["etikett_haken"] if "etikett_haken" in n.keys() else "") or ""
    if roh:
        try:
            an = set(json.loads(roh))
            return {k: k in an for k in LEFT + RIGHT}
        except ValueError:
            pass
    return haken_aus_positionen(positionen)


def etikett_daten(n, positionen, naechste=None):
    """n: Nachweis (dict-artig). Liefert die Angaben, aus denen Vorschau und ZPL entstehen."""
    try:
        d = datetime.strptime(n["datum"], "%Y-%m-%d").strftime("%d %m %y")
    except (TypeError, ValueError):
        d = str(n["datum"] or "")
    nae = str(naechste if naechste is not None else (n["naechste"] or "")).strip()
    m = re.match(r"^(\d{4})-(\d{1,2})$", nae)                     # 2027-03 (Monatsfeld)
    if m:
        nae = f"{int(m.group(2))}/{m.group(1)[2:]}"
    else:
        m = re.match(r"^(\d{1,2})[./-](\d{2}|\d{4})$", nae)         # 03/2027, 3.27 (Browser ohne Monatsfeld)
        if m and 1 <= int(m.group(1)) <= 12:
            nae = f"{int(m.group(1))}/{m.group(2)[-2:]}"
    stand = str(n["km_stand"] or "").strip() if n["km_stand"] else ""
    keys = n.keys()
    einheit = "h" if (n["stand_einheit"] if "stand_einheit" in keys else "km") == "h" else "km"
    nach = int(n["naechste_nach"] or 0) if "naechste_nach" in keys else 0
    if nach > 0:   # „nächste Wartung nach 500 h“: auf den Zählerstand umrechnen, den man an der Maschine abliest
        nae = f"{int(stand) + nach} {einheit}" if stand.isdigit() else f"nach {nach} {einheit}"
    return {"datum": d, "stand": stand, "einheit": einheit,
            "naechste": nae, "checked": _haken(n, positionen)}


def _monat_text(nae):
    """„2027-03“ oder „03/2027“ -> „3/27“ (so steht es auf dem Etikett)."""
    nae = str(nae or "").strip()
    m = re.match(r"^(\d{4})-(\d{1,2})$", nae)
    if m:
        return f"{int(m.group(2))}/{m.group(1)[2:]}"
    m = re.match(r"^(\d{1,2})[./-](\d{2}|\d{4})$", nae)
    if m and 1 <= int(m.group(1)) <= 12:
        return f"{int(m.group(1))}/{m.group(2)[-2:]}"
    return nae


def klima_daten(n):
    """Klimaservice-Etikett (72 x 42 mm, Layout aus klimaservice-etikett.html). n: Nachweis (dict-artig)."""
    try:
        d = datetime.strptime(n["datum"], "%Y-%m-%d").strftime("%d %m %y")
    except (TypeError, ValueError):
        d = str(n["datum"] or "")
    keys = n.keys()
    fuell = int(n["klima_fuell"] or 0) if "klima_fuell" in keys else 0
    nae = n["klima_naechste"] if "klima_naechste" in keys else ""
    return {"typ": "klima", "datum": d, "stand": str(n["km_stand"] or "").strip() if n["km_stand"] else "",
            "einheit": "h" if (n["stand_einheit"] if "stand_einheit" in keys else "km") == "h" else "km",
            "fuell": str(fuell) if fuell else "", "naechste": _monat_text(nae)}


def _klima_layout(d):
    it = []

    def text(x, y, h, s, center=False):          # Koordinaten wie im HTML-Generator (Etikett 496 x 850)
        it.append({"k": "t", "x": x, "y": y, "h": h, "s": s, "c": center})

    text(0, 80, 66, "KLIMASERVICE", True)
    text(45, 217, 26, "Durchgeführt am")
    text(240, 178, 68, d["datum"])
    text(40, 326, 26, "bei")
    text(120, 288, 68, d["stand"])
    text(324, 288, 68, d["einheit"])
    text(33, 424, 44, "Füllmenge:")
    text(300, 398, 68, d["fuell"])
    text(455, 425, 40, "g")
    text(0, 660, 66, "Nächster Service", True)
    text(0, 765, 70, d["naechste"], True)
    return it


def _layout(d):
    if d.get("typ") == "klima":
        return _klima_layout(d)
    it = []

    def text(x, y, h, s, center=False):
        it.append({"k": "t", "x": _runden(x * K), "y": _runden(y * K), "h": _runden(h * K), "s": s, "c": center})

    def box(x, y, size, filled):
        it.append({"k": "b", "x": _runden(x * K), "y": _runden(y * K), "z": _runden(size * K), "f": filled})

    text(0, 50, 120, "Wartung", True)
    text(90, 218, 44, "Durchgeführt am")
    text(500, 200, 66, d["datum"])
    text(90, 348, 44, "bei")
    text(180, 330, 80, d["stand"])
    text(520, 330, 80, d["einheit"])
    row = lambda i: 480 + i * 135
    for i, name in enumerate(LEFT):
        box(90, row(i), 62, d["checked"].get(name))
        text(190, row(i) + 8, 44, name)
    for i, name in enumerate(RIGHT):
        box(440, row(i), 62, d["checked"].get(name))
        text(530, row(i) + 8, 44, name)
    text(0, 1060, 100, "Nächste Wartung", True)
    laenge = len(d["naechste"])
    text(0, 1170, 210 if laenge <= 6 else int(210 * 6 / laenge), d["naechste"], True)   # lange Texte verkleinern
    return it


def _sauber(s):
    return re.sub(r"[\^~\\]", " ", str(s or ""))


def zpl_aus_daten(d, anzahl=1):
    rot = "B" if os.environ.get("ETIKETT_DREHUNG", "R").upper() == "B" else "R"
    laenge = _runden(_einstellung("ETIKETT_LAENGE_MM", 45.16) * DOTS_MM)
    ta = max(-120, min(120, _runden(_einstellung("ETIKETT_VORSCHUB_MM", -2) * DOTS_MM)))
    ata = abs(ta)
    ta_str = ("-" if ta < 0 else "") + ("00" if ata < 10 else "0" if ata < 100 else "") + str(ata)
    out = [f"~TA{ta_str}", "^XA", "^MNN", "^MMT,N", "^CI28", f"^PW{W}", f"^LL{laenge}", "^LH0,0", "^LS0", f"^FW{rot}"]
    ox = lambda v, h: W - v - h if rot == "R" else v
    oy = lambda u: u if rot == "R" else CW - u
    du = _runden(_einstellung("ETIKETT_VERSATZ_RECHTS_MM", 2.5) * DOTS_MM)
    dv = _runden(_einstellung("ETIKETT_VERSATZ_UNTEN_MM", 0) * DOTS_MM)
    for e in _layout(d):
        u, v = e["x"] + du, e["y"] + dv
        if e["k"] == "b":
            bx = W - v - e["z"] if rot == "R" else v
            by = u if rot == "R" else CW - u - e["z"]
            out.append(f"^FO{bx},{by}^GB{e['z']},{e['z']},{e['z'] if e['f'] else 4}^FS")
        elif e["s"]:
            s = _sauber(e["s"])
            if e["c"]:
                bs, bw = max(0, du), (CW + 2 * du if du < 0 else CW)
                out.append(f"^FO{ox(v, e['h'])},{oy(bs)}^A0{rot},{e['h']},{e['h']}^FB{bw},1,0,C^FD{s}^FS")
            else:
                out.append(f"^FO{ox(v, e['h'])},{oy(u)}^A0{rot},{e['h']},{e['h']}^FD{s}^FS")
    out += [f"^PQ{anzahl}", "^XZ"]
    return "\n".join(out) + "\n"


def svg_aus_daten(d):
    p = [f'<rect x="0" y="0" width="{CW}" height="{CH}" rx="16" fill="#fff"/>']
    for e in _layout(d):
        if e["k"] == "b":
            if e["f"]:
                p.append(f'<rect x="{e["x"]}" y="{e["y"]}" width="{e["z"]}" height="{e["z"]}" fill="#151a22"/>')
            else:
                p.append(f'<rect x="{e["x"] + 2}" y="{e["y"] + 2}" width="{e["z"] - 4}" height="{e["z"] - 4}" '
                         f'fill="none" stroke="#151a22" stroke-width="4"/>')
        elif e["s"]:
            fs, by = _runden(e["h"] * 0.98), e["y"] + _runden(e["h"] * 0.8)
            pos = f' text-anchor="middle" x="{CW // 2}"' if e["c"] else f' x="{e["x"]}"'
            p.append(f'<text{pos} y="{by}" font-size="{fs}" font-weight="700" '
                     f'font-family="\'Barlow Condensed\',\'Arial Narrow\',Arial,sans-serif" fill="#151a22">'
                     f'{html.escape(e["s"])}</text>')
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {CW} {CH}" '
            f'style="width:100%; max-width:260px; height:auto; box-shadow:0 1px 0 #cfd6db, 0 6px 18px rgba(0,0,0,.18); '
            f'border-radius:6px">{"".join(p)}</svg>')


def daten_json(d):
    return json.dumps(d, ensure_ascii=False)


def senden(zpl, host=None, port=None):
    """Schickt ZPL roh an den Drucker. Gibt (ok, meldung) zurück."""
    host = host or os.environ.get("ZEBRA_HOST", "").strip()
    port = int(port or os.environ.get("ZEBRA_PORT", "9100"))
    if not host:
        return False, "Kein Drucker eingestellt (ZEBRA_HOST in docker-compose.yml fehlt)."
    try:
        with socket.create_connection((host, port), timeout=5) as s:
            s.sendall(zpl.encode("utf-8"))
        return True, "Etikett an den Drucker gesendet."
    except OSError as ex:
        return False, f"Drucker {host}:{port} nicht erreichbar ({ex})."
