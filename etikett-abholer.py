#!/usr/bin/env python3
"""Druck-Rechner im Firmennetz: holt vorgemerkte Etiketten vom KFZ-Nachweis-Server ab und druckt sie auf dem Zebra.

Nur Standardbibliothek, laeuft auf dem Ubuntu-Rechner neben dem Drucker. Beispiel:
    python3 etikett-abholer.py --server http://NAS-IP:8080 --zebra ZEBRA-IP
Statt direkt auf Port 9100 kann auch die CUPS-Raw-Queue genutzt werden:  --cups ZD621
Mit Passwortschutz (APP_USER/APP_PASSWORD im Server):  --user werkstatt --passwort geheim
"""
import argparse
import base64
import json
import socket
import subprocess
import time
import urllib.request


def anfrage(args, pfad, daten=None):
    req = urllib.request.Request(args.server.rstrip("/") + pfad, method="POST" if daten is not None else "GET")
    if daten is not None:
        req.add_header("Content-Type", "application/json")
        req.data = json.dumps(daten).encode()
    if args.user:
        req.add_header("Authorization", "Basic " + base64.b64encode(f"{args.user}:{args.passwort}".encode()).decode())
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.loads(r.read().decode() or "null")


def drucken(args, zpl):
    if args.cups:
        subprocess.run(["lp", "-d", args.cups, "-o", "raw"], input=zpl.encode("utf-8"), check=True, timeout=30)
    else:
        with socket.create_connection((args.zebra, args.port), timeout=5) as s:
            s.sendall(zpl.encode("utf-8"))


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--server", required=True, help="Adresse des KFZ-Nachweis-Servers, z. B. http://NAS-IP:8080")
    p.add_argument("--zebra", help="IP des Zebra-Druckers (Port 9100)")
    p.add_argument("--port", type=int, default=9100)
    p.add_argument("--cups", help="statt direkt: Name der CUPS-Raw-Queue (lp -d NAME -o raw)")
    p.add_argument("--user")
    p.add_argument("--passwort", default="")
    p.add_argument("--intervall", type=int, default=15, help="Sekunden zwischen den Abfragen")
    args = p.parse_args()
    if not (args.zebra or args.cups):
        p.error("Bitte --zebra IP oder --cups QUEUE angeben")
    print(f"Druck-Rechner läuft: {args.server} -> {args.cups or args.zebra}", flush=True)
    while True:
        try:
            for e in anfrage(args, "/api/etiketten/offen"):
                try:
                    drucken(args, e["zpl"])
                except Exception as ex:                       # Drucker aus / nicht erreichbar: später erneut versuchen
                    anfrage(args, f"/api/etikett/{e['id']}/gedruckt", {"fehler": f"Drucker nicht erreichbar ({ex})"})
                    print("Fehler beim Drucken:", ex, flush=True)
                    break
                anfrage(args, f"/api/etikett/{e['id']}/gedruckt", {})
                print("gedruckt:", e["id"], e["titel"], flush=True)
        except Exception as ex:                                # Server nicht erreichbar
            print("Server nicht erreichbar:", ex, flush=True)
        time.sleep(args.intervall)


if __name__ == "__main__":
    main()
