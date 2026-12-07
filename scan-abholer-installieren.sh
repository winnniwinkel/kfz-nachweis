#!/usr/bin/env bash
# Richtet den Scan-Abholer auf dem Firmen-PC ein:  SERVER=http://NAS-IP:8080 SCANNER=SCANNER-IP bash scan-abholer-installieren.sh
# (scan-abholer.py muss im selben Ordner liegen). Test-Scan: Papier in den Einzug legen oder TEST=nein setzen.
set -e
SERVER="${SERVER:?Bitte SERVER=http://NAS-IP:8080 angeben}"
SCANNER="${SCANNER:?Bitte SCANNER=IP-des-Brother angeben}"
METHODE="${METHODE:-auto}"          # auto, escl oder sane
SANE="${SANE:-brother5:net1;dev0}"  # SANE-Gerät (scanimage -L), nur bei METHODE=sane
QUELLE="${QUELLE:-einzug}"      # einzug, glas oder auto
APP_USER="${APP_USER:-}"; APP_PASSWORT="${APP_PASSWORT:-}"
ZIEL="$HOME/scan-abholer"
sudo apt-get install -y python3-pypdf python3-pil >/dev/null
mkdir -p "$ZIEL" ~/.config/systemd/user
cp "$(dirname "$0")/scan-abholer.py" "$ZIEL/"
[ "${TEST:-ja}" = "nein" ] || python3 "$ZIEL/scan-abholer.py" --scanner "$SCANNER" --quelle "$QUELLE" --methode "$METHODE" --sane "$SANE" --test || { echo "Test-Scan fehlgeschlagen (eSCL?) – siehe README (SANE)."; exit 1; }
mv test-scan.pdf "$ZIEL/" 2>/dev/null || true
AUTH=""; [ -n "$APP_USER" ] && AUTH="--user $APP_USER --passwort $APP_PASSWORT"
cat > ~/.config/systemd/user/scan-abholer.service <<EOT
[Unit]
Description=Scan-Auftraege abholen
After=network-online.target
[Service]
ExecStart=/usr/bin/python3 $ZIEL/scan-abholer.py --server $SERVER --scanner $SCANNER --quelle $QUELLE --methode $METHODE --sane "$SANE" $AUTH
Restart=always
[Install]
WantedBy=default.target
EOT
systemctl --user daemon-reload
systemctl --user enable --now scan-abholer
loginctl enable-linger "$USER" 2>/dev/null || true
echo "Fertig. Status: systemctl --user status scan-abholer"
