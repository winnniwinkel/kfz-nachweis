#!/usr/bin/env bash
# Richtet den Etiketten-Abholer auf dem Ubuntu-Rechner in der Firma ein (einmalig ausfuehren):
#     SERVER=http://NAS-IP:8080 ZEBRA=ZEBRA-IP bash etikett-abholer-installieren.sh
# Danach laeuft er im Hintergrund, startet nach jedem Neustart von selbst und druckt vorgemerkte Etiketten auf dem Zebra.
# Anpassen geht ueber Umgebungsvariablen, z. B.:  SERVER=http://10.0.0.5:8080 ZEBRA=192.168.2.200 bash etikett-abholer-installieren.sh
set -e
SERVER="${SERVER:?Bitte SERVER=http://NAS-IP:8080 angeben}"     # KFZ-Nachweis auf dem NAS
ZEBRA="${ZEBRA:-}"                                 # IP des Zebra ZD621 (oder CUPS=Queue-Name)
CUPS="${CUPS:-}"                                   # optional: Name der CUPS-Raw-Queue statt direkt (z. B. ZD621)
APP_USER="${APP_USER:-}"; APP_PASSWORT="${APP_PASSWORT:-}"   # nur bei Passwortschutz der App
ZIEL="$HOME/etikett-abholer"
[ -n "$ZEBRA" ] || [ -n "$CUPS" ] || { echo "Bitte ZEBRA=IP-des-Druckers (oder CUPS=Queue-Name) angeben"; exit 1; }

command -v python3 >/dev/null || { echo "python3 fehlt: sudo apt install python3"; exit 1; }
mkdir -p "$ZIEL"
cat > "$ZIEL/etikett-abholer.py" <<'PYEOF'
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
PYEOF
chmod +x "$ZIEL/etikett-abholer.py"

ARGS="--server $SERVER"
if [ -n "$CUPS" ]; then ARGS="$ARGS --cups $CUPS"; else ARGS="$ARGS --zebra $ZEBRA"; fi
if [ -n "$APP_USER" ]; then ARGS="$ARGS --user $APP_USER --passwort $APP_PASSWORT"; fi

echo "Verbindung zum Server pruefen: $SERVER"
python3 - "$SERVER" <<'PYTEST' || true
import sys, urllib.request
try:
    urllib.request.urlopen(sys.argv[1].rstrip("/") + "/api/etiketten/offen", timeout=8)
    print("  Server erreichbar - OK")
except Exception as e:
    print("  Server antwortet nicht (%s) - Dienst wird trotzdem eingerichtet und versucht es immer wieder." % e)
PYTEST

if [ -n "$NUR_DATEIEN" ]; then echo "Nur Dateien erstellt: $ZIEL"; exit 0; fi

mkdir -p "$HOME/.config/systemd/user"
cat > "$HOME/.config/systemd/user/etikett-abholer.service" <<DIENST
[Unit]
Description=Etiketten vom KFZ-Nachweis abholen und drucken
After=network-online.target

[Service]
ExecStart=/usr/bin/python3 -u $ZIEL/etikett-abholer.py $ARGS
Restart=always
RestartSec=10

[Install]
WantedBy=default.target
DIENST

systemctl --user daemon-reload
systemctl --user enable --now etikett-abholer
loginctl enable-linger "$USER" 2>/dev/null || sudo loginctl enable-linger "$USER" 2>/dev/null || \
  echo "Hinweis: Fuer Start ohne Anmeldung einmal 'sudo loginctl enable-linger $USER' ausfuehren."

echo
echo "Fertig. Der Abholer laeuft jetzt."
echo "  Status:       systemctl --user status etikett-abholer"
echo "  Live-Ausgabe: journalctl --user -u etikett-abholer -f"
echo "  Stoppen:      systemctl --user disable --now etikett-abholer"
