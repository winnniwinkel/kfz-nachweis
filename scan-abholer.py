#!/usr/bin/env python3
"""Scan-Rechner im Firmennetz: holt Scan-Aufträge vom KFZ-Nachweis-Server ab, scannt auf dem Brother-Gerät
und lädt das PDF zum Server hoch (dort: Lieferschein-Import -> Paperless).

Läuft auf dem Ubuntu-Rechner in der Firma (wie etikett-abholer.py). Beispiele:
    python3 scan-abholer.py --server http://NAS-IP:8080 --scanner SCANNER-IP
    python3 scan-abholer.py --server https://kfz.example.de --user werkstatt --passwort geheim --scanner SCANNER-IP
Testen ohne Server (nur scannen, Datei test-scan.pdf):   python3 scan-abholer.py --scanner SCANNER-IP --test

Methode 1 (Standard): eSCL/AirScan direkt über das Netzwerk (nur Standardbibliothek).
Methode 2:           SANE (scanimage + Brother-Treiber, Geräte-Name per --sane "brother5:net1;dev0"); braucht python3-pil.
Mehrere Seiten: Stapel in den Einzug legen – sonst wird das Glas gescannt.
"""
import argparse
import base64
import io
import json
import os
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
import uuid
import xml.etree.ElementTree as ET

ESCL = "http://schemas.hp.com/imaging/escl/2011/05/03"
PWG = "http://www.pwg.org/schemas/2010/12/sm"

SCAN_XML = """<?xml version="1.0" encoding="UTF-8"?>
<scan:ScanSettings xmlns:pwg="http://www.pwg.org/schemas/2010/12/sm" xmlns:scan="http://schemas.hp.com/imaging/escl/2011/05/03">
  <pwg:Version>2.0</pwg:Version>
  <pwg:ScanRegions><pwg:ScanRegion>
    <pwg:ContentRegionUnits>escl:ThreeHundredthsOfInches</pwg:ContentRegionUnits>
    <pwg:Width>2480</pwg:Width><pwg:Height>3507</pwg:Height><pwg:XOffset>0</pwg:XOffset><pwg:YOffset>0</pwg:YOffset>
  </pwg:ScanRegion></pwg:ScanRegions>
  <pwg:InputSource>{quelle}</pwg:InputSource>
  <scan:ColorMode>RGB24</scan:ColorMode>
  <scan:XResolution>{dpi}</scan:XResolution><scan:YResolution>{dpi}</scan:YResolution>
  <pwg:DocumentFormat>{format}</pwg:DocumentFormat>
</scan:ScanSettings>"""


def http(url, daten=None, header=None, methode=None, timeout=60):
    req = urllib.request.Request(url, data=daten, method=methode or ("POST" if daten is not None else "GET"))
    for k, v in (header or {}).items():
        req.add_header(k, v)
    return urllib.request.urlopen(req, timeout=timeout)


# ---------- Methode 1: eSCL ----------
def escl_basis(a):
    host = a.scanner if a.scanner.startswith("http") else f"http://{a.scanner}"
    return host.rstrip("/") + "/" + a.escl_pfad.strip("/")


def escl_quelle(a, basis):
    """--quelle einzug/glas erzwingt die Quelle; auto: Einzug, wenn der Scanner Papier meldet, sonst Glas."""
    if a.quelle == "einzug":
        return "Feeder"
    if a.quelle == "glas":
        return "Platen"
    try:
        t = http(basis + "/ScannerStatus", timeout=10).read().decode()
        if a.debug:
            print("ScannerStatus:", t, flush=True)
        if "adfloaded" in t.lower().replace("_", ""):
            return "Feeder"
    except Exception:
        pass
    return "Platen"


def escl_scannen(a):
    basis = escl_basis(a)
    quelle = escl_quelle(a, basis)
    formate = ["application/pdf", "image/jpeg"]
    last = None
    for fmt in formate:
        xml = SCAN_XML.format(quelle=quelle, dpi=a.dpi, format=fmt).encode()
        try:
            r = http(basis + "/ScanJobs", xml, {"Content-Type": "text/xml"})
        except urllib.error.HTTPError as e:
            last = f"Scanner lehnt den Auftrag ab (HTTP {e.code}, {fmt})"
            continue
        ort = r.headers.get("Location")
        if not ort:
            last = "Scanner hat keinen Auftrag angelegt."
            continue
        if ort.startswith("/"):
            ort = basis.split("/eSCL")[0] + ort
        seiten = []
        while True:
            try:
                d = http(ort.rstrip("/") + "/NextDocument", timeout=120).read()
            except urllib.error.HTTPError as e:
                if e.code in (404, 410):              # keine weitere Seite
                    break
                if e.code == 503:                     # Gerät noch beschäftigt
                    time.sleep(2)
                    continue
                raise
            seiten.append(d)
            if quelle == "Platen":
                break
        if seiten:
            return fmt, seiten
        last = "Keine Seite gescannt (Papier eingelegt?)."
    raise RuntimeError(last or "eSCL-Scan fehlgeschlagen.")


# ---------- Methode 2: SANE ----------
def sane_scannen(a):
    tmp = tempfile.mkdtemp()
    cmd = ["scanimage", "--format=jpeg", "--resolution", str(a.dpi), "--mode", "Color"]
    if a.sane:
        cmd += ["-d", a.sane]
    for quelle in (["--source", "Automatic Document Feeder(left aligned)", f"--batch={tmp}/s%03d.jpg"], [f"--output-file={tmp}/s001.jpg"]):
        p = subprocess.run(cmd + quelle, capture_output=True, text=True, timeout=300)
        dateien = sorted(f for f in os.listdir(tmp) if f.endswith(".jpg") and os.path.getsize(os.path.join(tmp, f)) > 1000)
        if dateien:
            return "image/jpeg", [open(os.path.join(tmp, f), "rb").read() for f in dateien]
    raise RuntimeError("scanimage: " + (p.stderr.strip()[-200:] or "kein Bild"))


# ---------- gemeinsam ----------
def zu_pdf(fmt, seiten):
    if fmt == "application/pdf":
        if len(seiten) == 1:
            return seiten[0]
        from pypdf import PdfReader, PdfWriter           # sudo apt install python3-pypdf
        w = PdfWriter()
        for s in seiten:
            for pg in PdfReader(io.BytesIO(s)).pages:
                w.add_page(pg)
        out = io.BytesIO()
        w.write(out)
        return out.getvalue()
    from PIL import Image                               # sudo apt install python3-pil
    ims = [Image.open(io.BytesIO(s)).convert("RGB") for s in seiten]
    out = io.BytesIO()
    ims[0].save(out, "PDF", save_all=True, append_images=ims[1:], resolution=float(300))
    return out.getvalue()


def scannen(a):
    fehler = []
    for name, f in (("escl", escl_scannen), ("sane", sane_scannen)):
        if a.methode not in ("auto", name):
            continue
        try:
            fmt, seiten = f(a)
            return zu_pdf(fmt, seiten)
        except Exception as ex:
            fehler.append(f"{name}: {ex}")
    raise RuntimeError("; ".join(fehler))


def server(a, pfad, felder=None, datei=None):
    url = a.server.rstrip("/") + pfad
    kopf = {}
    if a.user:
        kopf["Authorization"] = "Basic " + base64.b64encode(f"{a.user}:{a.passwort}".encode()).decode()
    if felder is None and datei is None:
        return json.loads(http(url, header=kopf, timeout=15).read().decode() or "null")
    grenze = uuid.uuid4().hex
    teile = []
    for k, v in (felder or {}).items():
        teile.append(f'--{grenze}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
    if datei:
        teile.append(f'--{grenze}\r\nContent-Disposition: form-data; name="datei"; filename="scan.pdf"\r\nContent-Type: application/pdf\r\n\r\n'.encode()
                     + datei + b"\r\n")
    teile.append(f"--{grenze}--\r\n".encode())
    kopf["Content-Type"] = f"multipart/form-data; boundary={grenze}"
    return json.loads(http(url, b"".join(teile), kopf, timeout=120).read().decode() or "null")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--server", help="Adresse des KFZ-Nachweis-Servers")
    p.add_argument("--scanner", help="IP oder Name des Brother-Scanners (für eSCL)")
    p.add_argument("--methode", choices=["auto", "escl", "sane"], default="auto")
    p.add_argument("--sane", help="SANE-Gerätename (scanimage -L)")
    p.add_argument("--escl-pfad", default="eSCL", help="Pfad der eSCL-Schnittstelle (Standard: eSCL)")
    p.add_argument("--dpi", type=int, default=300)
    p.add_argument("--quelle", choices=["auto", "einzug", "glas"], default="auto", help="Einzug erzwingen (einzug) oder Glas (glas)")
    p.add_argument("--debug", action="store_true", help="Scanner-Status ausgeben")
    p.add_argument("--user")
    p.add_argument("--passwort", default="")
    p.add_argument("--intervall", type=int, default=3, help="Sekunden zwischen den Abfragen")
    p.add_argument("--test", action="store_true", help="nur einmal scannen und als test-scan.pdf speichern")
    a = p.parse_args()
    if a.methode in ("auto", "escl") and not a.scanner and not a.sane:
        p.error("Bitte --scanner IP angeben")
    if a.test:
        pdf = scannen(a)
        open("test-scan.pdf", "wb").write(pdf)
        print(f"OK: test-scan.pdf ({len(pdf)} Bytes)")
        return
    if not a.server:
        p.error("Bitte --server angeben")
    print(f"Scan-Rechner läuft: {a.server} <- {a.scanner or a.sane}", flush=True)
    while True:
        try:
            for job in server(a, "/api/scan/offen"):
                try:
                    pdf = scannen(a)
                    server(a, f"/api/scan/{job['id']}/fertig", datei=pdf)
                    print("gescannt:", job["id"], len(pdf), "Bytes", flush=True)
                except Exception as ex:
                    server(a, f"/api/scan/{job['id']}/fertig", felder={"fehler": f"Scanner: {ex}"})
                    print("Fehler beim Scannen:", ex, flush=True)
        except Exception as ex:
            print("Server nicht erreichbar:", ex, flush=True)
        time.sleep(a.intervall)


if __name__ == "__main__":
    main()
