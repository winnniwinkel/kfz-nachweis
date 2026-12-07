"""Fallback für Lieferscheine, die die festen Regeln nicht kennen: die Seiten werden an Claude (Anthropic-API) geschickt,
das Positionen, Nummer, Datum und Lieferant als JSON zurückgibt. Nur aktiv, wenn ANTHROPIC_API_KEY gesetzt ist."""
import base64
import io
import json
import os
import re
import urllib.request

API_URL = os.environ.get("ANTHROPIC_API_URL", "https://api.anthropic.com/v1/messages")
MODELL = os.environ.get("KI_MODELL", "claude-sonnet-5-5")

PROMPT = """Das ist ein Lieferschein (Seite(n) als Bild, dazu der per Texterkennung gelesene Text, der Fehler enthalten kann).
Lies daraus aus und antworte NUR mit JSON, ohne weiteren Text, in genau dieser Form:
{"nummer": "Lieferschein-/Belegnummer", "datum": "TT.MM.JJJJ", "lieferant": "Name des Absenders/Lieferanten",
 "empfaenger": "Name des Empfängers (nur Firmen-/Personenname)",
 "positionen": [{"artnummer": "Artikelnummer genau wie gedruckt", "bezeichnung": "Artikelbezeichnung", "hersteller": "Hersteller/Marke falls angegeben, sonst leer",
                 "menge": 1, "einheit": "Stk/Satz/Liter/…", "preis": 0.0}]}
Regeln: Alle gelieferten Positionen in der Reihenfolge des Lieferscheins, auch Dienstleistungen. Zahlen als Zahl (Dezimalpunkt).
"preis" ist der Einzelpreis netto in Euro, nur wenn er auf dem Lieferschein steht, sonst 0. Erfinde nichts; was nicht lesbar ist, bleibt leer bzw. 0.
Keine Summenzeilen, Fußzeilen, Hinweise oder Adressen als Positionen."""


def konfiguriert():
    return bool(os.environ.get("ANTHROPIC_API_KEY", "").strip())


def immer():
    return os.environ.get("KI_IMMER", "") == "1"


def _jpeg(img, max_kante=1800):
    im = img.convert("RGB")
    if max(im.size) > max_kante:
        im.thumbnail((max_kante, max_kante))
    out = io.BytesIO()
    im.save(out, "JPEG", quality=85)
    return base64.b64encode(out.getvalue()).decode()


def lesen(bilder, text=""):
    """bilder: PIL-Bilder der Seiten (max. 4). Gibt ein Dict wie parse_text zurück (Positionen mit preis/menge …)."""
    inhalt = [{"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": _jpeg(b)}} for b in bilder[:4]]
    inhalt.append({"type": "text", "text": PROMPT + ("\n\nTexterkennung:\n" + text[:6000] if text.strip() else "")})
    body = json.dumps({"model": MODELL, "max_tokens": 3000, "messages": [{"role": "user", "content": inhalt}]}).encode()
    req = urllib.request.Request(API_URL, data=body, method="POST", headers={
        "x-api-key": os.environ["ANTHROPIC_API_KEY"].strip(), "anthropic-version": "2023-06-01", "content-type": "application/json"})
    with urllib.request.urlopen(req, timeout=120) as r:
        antwort = json.loads(r.read().decode())
    t = "".join(b.get("text", "") for b in antwort.get("content", []) if b.get("type") == "text")
    m = re.search(r"\{.*\}", t, re.S)
    if not m:
        raise ValueError("Keine Antwort im erwarteten Format.")
    return json.loads(m.group(0))


def _zahl(x, default=0.0):
    try:
        return float(str(x).replace(",", "."))
    except (TypeError, ValueError):
        return default


def als_ergebnis(d):
    """Antwort der KI in die Form von parse_text() bringen."""
    from datetime import datetime
    datum = ""
    m = re.search(r"(\d{1,2})\.(\d{1,2})\.(\d{2,4})", str(d.get("datum", "")))
    if m:
        t, mo, j = int(m.group(1)), int(m.group(2)), int(m.group(3))
        j = j + 2000 if j < 100 else j
        try:
            datum = datetime(j, mo, t).date().isoformat()
        except ValueError:
            pass
    from lieferschein_import import EINHEITEN
    pos = []
    for p in d.get("positionen") or []:
        bez, art = str(p.get("bezeichnung", "")).strip(), str(p.get("artnummer", "")).strip()
        if not (bez or art):
            continue
        pos.append({"pos": len(pos) + 1, "edv": "", "artnummer": art, "hersteller": str(p.get("hersteller", "")).strip(),
                    "bezeichnung": bez or art, "menge": _zahl(p.get("menge"), 1.0) or 1.0,
                    "einheit": EINHEITEN.get(str(p.get("einheit", "") or "Stk").strip().lower().rstrip("."), str(p.get("einheit", "") or "Stk").strip()), "preis": round(_zahl(p.get("preis")), 4)})
    return {"nummer": str(d.get("nummer", "")).strip(), "datum": datum, "lieferant": str(d.get("lieferant", "")).strip(),
            "empfaenger": str(d.get("empfaenger", "")).strip()[:120], "positionen": pos, "warnungen": []}
