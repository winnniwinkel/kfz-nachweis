"""Fehlertolerante Artikelsuche: Groß/Kleinschreibung, Umlaute, Bindestriche/Leerzeichen,
zusammengeschriebene Wörter und Tippfehler spielen keine Rolle."""
import re
import unicodedata
from difflib import SequenceMatcher

_ERSATZ = {"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss"}


def norm(text):
    t = str(text or "").lower()
    for a, b in _ERSATZ.items():
        t = t.replace(a, b)
    t = unicodedata.normalize("NFKD", t)
    t = "".join(ch for ch in t if not unicodedata.combining(ch))
    return re.sub(r"[^a-z0-9]+", " ", t).strip()


def _heuhaufen(a):
    felder = [a["bezeichnung"], a["bezeichnung2"], a["artnummer"], a["hersteller"], a["warengruppe"],
              a["ean"], a["ersetzt_durch"], a["notiz"]]
    text = norm(" ".join(str(f or "") for f in felder))
    woerter = text.split()
    return woerter, "".join(woerter), norm(a["artnummer"]).replace(" ", "")


def _token_punkte(tok, woerter, joined, nummer):
    if nummer and tok in nummer:
        return 3.0 if nummer == tok else 2.5
    if tok in woerter:
        return 3.0
    if any(w.startswith(tok) for w in woerter):
        return 2.5
    if tok in joined:                      # z. B. "luft filter" ↔ "Luftfilter"
        return 2.0
    if len(tok) >= 4:                      # Tippfehler: ähnlich zum Wortanfang
        beste = 0.0
        for w in woerter:
            if len(w) < 3 or abs(len(w) - len(tok)) > 4:
                continue
            for kandidat in {w[:len(tok)], w[:len(tok) + 1], w}:
                s = SequenceMatcher(None, tok, kandidat)
                if s.real_quick_ratio() >= 0.75 and s.ratio() > beste:
                    beste = s.ratio()
        if beste >= 0.8:
            return 1.5 * beste
    return 0.0


def suche(artikel, q, limit=50):
    """artikel: Zeilen (dict-artig). Liefert die passendsten zuerst."""
    tokens = norm(q).split()
    if not tokens:
        return []
    treffer = []
    for a in artikel:
        woerter, joined, nummer = _heuhaufen(a)
        summe = 0.0
        for tok in tokens:
            p = _token_punkte(tok, woerter, joined, nummer)
            if not p:
                summe = 0
                break
            summe += p
        if summe:
            titel = norm(a["bezeichnung"])
            if titel.startswith(" ".join(tokens)):
                summe += 1
            treffer.append((summe, titel, a))
    treffer.sort(key=lambda t: (-t[0], t[1]))
    return [t[2] for t in treffer[:limit]]
