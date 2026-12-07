"""Anbindung an Paperless-ngx (REST-API): Dokumente ablegen. Einstellungen über Umgebungsvariablen:
PAPERLESS_URL (z. B. http://PAPERLESS-IP:8000), PAPERLESS_TOKEN, optional PAPERLESS_TAGS (Komma-getrennt, Standard
„Lieferschein“), PAPERLESS_AUTO (1 = beim Import automatisch ablegen, Standard), PAPERLESS_VERIFY_TLS (0 = Zertifikat ignorieren)."""
import json
import os
import ssl
import urllib.error
import urllib.parse
import urllib.request
import uuid


def url():
    return os.environ.get("PAPERLESS_URL", "").strip().rstrip("/")


def token():
    return os.environ.get("PAPERLESS_TOKEN", "").strip()


def konfiguriert():
    return bool(url() and token())


def automatisch():
    return konfiguriert() and os.environ.get("PAPERLESS_AUTO", "1").strip() != "0"


def tags_standard():
    return [t.strip() for t in os.environ.get("PAPERLESS_TAGS", "Lieferschein").split(",") if t.strip()]


def _kontext():
    if os.environ.get("PAPERLESS_VERIFY_TLS", "1").strip() == "0":
        c = ssl.create_default_context()
        c.check_hostname = False
        c.verify_mode = ssl.CERT_NONE
        return c
    return None


def _anfrage(pfad, daten=None, header=None, methode=None, timeout=20):
    req = urllib.request.Request(url() + pfad, data=daten, method=methode)
    req.add_header("Authorization", "Token " + token())
    req.add_header("Accept", "application/json")
    for k, v in (header or {}).items():
        req.add_header(k, v)
    with urllib.request.urlopen(req, timeout=timeout, context=_kontext()) as r:
        text = r.read().decode("utf-8", "replace")
    try:
        return json.loads(text)
    except ValueError:
        return text


def _fehlertext(ex):
    if isinstance(ex, urllib.error.HTTPError):
        try:
            detail = ex.read().decode("utf-8", "replace")[:200]
        except Exception:
            detail = ""
        if ex.code in (401, 403):
            return f"Paperless lehnt den Zugriff ab ({ex.code}) – Token prüfen. {detail}".strip()
        return f"Paperless antwortet mit Fehler {ex.code}. {detail}".strip()
    if isinstance(ex, urllib.error.URLError):
        return f"Paperless nicht erreichbar ({ex.reason})."
    return f"{type(ex).__name__}: {ex}"


def testen():
    """(ok, Text) – prüft Adresse und Token."""
    if not konfiguriert():
        return False, "Paperless ist nicht eingerichtet (PAPERLESS_URL und PAPERLESS_TOKEN fehlen)."
    try:
        r = _anfrage("/api/documents/?page_size=1")
        n = r.get("count") if isinstance(r, dict) else None
        if n is None:
            return False, "Die Adresse antwortet, ist aber kein Paperless (keine API-Antwort) – PAPERLESS_URL prüfen."
        return True, f"Verbunden mit Paperless – dort liegen {n} Dokumente."
    except Exception as ex:
        return False, _fehlertext(ex)


def _id_zu_name(typ, name, anlegen):
    q = urllib.parse.urlencode({"name__iexact": name})
    r = _anfrage(f"/api/{typ}/?{q}")
    if isinstance(r, dict) and r.get("results"):
        return r["results"][0]["id"]
    if not anlegen:
        return None
    r = _anfrage(f"/api/{typ}/", json.dumps({"name": name}).encode(), {"Content-Type": "application/json"}, "POST")
    return r.get("id") if isinstance(r, dict) else None


def senden(pfad, dateiname, titel, datum="", korrespondent="", tags=None):
    """Legt eine Datei in Paperless ab. Liefert (ok, Text)."""
    if not konfiguriert():
        return False, "Paperless ist nicht eingerichtet."
    try:
        felder = [("title", titel)]
        if datum:
            felder.append(("created", datum))
        if korrespondent:
            kid = _id_zu_name("correspondents", korrespondent, anlegen=False)     # nur vorhandene zuordnen, nichts Neues anlegen
            if kid:
                felder.append(("correspondent", str(kid)))
        for t in (tags if tags is not None else tags_standard()):
            tid = _id_zu_name("tags", t, anlegen=True)
            if tid:
                felder.append(("tags", str(tid)))
        grenze = uuid.uuid4().hex
        teile = []
        for k, v in felder:
            teile.append(f'--{grenze}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode("utf-8"))
        with open(pfad, "rb") as f:
            inhalt = f.read()
        sicher = dateiname.replace('"', "").replace("\r", "").replace("\n", "")
        teile.append((f'--{grenze}\r\nContent-Disposition: form-data; name="document"; filename="{sicher}"\r\n'
                      "Content-Type: application/pdf\r\n\r\n").encode("utf-8") + inhalt + b"\r\n")
        teile.append(f"--{grenze}--\r\n".encode())
        r = _anfrage("/api/documents/post_document/", b"".join(teile),
                     {"Content-Type": f"multipart/form-data; boundary={grenze}"}, "POST", timeout=60)
        return True, f"an Paperless übergeben ({str(r)[:40]})"
    except Exception as ex:
        return False, _fehlertext(ex)
