"""KFZ-Nachweis - Fahrzeuge, Kunden und Arbeitsnachweise (Flask + SQLite)."""
import hashlib
import io
import json
import os
import re
from urllib.parse import urlsplit
import secrets
import sqlite3
import threading
import time
import urllib.request
from datetime import date, datetime, timedelta

from flask import (Flask, Response, abort, g, jsonify, redirect, render_template,
                   request, send_file, session, url_for)
from flask.sessions import SecureCookieSessionInterface

DB = os.environ.get("KFZ_DB", "/data/kfz.db")
ABHOLER = os.environ.get("ETIKETT_ABHOLER", "0") == "1"     # 1 = Drucker nur über den Druck-Rechner (etikett-abholer.py)
APP_USER = os.environ.get("APP_USER", "").strip()
APP_PASSWORD = os.environ.get("APP_PASSWORD", "").strip()
MWST = 19.0

app = Flask(__name__)
# Anmeldung per Formular (Cookie): Schlüssel aus den Zugangsdaten – neues Passwort = alle müssen sich neu anmelden
app.secret_key = hashlib.sha256(f"kfz-nachweis|{APP_USER}|{APP_PASSWORD}|{os.environ.get('APP_SECRET', '')}".encode("utf-8")).digest()
app.config.update(MAX_CONTENT_LENGTH=200 * 1024 * 1024, SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax", PERMANENT_SESSION_LIFETIME=60 * 60 * 24 * 30)


class _SitzungsCookie(SecureCookieSessionInterface):
    def get_cookie_secure(self, app):                  # hinter dem Proxy (https) nur verschlüsselt senden
        return request.is_secure or request.headers.get("X-Forwarded-Proto", "") == "https"


app.session_interface = _SitzungsCookie()

# ----------------------------------------------------------------------
#  Auswahllisten
# ----------------------------------------------------------------------
FZ_KLASSEN = ["PKW", "Lkw", "Krad", "Anhänger", "Zugmaschine", "Baumaschine", "Sonstige"]
RDKS = ["", "direkt", "indirekt", "kein"]
KRAFTSTOFF = ["", "Benzin", "Diesel", "Elektro", "Hybrid", "Autogas (LPG)", "Erdgas (CNG)", "Wasserstoff"]
JA_NEIN = ["", "Ja", "Nein"]
PLAKETTE = ["", "keine", "rot", "gelb", "grün"]
EMISSION = ["", "Euro 1", "Euro 2", "Euro 3", "Euro 4", "Euro 5", "Euro 6", "Euro 6d", "Stufe V"]
GETRIEBE = ["", "Schaltgetriebe", "Automatik", "Halbautomatik", "Hydrostat", "Powershift"]
AUFTRAGSARTEN = ["Kundendienst", "Inspektion", "Reparatur", "Wartung", "Reifenwechsel", "HU-Vorbereitung",
                 "Diagnose", "Ölwechsel", "UVV-Prüfung", "Sonstiges"]

# Geführte Terminarten: HU hat ein eigenes Feld an der Fahrzeugmaske, dazu SP und §57b
TERMIN_ARTEN = ["Sicherheitsprüfung (SP)", "§57b-Prüfung"]
INAKTIV = ("Schrott/Verkauft",)   # Kategorien, die in der Terminübersicht nicht erscheinen
MONATE = ["Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September",
          "Oktober", "November", "Dezember"]

FZ_FELDER = ["keine_hu", "fz_nr", "kennzeichen", "hsn", "tsn", "marke", "modell", "fz_klasse", "kategorie", "fin",
             "erstzulassung", "hubraum", "ps", "kw", "tachostand", "km_stand", "hu", "kundendienst", "kundendienst_stand", "kundendienst_einheit", "reifen1",
             "reifen2", "notiz", "kunde_id"]
# RDKS, Motorcode, Kraftstoff, KAT, Plakette, Emissionsklasse, Getriebe werden nicht mehr im Formular gezeigt
# (Spalten bleiben in der Datenbank, vorhandene Werte werden beim Speichern nicht angefasst).
KUNDEN_FELDER = ["typ", "anrede", "firma", "zusatz", "strasse", "land", "plz", "ort",
                 "telefon", "mobil", "email", "notiz"]
ARTIKEL_FELDER = ["artnummer", "bezeichnung", "bezeichnung2", "ean", "hersteller", "warengruppe",
                  "einheit", "vk", "ek", "ersetzt_durch", "notiz"]
NACHWEIS_FELDER = ["datum", "fahrzeug_id", "kunde_id", "km_stand", "auftragsart",
                   "bearbeiter", "bemerkung", "naechste", "stand_einheit", "naechste_nach",
                   "klima_fuell", "klima_naechste"]

SCHEMA = """
CREATE TABLE IF NOT EXISTS kunden (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  typ TEXT DEFAULT 'Firma', anrede TEXT DEFAULT '', firma TEXT DEFAULT '', zusatz TEXT DEFAULT '',
  strasse TEXT DEFAULT '', land TEXT DEFAULT '', plz TEXT DEFAULT '', ort TEXT DEFAULT '',
  telefon TEXT DEFAULT '', mobil TEXT DEFAULT '', email TEXT DEFAULT '', notiz TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS fahrzeuge (
  id INTEGER PRIMARY KEY AUTOINCREMENT, fz_nr INTEGER DEFAULT 0, keine_hu INTEGER DEFAULT 0,
  kennzeichen TEXT DEFAULT '', hsn TEXT DEFAULT '', tsn TEXT DEFAULT '', marke TEXT DEFAULT '',
  modell TEXT DEFAULT '', fz_klasse TEXT DEFAULT '', kategorie TEXT DEFAULT '', fin TEXT DEFAULT '',
  erstzulassung TEXT DEFAULT '', hubraum INTEGER DEFAULT 0, ps INTEGER DEFAULT 0, kw INTEGER DEFAULT 0,
  tachostand INTEGER DEFAULT 0, km_stand INTEGER DEFAULT 0, hu TEXT DEFAULT '', kundendienst TEXT DEFAULT '', kundendienst_stand INTEGER DEFAULT 0, kundendienst_einheit TEXT DEFAULT 'km',
  reifen1 TEXT DEFAULT '', reifen2 TEXT DEFAULT '', rdks TEXT DEFAULT '', motorcode TEXT DEFAULT '',
  kraftstoff TEXT DEFAULT '', kat TEXT DEFAULT '', plakette TEXT DEFAULT '', emission TEXT DEFAULT '',
  getriebe TEXT DEFAULT '', notiz TEXT DEFAULT '', kunde_id INTEGER
);
CREATE TABLE IF NOT EXISTS nachweise (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  datum TEXT DEFAULT '', fahrzeug_id INTEGER, kunde_id INTEGER, km_stand INTEGER DEFAULT 0,
  auftragsart TEXT DEFAULT '', bearbeiter TEXT DEFAULT '', bemerkung TEXT DEFAULT '',
  rechnung_nr TEXT DEFAULT '', naechste TEXT DEFAULT '', stand_einheit TEXT DEFAULT 'km',
  naechste_nach INTEGER DEFAULT 0, etikett_haken TEXT DEFAULT '',
  klima_fuell INTEGER DEFAULT 0, klima_naechste TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS positionen (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  nachweis_id INTEGER NOT NULL, pos INTEGER DEFAULT 0, bezeichnung TEXT DEFAULT '',
  menge REAL DEFAULT 1, einzelpreis REAL DEFAULT 0, artnummer TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS kategorie_einstellungen (
  kategorie TEXT PRIMARY KEY, keine_hu INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS artikel (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  artnummer TEXT DEFAULT '', bezeichnung TEXT DEFAULT '', bezeichnung2 TEXT DEFAULT '',
  ean TEXT DEFAULT '', hersteller TEXT DEFAULT '', warengruppe TEXT DEFAULT '', einheit TEXT DEFAULT '',
  vk REAL DEFAULT 0, ek REAL DEFAULT 0, ersetzt_durch TEXT DEFAULT '', notiz TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS etiketten (
  id INTEGER PRIMARY KEY AUTOINCREMENT, nachweis_id INTEGER, zpl TEXT DEFAULT '', titel TEXT DEFAULT '',
  status TEXT DEFAULT 'offen', erstellt TEXT DEFAULT '', gedruckt TEXT DEFAULT '', fehler TEXT DEFAULT '',
  daten TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS auftraege (
  id INTEGER PRIMARY KEY AUTOINCREMENT, fahrzeug_id INTEGER, kunde_id INTEGER, titel TEXT DEFAULT '',
  auftragsart TEXT DEFAULT '', notiz TEXT DEFAULT '', faellig TEXT DEFAULT '', status TEXT DEFAULT 'offen',
  erstellt TEXT DEFAULT '', nachweis_id INTEGER
);
CREATE TABLE IF NOT EXISTS auftrag_positionen (
  id INTEGER PRIMARY KEY AUTOINCREMENT, auftrag_id INTEGER NOT NULL, pos INTEGER DEFAULT 0,
  bezeichnung TEXT DEFAULT '', menge REAL DEFAULT 1, einzelpreis REAL DEFAULT 0, artnummer TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS scanauftraege (
  id INTEGER PRIMARY KEY AUTOINCREMENT, status TEXT DEFAULT 'offen', erstellt TEXT DEFAULT '',
  datei TEXT DEFAULT '', fehler TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS lieferscheine (
  id INTEGER PRIMARY KEY AUTOINCREMENT, nummer TEXT DEFAULT '', datum TEXT DEFAULT '', lieferant TEXT DEFAULT '',
  empfaenger TEXT DEFAULT '', nachweis_id INTEGER, erstellt TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS lieferschein_positionen (
  id INTEGER PRIMARY KEY AUTOINCREMENT, lieferschein_id INTEGER NOT NULL, pos INTEGER DEFAULT 0,
  artnummer TEXT DEFAULT '', bezeichnung TEXT DEFAULT '', hersteller TEXT DEFAULT '', menge REAL DEFAULT 1,
  einheit TEXT DEFAULT '', preis REAL DEFAULT 0, edv TEXT DEFAULT '', artikel_id INTEGER
);
CREATE TABLE IF NOT EXISTS lieferschein_zuordnung (
  id INTEGER PRIMARY KEY AUTOINCREMENT, position_id INTEGER NOT NULL, nachweis_id INTEGER NOT NULL, menge REAL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS fahrzeug_scheine (
  id INTEGER PRIMARY KEY AUTOINCREMENT, fahrzeug_id INTEGER NOT NULL, dateiname TEXT DEFAULT '', datei TEXT DEFAULT '',
  erstellt TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS dokumente (
  id INTEGER PRIMARY KEY AUTOINCREMENT, fahrzeug_id INTEGER, art TEXT DEFAULT '', titel TEXT DEFAULT '',
  dateiname TEXT DEFAULT '', datei TEXT DEFAULT '', groesse INTEGER DEFAULT 0, erstellt TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS filterlager (
  id INTEGER PRIMARY KEY AUTOINCREMENT, artnummer TEXT DEFAULT '', bezeichnung TEXT DEFAULT '', hersteller TEXT DEFAULT '',
  art TEXT DEFAULT '', bestand INTEGER DEFAULT 1, ort TEXT DEFAULT '', foto TEXT DEFAULT '', notiz TEXT DEFAULT '',
  erstellt TEXT DEFAULT '', geaendert TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS uvv_pruefungen (
  id INTEGER PRIMARY KEY AUTOINCREMENT, fahrzeug_id INTEGER, nachweis_id INTEGER, vorlage TEXT DEFAULT 'bagger',
  datum TEXT DEFAULT '', pruefer TEXT DEFAULT '', betriebsstunden INTEGER DEFAULT 0, hebezeug INTEGER DEFAULT 0,
  punkte TEXT DEFAULT '{}', ergebnis TEXT DEFAULT '', mangel_frist TEXT DEFAULT '', naechste TEXT DEFAULT '',
  bemerkung TEXT DEFAULT '', name_betreiber TEXT DEFAULT '', unterschrift_pruefer TEXT DEFAULT '', antrieb TEXT DEFAULT '',
  unterschrift_betreiber TEXT DEFAULT '', erstellt TEXT DEFAULT '', geaendert TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS uvv_fotos (
  id INTEGER PRIMARY KEY AUTOINCREMENT, uvv_id INTEGER NOT NULL, punkt TEXT DEFAULT '', datei TEXT DEFAULT '', erstellt TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS termine (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  fahrzeug_id INTEGER NOT NULL, art TEXT DEFAULT '', datum TEXT DEFAULT '', notiz TEXT DEFAULT ''
);
"""


# ----------------------------------------------------------------------
#  Datenbank
# ----------------------------------------------------------------------
def db():
    if "db" not in g:
        g.db = sqlite3.connect(DB)
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(_exc):
    c = g.pop("db", None)
    if c is not None:
        c.close()


def init_db():
    os.makedirs(os.path.dirname(os.path.abspath(DB)), exist_ok=True)
    c = sqlite3.connect(DB)
    c.executescript(SCHEMA)
    spalten = [r[1] for r in c.execute("PRAGMA table_info(fahrzeuge)")]
    if "fz_nr" not in spalten:  # Datenbank aus der ersten Version
        c.execute("ALTER TABLE fahrzeuge ADD COLUMN fz_nr INTEGER DEFAULT 0")
        c.execute("UPDATE fahrzeuge SET fz_nr=id")
    if "keine_hu" not in spalten:
        c.execute("ALTER TABLE fahrzeuge ADD COLUMN keine_hu INTEGER DEFAULT 0")
    if "kundendienst" not in spalten:
        c.execute("ALTER TABLE fahrzeuge ADD COLUMN kundendienst TEXT DEFAULT ''")
    if "kundendienst_stand" not in spalten:
        c.execute("ALTER TABLE fahrzeuge ADD COLUMN kundendienst_stand INTEGER DEFAULT 0")
    if "kundendienst_einheit" not in spalten:
        c.execute("ALTER TABLE fahrzeuge ADD COLUMN kundendienst_einheit TEXT DEFAULT 'km'")
    if "rechnung_nr" not in [r[1] for r in c.execute("PRAGMA table_info(nachweise)")]:
        c.execute("ALTER TABLE nachweise ADD COLUMN rechnung_nr TEXT DEFAULT ''")
    if "naechste" not in [r[1] for r in c.execute("PRAGMA table_info(nachweise)")]:
        c.execute("ALTER TABLE nachweise ADD COLUMN naechste TEXT DEFAULT ''")
    if "stand_einheit" not in [r[1] for r in c.execute("PRAGMA table_info(nachweise)")]:
        c.execute("ALTER TABLE nachweise ADD COLUMN stand_einheit TEXT DEFAULT 'km'")
    if "naechste_nach" not in [r[1] for r in c.execute("PRAGMA table_info(nachweise)")]:
        c.execute("ALTER TABLE nachweise ADD COLUMN naechste_nach INTEGER DEFAULT 0")
    if "etikett_haken" not in [r[1] for r in c.execute("PRAGMA table_info(nachweise)")]:
        c.execute("ALTER TABLE nachweise ADD COLUMN etikett_haken TEXT DEFAULT ''")
    for spalte, typ in (("klima_fuell", "INTEGER DEFAULT 0"), ("klima_naechste", "TEXT DEFAULT ''")):
        if spalte not in [r[1] for r in c.execute("PRAGMA table_info(nachweise)")]:
            c.execute(f"ALTER TABLE nachweise ADD COLUMN {spalte} {typ}")
    for spalte in ("datei", "dateiname", "paperless"):                       # Original-Scan des Lieferscheins + Paperless-Status
        if spalte not in [r[1] for r in c.execute("PRAGMA table_info(lieferscheine)")]:
            c.execute(f"ALTER TABLE lieferscheine ADD COLUMN {spalte} TEXT DEFAULT ''")
    for tab in ("positionen", "auftrag_positionen"):                         # Artikelnummer je Position
        if "artnummer" not in [r[1] for r in c.execute(f"PRAGMA table_info({tab})")]:
            c.execute(f"ALTER TABLE {tab} ADD COLUMN artnummer TEXT DEFAULT ''")
    for spalte in ("modell_glb", "modell_usdz"):                              # 3D-Scan je Artikel (Dateinamen im Ordner modelle/)
        if spalte not in [r[1] for r in c.execute("PRAGMA table_info(artikel)")]:
            c.execute(f"ALTER TABLE artikel ADD COLUMN {spalte} TEXT DEFAULT ''")
    if "aufg_offen" not in [r[1] for r in c.execute("PRAGMA table_info(auftraege)")]:   # 1 = muss noch an die Aufgaben-App gemeldet werden
        c.execute("ALTER TABLE auftraege ADD COLUMN aufg_offen INTEGER DEFAULT 0")
    for spalte in ("ext_id", "quelle"):                                       # Verknüpfung mit der Aufgaben-App
        if spalte not in [r[1] for r in c.execute("PRAGMA table_info(auftraege)")]:
            c.execute(f"ALTER TABLE auftraege ADD COLUMN {spalte} TEXT DEFAULT ''")
    if "auftrag_id" not in [r[1] for r in c.execute("PRAGMA table_info(dokumente)")]:
        c.execute("ALTER TABLE dokumente ADD COLUMN auftrag_id INTEGER")
    if "daten" not in [r[1] for r in c.execute("PRAGMA table_info(etiketten)")]:
        c.execute("ALTER TABLE etiketten ADD COLUMN daten TEXT DEFAULT ''")
    if "antrieb" not in [r[1] for r in c.execute("PRAGMA table_info(uvv_pruefungen)")]:      # UVV: Antriebsart (Verbrenner/Elektro/…)
        c.execute("ALTER TABLE uvv_pruefungen ADD COLUMN antrieb TEXT DEFAULT ''")
    version = c.execute("PRAGMA user_version").fetchone()[0]
    if version < 1:
        # UVV-Prüfung wird nicht mehr geführt: früher importierte UVV-Termine einmalig entfernen
        c.execute("DELETE FROM termine WHERE art LIKE 'UVV%'")
    if version < 2:
        # geführt werden nur HU, SP und §57b: früher importierte Inspektions- und freie Termine entfernen
        c.execute("DELETE FROM termine WHERE art IN ('Inspektion', 'Termin 1', 'Termin 2', 'Termin 3')")
    if version < 3:
        # Lieferscheine wurden zuerst als Ganzes einem Nachweis zugeordnet, jetzt je Position (mit Menge)
        c.execute("""INSERT INTO lieferschein_zuordnung (position_id, nachweis_id, menge)
                     SELECT p.id, l.nachweis_id, p.menge FROM lieferschein_positionen p
                     JOIN lieferscheine l ON l.id=p.lieferschein_id WHERE l.nachweis_id IS NOT NULL""")
        c.execute("UPDATE lieferscheine SET nachweis_id=NULL")
    c.execute("PRAGMA user_version = 3")
    c.commit()
    c.close()


def query(sql, args=(), one=False):
    cur = db().execute(sql, args)
    rows = cur.fetchall()
    return (rows[0] if rows else None) if one else rows


def zahl(text, default=0):
    try:
        return int(float(str(text).replace(",", ".")))
    except ValueError:
        return default


def kommazahl(text, default=0.0):
    try:
        return float(str(text).replace(",", "."))
    except ValueError:
        return default


def formdaten(felder, zahlenfelder=(), idfelder=()):
    daten = {}
    for f in felder:
        wert = request.form.get(f, "").strip()
        if f in zahlenfelder:
            wert = zahl(wert)
        elif f in idfelder:
            wert = int(wert) if wert.isdigit() else None
        daten[f] = wert
    return daten


def speichern(tabelle, daten, id_=None):
    if id_ is None:
        cols = ", ".join(daten)
        platz = ", ".join("?" for _ in daten)
        cur = db().execute(f"INSERT INTO {tabelle} ({cols}) VALUES ({platz})", list(daten.values()))
        id_ = cur.lastrowid
    else:
        sets = ", ".join(f"{k}=?" for k in daten)
        db().execute(f"UPDATE {tabelle} SET {sets} WHERE id=?", [*daten.values(), id_])
    db().commit()
    return id_


# ----------------------------------------------------------------------
#  Anmeldung (optional) und Filter
# ----------------------------------------------------------------------
_fehlversuche = {}          # Client-Adresse -> (Anzahl, Zeitpunkt des letzten Fehlversuchs)


def _client():
    return (request.headers.get("X-Forwarded-For") or request.remote_addr or "").split(",")[0].strip()


def _zugang_ok(user, passwort):
    return bool(secrets.compare_digest((user or "").encode("utf-8"), APP_USER.encode("utf-8"))
                & secrets.compare_digest((passwort or "").encode("utf-8"), APP_PASSWORD.encode("utf-8")))


def _gesperrt():
    anzahl, zeit = _fehlversuche.get(_client(), (0, 0.0))
    return anzahl >= 8 and time.time() - zeit < 300


def _fehlversuch():
    anzahl, zeit = _fehlversuche.get(_client(), (0, 0.0))
    _fehlversuche[_client()] = (anzahl + 1 if time.time() - zeit < 300 else 1, time.time())
    time.sleep(1)


def _sicheres_ziel(ziel):
    return ziel if ziel and ziel.startswith("/") and not ziel.startswith("//") and "\\" not in ziel else url_for("start")


@app.before_request
def anmeldung():
    if not APP_USER:
        if request.headers.get("X-Forwarded-For"):          # kommt über einen Proxy (Internet), aber kein Passwort gesetzt → sperren
            return Response("Aus dem Internet nur mit Anmeldung: bitte APP_USER und APP_PASSWORD setzen (siehe README).", 403)
        return
    if request.endpoint in ("login", "static", "favicon", "apple_touch_icon"):
        return
    if session.get("angemeldet") == APP_USER:
        return
    if _gesperrt():
        return Response("Zu viele Fehlversuche – bitte in einigen Minuten erneut versuchen.", 429)
    auth = request.authorization                              # Basic-Anmeldung bleibt für den Etiketten-Abholer und curl
    if auth:
        if _zugang_ok(auth.username, auth.password):
            _fehlversuche.pop(_client(), None)
            return
        _fehlversuch()
    if auth or request.path.startswith("/api/"):
        return Response("Anmeldung erforderlich", 401, {"WWW-Authenticate": 'Basic realm="KFZ-Nachweis", charset="UTF-8"'})
    return redirect(url_for("login", weiter=request.full_path.rstrip("?")))


@app.route("/favicon.ico")
def favicon():                                   # Browser fragen ohne Angabe nach /favicon.ico
    return send_file(os.path.join(app.static_folder, "favicon.ico"), mimetype="image/x-icon", max_age=86400)


@app.route("/apple-touch-icon.png")
@app.route("/apple-touch-icon-precomposed.png")
def apple_touch_icon():
    return send_file(os.path.join(app.static_folder, "apple-touch-icon.png"), mimetype="image/png", max_age=86400)


@app.route("/login", methods=["GET", "POST"])
def login():
    if not APP_USER:
        return redirect(url_for("start"))
    weiter = request.values.get("weiter", "")
    fehler = None
    if request.method == "POST":
        if _gesperrt():
            fehler = "Zu viele Fehlversuche – bitte in einigen Minuten erneut versuchen."
        elif _zugang_ok(request.form.get("username", ""), request.form.get("password", "")):
            _fehlversuche.pop(_client(), None)
            session.clear()
            session["angemeldet"] = APP_USER
            session.permanent = request.form.get("merken") == "1"
            return redirect(_sicheres_ziel(weiter))
        else:
            _fehlversuch()
            fehler = "Benutzername oder Passwort stimmt nicht."
    return render_template("login.html", fehler=fehler, weiter=weiter), (401 if fehler else 200)


@app.post("/abmelden")
def abmelden():
    session.clear()
    return redirect(url_for("login"))


@app.template_filter("datum")
def datum_filter(iso):
    try:
        return datetime.strptime(iso, "%Y-%m-%d").strftime("%d.%m.%Y")
    except (ValueError, TypeError):
        return iso or ""


@app.template_filter("monat")
def monat_filter(iso):
    try:
        return datetime.strptime(iso, "%Y-%m").strftime("%m.%Y")
    except (ValueError, TypeError):
        return iso or ""


@app.template_filter("termin")
def termin_filter(iso, art=""):
    """Monatsgenaue Termine (Tag 01) als MM.JJJJ, sonst TT.MM.JJJJ. §57b-/Tachoprüfungen immer mit Tag."""
    try:
        d = datetime.strptime(iso, "%Y-%m-%d")
    except (ValueError, TypeError):
        return iso or ""
    return d.strftime("%m.%Y") if d.day == 1 and not re.search(r"57b|tacho", art or "", re.I) else d.strftime("%d.%m.%Y")


def termin_iso(text):
    """Eingabe „MM/JJJJ“ (→ Tag 01) oder „TT.MM.JJJJ“ bzw. JJJJ-MM(-TT) als JJJJ-MM-TT; sonst ''."""
    t = (text or "").strip()
    for muster, fmt in ((r"(\d{1,2})\s*[./-]\s*(\d{4})", "m"), (r"(\d{1,2})\.(\d{1,2})\.(\d{2,4})", "t"),
                        (r"(\d{4})-(\d{2})", "i"), (r"(\d{4})-(\d{2})-(\d{2})", "iso")):
        m = re.fullmatch(muster, t)
        if not m:
            continue
        try:
            if fmt == "m":
                return date(int(m[2]), int(m[1]), 1).isoformat()
            if fmt == "t":
                j = int(m[3]) + (2000 if len(m[3]) == 2 else 0)
                return date(j, int(m[2]), int(m[1])).isoformat()
            if fmt == "i":
                return date(int(m[1]), int(m[2]), 1).isoformat()
            return date(int(m[1]), int(m[2]), int(m[3])).isoformat()
        except ValueError:
            return ""
    return ""


@app.template_filter("euro")
def euro_filter(x):
    return f"{x:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".") + " €"


@app.template_filter("kunde_name")
def kunde_name(k):
    if not k:
        return ""
    return " ".join(p for p in [k["firma"], k["zusatz"]] if p)


@app.after_request
def letztes_fahrzeug_merken(antwort):
    if g.get("letztes_fz"):
        antwort.set_cookie("letztes_fz", str(g.letztes_fz), max_age=60 * 60 * 24 * 30, samesite="Lax")
    return antwort


def letztes_fahrzeug():
    fid = request.cookies.get("letztes_fz", "")
    if not fid.isdigit():
        return None
    try:
        return query("SELECT id, kennzeichen, marke, modell FROM fahrzeuge WHERE id=?", (int(fid),), one=True)
    except sqlite3.Error:
        return None


@app.context_processor
def kontext():
    try:
        offen = query("SELECT COUNT(*) FROM etiketten WHERE status='offen'", one=True)[0]
    except sqlite3.Error:
        offen = 0
    try:
        ls = len(lieferscheine_offen())
    except sqlite3.Error:
        ls = 0
    try:
        offene_auftraege = query("SELECT COUNT(*) FROM auftraege WHERE status='offen'", one=True)[0]
    except sqlite3.Error:
        offene_auftraege = 0
    return dict(heute=date.today().isoformat(), offene_auftraege=offene_auftraege, offene_etiketten=offen, offene_lieferscheine=ls, auth_aktiv=bool(APP_USER),
                letztes_fz=letztes_fahrzeug())


# ----------------------------------------------------------------------
#  FIN-Auswertung
# ----------------------------------------------------------------------
WMI = {
    "WVW": "Volkswagen", "WV1": "VW Nutzfahrzeuge", "WV2": "VW Nutzfahrzeuge", "WV3": "VW Nutzfahrzeuge",
    "WAU": "Audi", "WUA": "Audi", "WBA": "BMW", "WBS": "BMW M", "WBY": "BMW i",
    "WDB": "Mercedes-Benz", "WDC": "Mercedes-Benz", "WDD": "Mercedes-Benz", "WDF": "Mercedes-Benz",
    "WMW": "MINI", "WF0": "Ford", "W0L": "Opel", "W0V": "Opel", "WP0": "Porsche",
    "WJM": "Iveco", "WMA": "MAN", "WME": "smart", "WKK": "Setra",
    "VF1": "Renault", "VF3": "Peugeot", "VF7": "Citroën", "VR1": "DS Automobiles",
    "YV1": "Volvo", "YV4": "Volvo", "YV2": "Volvo Trucks", "YV3": "Volvo Trucks",
    "TMB": "Škoda", "VSS": "SEAT", "UU1": "Dacia", "ZFA": "Fiat", "ZFF": "Ferrari", "ZAR": "Alfa Romeo",
    "SAL": "Land Rover", "SAJ": "Jaguar", "SJN": "Nissan", "VNK": "Toyota",
    "JTD": "Toyota", "JHM": "Honda", "JN1": "Nissan", "JMZ": "Mazda", "JS3": "Suzuki",
    "KMH": "Hyundai", "KNA": "Kia", "KNE": "Kia", "TRU": "Audi",
    "1FA": "Ford", "1G1": "Chevrolet", "1C4": "Chrysler", "1J4": "Jeep",
    "VF6": "Renault Trucks", "XTA": "Lada", "ZCF": "Iveco",
}
_JAHRE = "ABCDEFGHJKLMNPRSTVWXY"


def fin_pruefziffer_ok(fin):
    werte = {c: i for i, c in enumerate("0123456789")}
    werte.update(dict(zip("ABCDEFGH", range(1, 9))))
    werte.update(dict(zip("JKLMN", range(1, 6))))
    werte.update({"P": 7, "R": 9})
    werte.update(dict(zip("STUVWXYZ", range(2, 10))))
    gew = [8, 7, 6, 5, 4, 3, 2, 10, 0, 9, 8, 7, 6, 5, 4, 3, 2]
    try:
        rest = sum(werte[c] * g_ for c, g_ in zip(fin, gew)) % 11
    except KeyError:
        return False
    return fin[8] == ("X" if rest == 10 else str(rest))


def fin_modelljahr(fin):
    c = fin[9]
    if c.isdigit() and c != "0":
        return 2000 + int(c)
    if c in _JAHRE:
        jahr = 2010 + _JAHRE.index(c)
        return jahr - 30 if jahr > date.today().year + 1 else jahr
    return None


@app.route("/api/fin/<fin>")
def api_fin(fin):
    fin = fin.strip().upper().replace(" ", "")
    if len(fin) != 17 or any(c in "IOQ" for c in fin):
        return jsonify(fehler="Die FIN muss 17 Zeichen haben (ohne I, O, Q). Ältere Fahrzeuge und "
                              "Baumaschinen haben teils eine andere FIN – dann von Hand eintragen.")
    out = {"fin": fin, "infos": [], "felder": {}}
    hersteller = WMI.get(fin[:3])
    if hersteller:
        out["infos"].append(f"Hersteller laut FIN-Kennung ({fin[:3]}): {hersteller}")
        out["felder"]["marke"] = hersteller
    else:
        out["infos"].append(f"Hersteller-Kennung {fin[:3]} ist nicht in der Liste.")
    jahr = fin_modelljahr(fin)
    if jahr:
        out["infos"].append(f"Modelljahr laut Stelle 10: {jahr} (in Europa nur ein Hinweis, "
                            "nicht die Erstzulassung)")
    out["infos"].append("Prüfziffer: " + ("stimmt" if fin_pruefziffer_ok(fin) else
                                          "stimmt nicht (gilt nur für Fahrzeuge für Nordamerika)"))
    try:
        url = f"https://vpic.nhtsa.dot.gov/api/vehicles/DecodeVinValues/{fin}?format=json"
        with urllib.request.urlopen(url, timeout=8) as r:
            res = json.load(r)["Results"][0]
        if res.get("Make") or res.get("Model"):
            f = out["felder"]
            if res.get("Make"):
                f["marke"] = res["Make"].title()
            if res.get("Model"):
                f["modell"] = res["Model"]
            if res.get("DisplacementL"):
                f["hubraum"] = round(float(res["DisplacementL"]) * 1000)
            if res.get("EngineKW"):
                f["kw"] = round(float(res["EngineKW"]))
            elif res.get("EngineHP"):
                f["ps"] = round(float(res["EngineHP"]))
            kraft = {"Gasoline": "Benzin", "Diesel": "Diesel", "Electric": "Elektro"}.get(
                res.get("FuelTypePrimary", ""))
            if kraft:
                f["kraftstoff"] = kraft
            out["infos"].append("NHTSA-Datenbank: Fahrzeug gefunden.")
        else:
            out["infos"].append("NHTSA-Datenbank: keine Daten zu dieser FIN (typisch für "
                                "europäische Fahrzeuge und Baumaschinen).")
    except Exception as ex:
        out["infos"].append(f"NHTSA-Abfrage nicht möglich ({ex.__class__.__name__}).")
    return jsonify(out)


# ----------------------------------------------------------------------
#  Fahrzeuge
# ----------------------------------------------------------------------
SUCHSPALTEN = {"kennzeichen": "Kennzeichen", "marke": "Marke", "modell": "Modell",
               "fin": "Fz.-Ident.-Nr.", "fz_nr": "Int. Fz.-Nr.", "kategorie": "Kategorie"}


@app.route("/")
def start():
    return redirect(url_for("fahrzeuge"))


def fz_liste_url(fz_id=None, kategorie=None):
    """Adresse der Fahrzeugliste mit derselben Suche/Kategorie, aus der man gekommen ist."""
    a = request.args
    kat = kategorie if kategorie is not None else a.get("kat")
    return url_for("fahrzeuge", kat=kat or None, q=a.get("q") or None, col=a.get("col") or None,
                   b=a.get("b") if a.get("b", "*") != "*" else None, fokus=fz_id,
                   _anchor=f"fz{fz_id}" if fz_id else None)


app.jinja_env.globals["fz_liste_url"] = fz_liste_url


def rueck_ziel(ausser=()):
    """Seite, von der man ein Formular geöffnet hat (z. B. Terminübersicht) – dorthin geht es nach dem Speichern zurück.
    Kommt aus dem versteckten Feld „zurueck“, aus ?zurueck= oder aus dem Referer (nur eigene Seiten)."""
    ziel = request.form.get("zurueck") or request.args.get("zurueck") or ""
    if not ziel and request.method == "GET":
        ref = request.referrer or ""
        teile = urlsplit(ref)
        if teile.netloc == request.host:
            ziel = teile.path + (f"?{teile.query}" if teile.query else "")
    pfad = urlsplit(ziel).path
    if (not ziel.startswith("/") or ziel.startswith("//") or "\\" in ziel
            or pfad == request.path or pfad in ausser or pfad.startswith("/static")):
        return ""
    return ziel


app.jinja_env.globals["rueck_ziel"] = rueck_ziel


@app.route("/fahrzeuge")
def fahrzeuge():
    col = request.args.get("col", "kennzeichen")
    if col not in SUCHSPALTEN:
        col = "kennzeichen"
    q = request.args.get("q", "").strip().lower()
    b = request.args.get("b", "*")
    rows = []
    for r in query("SELECT * FROM fahrzeuge ORDER BY fz_nr, id"):
        wert = str(r[col] or "")
        if q and q not in wert.lower():
            continue
        if b == "123" and not wert[:1].isdigit():
            continue
        if b not in ("*", "123") and wert[:1].upper() != b:
            continue
        rows.append(r)
    gruppen = {}
    for r in rows:
        gruppen.setdefault((r["kategorie"] or "").strip(), []).append(r)
    gruppen = dict(sorted(gruppen.items(), key=lambda kv: kv[0].lower()))
    return render_template("fahrzeuge.html", gruppen=gruppen, anzahl=len(rows), col=col, q=q, b=b,
                           suchspalten=SUCHSPALTEN, offen=bool(q or b != "*"),
                           oeffne=request.args.get("kat"), fokus=request.args.get("fokus", type=int),
                           buchstaben=["*", *"ABCDEFGHIJKLMNOPQRSTUVWXYZ", "123"])


def fz_formular(id_=None):
    if id_:
        g.letztes_fz = id_            # „Zuletzt bearbeitetes Fahrzeug“ für den Rückweg (z. B. nach dem Lieferschein-Import)
    if request.method == "POST":
        d = formdaten(FZ_FELDER, zahlenfelder=("keine_hu", "fz_nr", "hubraum", "ps", "kw", "tachostand", "km_stand", "kundendienst_stand"),
                      idfelder=("kunde_id",))
        d["kennzeichen"] = d["kennzeichen"].upper()
        d["fin"] = d["fin"].upper()
        if not (d["kennzeichen"] or d["fin"] or d["marke"].strip() or d["modell"].strip()):   # z. B. Radlader ohne Kennzeichen
            return render_fz(id_, d, "Bitte mindestens Kennzeichen, Fz.-Ident.-Nr., Marke oder Modell eingeben.")
        if not d["fz_nr"]:  # nächste freie Nummer innerhalb der Kategorie
            d["fz_nr"] = query("SELECT COALESCE(MAX(fz_nr), 0) + 1 FROM fahrzeuge WHERE kategorie=?",
                               (d["kategorie"],), one=True)[0]
        id_ = speichern("fahrzeuge", d, id_)
        db().execute("DELETE FROM termine WHERE fahrzeug_id=?", (id_,))
        arten, daten, notizen = (request.form.getlist(k) for k in ("t_art", "t_datum", "t_notiz"))
        for i, datum in enumerate(daten):
            datum = termin_iso(datum)                # SP monatsgenau (Tag 01), §57b mit Tag
            if datum:
                db().execute("INSERT INTO termine (fahrzeug_id, art, datum, notiz) VALUES (?,?,?,?)",
                             (id_, arten[i].strip(), datum.strip(), notizen[i].strip()))
        db().commit()
        return redirect(rueck_ziel(("/fahrzeuge",)) or fz_liste_url(id_, d["kategorie"].strip()))
    daten = None
    if id_:
        daten = query("SELECT * FROM fahrzeuge WHERE id=?", (id_,), one=True)
        if not daten:
            abort(404)
    return render_fz(id_, daten)


def render_fz(id_, daten, fehler=None):
    kategorien = [r[0] for r in query(
        "SELECT DISTINCT kategorie FROM fahrzeuge WHERE kategorie!='' ORDER BY kategorie")]
    historie = query("""SELECT n.*, (SELECT COUNT(*) FROM positionen p WHERE p.nachweis_id=n.id) AS anzahl
                        FROM nachweise n WHERE fahrzeug_id=? ORDER BY datum DESC, id DESC""",
                     (id_,)) if id_ else []
    scheine = query("SELECT * FROM fahrzeug_scheine WHERE fahrzeug_id=? ORDER BY id", (id_,)) if id_ else []
    dokumente = query("SELECT * FROM dokumente WHERE fahrzeug_id=? ORDER BY art, titel, id", (id_,)) if id_ else []
    dok_aehnlich = []
    if id_ and daten and (daten["marke"] or "").strip() and (daten["modell"] or "").strip():   # Unterlagen von Fahrzeugen gleichen Modells
        dok_aehnlich = query("""SELECT d.*, f.kennzeichen FROM dokumente d JOIN fahrzeuge f ON f.id=d.fahrzeug_id
                                WHERE d.fahrzeug_id!=? AND lower(f.marke)=lower(?) AND lower(f.modell)=lower(?)
                                ORDER BY d.art, d.titel""", (id_, daten["marke"].strip(), daten["modell"].strip()))
    termine_fz = query("SELECT * FROM termine WHERE fahrzeug_id=? ORDER BY datum", (id_,)) if id_ else []
    uvv_fz = query("SELECT * FROM uvv_pruefungen WHERE fahrzeug_id=? ORDER BY datum DESC, id DESC", (id_,)) if id_ else []
    kat_ohne_hu = {r[0] for r in query("SELECT kategorie FROM kategorie_einstellungen WHERE keine_hu=1")}
    return render_template(
        "fahrzeug_form.html", f=daten, id=id_, fehler=fehler, kategorien=kategorien,
        kat_ohne_hu=kat_ohne_hu,
        termine=termine_fz, termin_arten=TERMIN_ARTEN, scheine=scheine, dokumente=dokumente, dok_aehnlich=dok_aehnlich,
        dok_arten=DOK_ARTEN,
        kunden=query("SELECT * FROM kunden ORDER BY firma"), historie=historie, uvv_fz=uvv_fz,
        fz_klassen=FZ_KLASSEN, rdks=RDKS, kraftstoff=KRAFTSTOFF, ja_nein=JA_NEIN,
        plakette=PLAKETTE, emission=EMISSION, getriebe=GETRIEBE)


@app.route("/fahrzeug/neu", methods=["GET", "POST"])
def fahrzeug_neu():
    return fz_formular()


@app.route("/fahrzeug/<int:id_>", methods=["GET", "POST"])
def fahrzeug_bearbeiten(id_):
    return fz_formular(id_)


@app.post("/fahrzeug/<int:id_>/loeschen")
def fahrzeug_loeschen(id_):
    for s in query("SELECT * FROM fahrzeug_scheine WHERE fahrzeug_id=?", (id_,)):
        _schein_datei_loeschen(s)
    db().execute("DELETE FROM fahrzeug_scheine WHERE fahrzeug_id=?", (id_,))
    db().execute("UPDATE dokumente SET fahrzeug_id=NULL WHERE fahrzeug_id=?", (id_,))     # Unterlagen bleiben als „allgemein“ erhalten
    db().execute("DELETE FROM termine WHERE fahrzeug_id=?", (id_,))
    db().execute("DELETE FROM fahrzeuge WHERE id=?", (id_,))
    db().commit()
    return redirect(rueck_ziel(("/fahrzeuge",)) or fz_liste_url())


# ----------------------------------------------------------------------
#  Dokumente (Ersatzteillisten, Anleitungen, Wartungspläne …) – zu einem Fahrzeug oder allgemein
# ----------------------------------------------------------------------
SERVICE_EXTERN = "Service-Nachweis (extern)"
DOK_ARTEN = ["Ersatzteilliste", "Bedienungsanleitung", "Wartungsplan / Serviceheft", "Schaltplan", "Prüfbericht",
             "Rechnung / Beleg", SERVICE_EXTERN, "Anfrage", "Angebot", "Bestellung", "Lieferschein", "Sonstiges"]
DOK_ENDUNGEN = {".pdf": "application/pdf", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png",
                ".webp": "image/webp", ".gif": "image/gif", ".txt": "text/plain; charset=utf-8", ".csv": "text/csv; charset=utf-8",
                ".doc": "application/msword", ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                ".xls": "application/vnd.ms-excel", ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                ".odt": "application/vnd.oasis.opendocument.text", ".ods": "application/vnd.oasis.opendocument.spreadsheet",
                ".zip": "application/zip"}
DOK_INLINE = {".pdf", ".jpg", ".jpeg", ".png", ".webp", ".gif", ".txt"}


def _dok_ordner():
    ordner = os.path.join(os.path.dirname(DB) or ".", "dokumente")
    os.makedirs(ordner, exist_ok=True)
    return ordner


def _fz_auswahl():
    return query("SELECT id, kennzeichen, marke, modell, kategorie FROM fahrzeuge ORDER BY kategorie, kennzeichen, marke")


def _meldung_url(ziel, status, text):
    sep = "&" if "?" in ziel.split("#")[0] else "?"
    teile = ziel.split("#", 1)
    from urllib.parse import quote
    return f"{teile[0]}{sep}etikett={status}&meldung={quote(text)}" + (f"#{teile[1]}" if len(teile) > 1 else "")


@app.route("/dokumente")
def dokumente_liste():
    q = request.args.get("q", "").strip().lower()
    art = request.args.get("art", "")
    fz = request.args.get("fz", "")
    rows = query("""SELECT d.*, f.kennzeichen, f.marke, f.modell FROM dokumente d
                    LEFT JOIN fahrzeuge f ON f.id=d.fahrzeug_id ORDER BY d.art, d.titel, d.id""")
    if art:
        rows = [r for r in rows if r["art"] == art]
    if fz == "0":
        rows = [r for r in rows if not r["fahrzeug_id"]]
    elif fz.isdigit():
        rows = [r for r in rows if r["fahrzeug_id"] == int(fz)]
    if q:
        rows = [r for r in rows if q in " ".join(str(r[k] or "") for k in ("titel", "dateiname", "art", "kennzeichen", "marke", "modell")).lower()]
    return render_template("dokumente.html", rows=rows, q=q, art=art, fz=fz, arten=DOK_ARTEN, fahrzeuge=_fz_auswahl())


@app.post("/dokumente/hochladen")
def dokument_hochladen():
    fid = request.form.get("fahrzeug_id", type=int) or None
    if fid and not query("SELECT id FROM fahrzeuge WHERE id=?", (fid,), one=True):
        fid = None
    art = request.form.get("art", "").strip() or "Sonstiges"
    titel = request.form.get("titel", "").strip()
    ziel = _sicheres_ziel(request.form.get("weiter", "")) if request.form.get("weiter") else url_for("dokumente_liste")
    gespeichert = uebersprungen = 0
    for datei in request.files.getlist("dateien"):
        if not datei or not datei.filename:
            continue
        original = os.path.basename(datei.filename)
        ende = os.path.splitext(original)[1].lower()
        if ende not in DOK_ENDUNGEN:
            uebersprungen += 1
            continue
        name = f"{secrets.token_hex(8)}{ende}"
        pfad = os.path.join(_dok_ordner(), name)
        datei.save(pfad)
        db().execute("INSERT INTO dokumente (fahrzeug_id, art, titel, dateiname, datei, groesse, erstellt) VALUES (?,?,?,?,?,?,?)",
                     (fid, art, titel or os.path.splitext(original)[0], original, name, os.path.getsize(pfad),
                      datetime.now().isoformat(timespec="seconds")))
        gespeichert += 1
    db().commit()
    if uebersprungen:
        return redirect(_meldung_url(ziel, "fehler", f"{gespeichert} Datei(en) gespeichert, {uebersprungen} übersprungen – "
                                     "Dateityp nicht erlaubt (erlaubt: PDF, Bilder, Word, Excel, OpenOffice, TXT, CSV, ZIP)."))
    if gespeichert:
        return redirect(_meldung_url(ziel, "ok", f"{gespeichert} Dokument(e) gespeichert."))
    return redirect(_meldung_url(ziel, "fehler", "Bitte eine Datei auswählen."))


# ----------------------------------------------------------------------
#  Filterlager: Filter fotografieren → Lagerliste, dazu Auswertung „wird er noch gebraucht?“
# ----------------------------------------------------------------------
FILTER_ARTEN = ["Ölfilter", "Luftfilter", "Kraftstofffilter", "Innenraumfilter", "Hydraulikfilter", "Sonstiger Filter"]


def _fl_nutzung(zeilen):
    import filterlager as FL
    pos = query("""SELECT p.nachweis_id, p.artnummer, p.bezeichnung, p.menge, n.datum, n.fahrzeug_id
                   FROM positionen p JOIN nachweise n ON n.id = p.nachweis_id""")
    return FL.nutzung(pos, zeilen)


@app.route("/filterlager")
def filterlager_liste():
    q = request.args.get("q", "").strip().lower()
    zeige = request.args.get("zeige", "")
    monate = request.args.get("monate", 12, type=int)
    alle = query("SELECT * FROM filterlager ORDER BY art, artnummer")
    nutz = _fl_nutzung(alle)
    grenze = (date.today() - timedelta(days=30 * monate)).isoformat()
    zeilen = []
    for f in alle:
        n = nutz[f["id"]]
        status = "nie" if not n["anzahl"] else ("selten" if n["zuletzt"] < grenze else "ok")
        if q and q not in " ".join([f["artnummer"], f["bezeichnung"], f["hersteller"], f["art"], f["ort"], f["notiz"]]).lower():
            continue
        if zeige == "nie" and status != "nie" or zeige == "selten" and status not in ("nie", "selten") or zeige == "leer" and f["bestand"] > 0:
            continue
        zeilen.append(dict(f, n=n, status=status))
    zahlen = {"gesamt": len(alle), "stueck": sum(f["bestand"] for f in alle),
              "nie": sum(1 for f in alle if not nutz[f["id"]]["anzahl"]),
              "selten": sum(1 for f in alle if nutz[f["id"]]["anzahl"] and nutz[f["id"]]["zuletzt"] < grenze)}
    return render_template("filterlager.html", info=request.args.get("info", ""), zeilen=zeilen, q=request.args.get("q", ""), zeige=zeige, monate=monate, zahlen=zahlen)


@app.route("/filterfoto/<name>")
def filterfoto(name):
    import filterlager as FL
    if not re.fullmatch(r"(k_)?(tmp_)?[0-9a-f]{16}\.jpg", name):
        abort(404)
    pfad = os.path.join(FL.ordner(DB), name)
    if not os.path.exists(pfad):
        abort(404)
    return send_file(pfad, mimetype="image/jpeg", max_age=3600)


@app.route("/filterlager/neu")
def filterlager_neu():
    heute = query("SELECT id, artnummer, bezeichnung, bestand FROM filterlager WHERE erstellt LIKE ? ORDER BY id DESC",
                  (date.today().isoformat() + "%",))
    orte = [r["ort"] for r in query("SELECT DISTINCT ort FROM filterlager WHERE ort != '' ORDER BY ort")]
    return render_template("filterlager_neu.html", arten=FILTER_ARTEN, heute=heute, orte=orte)


@app.post("/filterlager/erkennen")
def filterlager_erkennen():
    """Foto entgegennehmen, Beschriftung lesen und Vorschläge liefern (Nummer, Hersteller, Art, vorhandener Eintrag)."""
    import filterlager as FL
    f = request.files.get("foto")
    if not f:
        return jsonify(fehler="Kein Foto erhalten."), 400
    ziel = FL.ordner(DB)
    FL.aufraeumen(ziel)
    try:
        tmp = FL.foto_speichern(f.read(), ziel, prefix="tmp_")
    except Exception:
        return jsonify(fehler="Das Bild konnte nicht gelesen werden."), 400
    text = ""
    try:
        text = FL.text_lesen(os.path.join(ziel, tmp))
    except Exception:
        pass
    kand = FL.kandidaten(text)
    vorschlag = {"artnummer": kand[0] if kand else "", "hersteller": FL.hersteller_raten(text),
                 "art": FL.art_art(kand[0], text) if kand else "", "bezeichnung": ""}
    treffer = {}
    for k in kand[:5]:
        vorh = _fl_finden(k)
        if vorh:
            treffer = {"id": vorh["id"], "artnummer": vorh["artnummer"], "bezeichnung": vorh["bezeichnung"], "bestand": vorh["bestand"]}
            vorschlag["artnummer"] = vorh["artnummer"]
            break
    if not treffer:                                           # kennen wir die Nummer aus der Artikelliste (Lieferscheine, Excel-Import)?
        for k in kand[:5]:
            a = next((x for x in _artikel_alle() if FL.norm(x["artnummer"]) == FL.norm(k) and len(FL.norm(k)) >= 4), None)
            if a:
                vorschlag.update(artnummer=a["artnummer"], bezeichnung=a["bezeichnung"], hersteller=a["hersteller"] or vorschlag["hersteller"])
                break
    return jsonify(tmp=tmp, kandidaten=kand, text=text[:1500], vorschlag=vorschlag, vorhanden=treffer)


def _fl_artikel_sync(artnummer, bezeichnung="", hersteller="", art="", notiz=""):
    """Filter auch in der Artikelliste führen (Warengruppe „Filter“): neu anlegen oder nur leere Felder ergänzen. → "neu" | "ergaenzt" | ""."""
    import filterlager as FL
    k = FL.norm(artnummer)
    if len(k) < 3:
        return ""
    bez = (bezeichnung or "").strip() or f"{art or 'Filter'} {artnummer}".strip()
    vorh = next((a for a in query("SELECT * FROM artikel") if FL.gleich(a["artnummer"], artnummer)), None)
    if vorh:
        db().execute("UPDATE artikel SET bezeichnung=CASE WHEN bezeichnung='' THEN ? ELSE bezeichnung END, "
                     "hersteller=CASE WHEN hersteller='' THEN ? ELSE hersteller END, "
                     "warengruppe=CASE WHEN warengruppe='' THEN 'Filter' ELSE warengruppe END, "
                     "einheit=CASE WHEN einheit='' THEN 'Stk' ELSE einheit END WHERE id=?", (bez, hersteller or "", vorh["id"]))
        return "ergaenzt"
    db().execute("INSERT INTO artikel (artnummer, bezeichnung, hersteller, warengruppe, einheit, notiz) VALUES (?,?,?,?,?,?)",
                 (artnummer.strip(), bez, hersteller or "", "Filter", "Stk", (notiz or "")[:300]))
    return "neu"


@app.post("/filterlager/in-artikel")
def filterlager_in_artikel():
    """Alle Filter aus dem Lager in die Artikelliste übernehmen (nachträglich für bereits erfasste Filter)."""
    neu = erg = 0
    for f in query("SELECT * FROM filterlager"):
        r = _fl_artikel_sync(f["artnummer"], f["bezeichnung"], f["hersteller"], f["art"], f["notiz"])
        neu += r == "neu"
        erg += r == "ergaenzt"
    db().commit()
    return redirect(url_for("filterlager_liste", info=f"Artikelliste: {neu} neu angelegt, {erg} bereits vorhanden."))


def _fl_finden(artnummer):
    import filterlager as FL
    k = FL.norm(artnummer)
    if len(k) < 3:
        return None
    return next((r for r in query("SELECT * FROM filterlager") if FL.gleich(r["artnummer"], artnummer)), None)


@app.post("/filterlager/speichern")
def filterlager_speichern():
    import filterlager as FL
    d = request.get_json(silent=True) or request.form
    art = (d.get("artnummer") or "").strip()[:60]
    bez = (d.get("bezeichnung") or "").strip()[:120]
    if not art and not bez:
        return jsonify(fehler="Bitte mindestens eine Nummer oder Bezeichnung eintragen."), 400
    try:
        menge = max(1, int(float(str(d.get("menge") or 1).replace(",", "."))))
    except ValueError:
        menge = 1
    tmp = (d.get("tmp") or "")
    ziel = FL.ordner(DB)
    foto = ""
    if re.fullmatch(r"tmp_[0-9a-f]{16}\.jpg", tmp) and os.path.exists(os.path.join(ziel, tmp)):
        foto = tmp[4:]
        os.replace(os.path.join(ziel, tmp), os.path.join(ziel, foto))
        if os.path.exists(os.path.join(ziel, "k_" + tmp)):
            os.replace(os.path.join(ziel, "k_" + tmp), os.path.join(ziel, "k_" + foto))
    jetzt = datetime.now().isoformat(timespec="seconds")
    vorh = _fl_finden(art) if art else None
    if vorh:                                                   # gleicher Filter schon da → Bestand erhöhen
        neu = vorh["bestand"] + menge
        db().execute("UPDATE filterlager SET bestand=?, geaendert=?, foto=CASE WHEN foto='' THEN ? ELSE foto END, "
                     "ort=CASE WHEN ort='' THEN ? ELSE ort END, bezeichnung=CASE WHEN bezeichnung='' THEN ? ELSE bezeichnung END WHERE id=?",
                     (neu, jetzt, foto, (d.get("ort") or "").strip()[:60], bez, vorh["id"]))
        _fl_artikel_sync(art, bez or vorh["bezeichnung"], (d.get("hersteller") or vorh["hersteller"] or "").strip(), (d.get("art") or vorh["art"] or "").strip())
        db().commit()
        return jsonify(ok=True, id=vorh["id"], text=f"{art}: Bestand um {menge} erhöht (jetzt {neu}).")
    cur = db().execute("INSERT INTO filterlager (artnummer, bezeichnung, hersteller, art, bestand, ort, foto, notiz, erstellt, geaendert) "
                       "VALUES (?,?,?,?,?,?,?,?,?,?)",
                       (art, bez, (d.get("hersteller") or "").strip()[:60], (d.get("art") or "").strip()[:40], menge,
                        (d.get("ort") or "").strip()[:60], foto, (d.get("notiz") or "").strip()[:300], jetzt, jetzt))
    ar = _fl_artikel_sync(art, bez, (d.get("hersteller") or "").strip(), (d.get("art") or "").strip(), (d.get("notiz") or "").strip()) if art else ""
    db().commit()
    return jsonify(ok=True, id=cur.lastrowid, text=f"{art or bez}: neu im Lager ({menge} Stück)." + (" Auch in den Artikeln angelegt." if ar == "neu" else ""))


@app.route("/filterlager/zusammenfuehren", methods=["GET", "POST"])
def filterlager_zusammenfuehren():
    """Einträge mit derselben Nummer in anderer Schreibweise (z. B. „HU 945/2“ und „HU 945/2 x“) zu einem Eintrag vereinen."""
    import filterlager as FL
    gr = FL.gruppen(query("SELECT * FROM filterlager ORDER BY id"))
    if request.method == "POST":
        n = 0
        for g in gr:
            haupt = max(g, key=lambda f: (len(FL.norm(f["artnummer"])), bool(f["foto"]), bool(f["bezeichnung"])))   # längste Schreibweise bleibt
            rest = [f for f in g if f["id"] != haupt["id"]]
            summe = sum(f["bestand"] for f in g)
            foto = haupt["foto"] or next((f["foto"] for f in rest if f["foto"]), "")
            db().execute("UPDATE filterlager SET bestand=?, foto=?, bezeichnung=CASE WHEN bezeichnung='' THEN ? ELSE bezeichnung END, "
                         "ort=CASE WHEN ort='' THEN ? ELSE ort END WHERE id=?",
                         (summe, foto, next((f["bezeichnung"] for f in rest if f["bezeichnung"]), ""), next((f["ort"] for f in rest if f["ort"]), ""), haupt["id"]))
            for f in rest:
                if f["foto"] and f["foto"] != foto:
                    for nm in (f["foto"], "k_" + f["foto"]):
                        try:
                            os.unlink(os.path.join(FL.ordner(DB), nm))
                        except OSError:
                            pass
                db().execute("DELETE FROM filterlager WHERE id=?", (f["id"],))
                n += 1
        db().commit()
        return redirect(url_for("filterlager_liste", info=f"{n} doppelte Einträge zusammengeführt."))
    return render_template("filterlager_zusammenfuehren.html", gruppen=gr)


@app.route("/filterlager/<int:id_>", methods=["GET", "POST"])
def filterlager_bearbeiten(id_):
    f = query("SELECT * FROM filterlager WHERE id=?", (id_,), one=True)
    if not f:
        abort(404)
    if request.method == "POST":
        try:
            bestand = max(0, int(float(request.form.get("bestand", "0").replace(",", "."))))
        except ValueError:
            bestand = f["bestand"]
        db().execute("UPDATE filterlager SET artnummer=?, bezeichnung=?, hersteller=?, art=?, bestand=?, ort=?, notiz=?, geaendert=? WHERE id=?",
                     (request.form.get("artnummer", "").strip(), request.form.get("bezeichnung", "").strip(),
                      request.form.get("hersteller", "").strip(), request.form.get("art", "").strip(), bestand,
                      request.form.get("ort", "").strip(), request.form.get("notiz", "").strip(),
                      datetime.now().isoformat(timespec="seconds"), id_))
        _fl_artikel_sync(request.form.get("artnummer", ""), request.form.get("bezeichnung", ""), request.form.get("hersteller", "").strip(),
                         request.form.get("art", "").strip(), request.form.get("notiz", ""))
        db().commit()
        return redirect(url_for("filterlager_liste"))
    n = _fl_nutzung([f])[id_]
    fahrz = {r["id"]: r for r in query("SELECT id, kennzeichen, marke, modell FROM fahrzeuge")}
    import filterlager as FL
    art_mod = next((a for a in query("SELECT * FROM artikel WHERE modell_glb != '' OR modell_usdz != ''")
                    if f["artnummer"] and FL.gleich(a["artnummer"], f["artnummer"])), None)
    return render_template("filterlager_form.html", f=f, n=n, fahrz=fahrz, arten=FILTER_ARTEN, art_mod=art_mod)


@app.post("/filterlager/<int:id_>/bestand")
def filterlager_bestand(id_):
    f = query("SELECT bestand FROM filterlager WHERE id=?", (id_,), one=True)
    if not f:
        abort(404)
    delta = request.get_json(silent=True, force=True) or {}
    neu = max(0, f["bestand"] + int(delta.get("delta", 0)))
    db().execute("UPDATE filterlager SET bestand=?, geaendert=? WHERE id=?", (neu, datetime.now().isoformat(timespec="seconds"), id_))
    db().commit()
    return jsonify(bestand=neu)


@app.post("/filterlager/<int:id_>/loeschen")
def filterlager_loeschen(id_):
    import filterlager as FL
    f = query("SELECT foto FROM filterlager WHERE id=?", (id_,), one=True)
    if f and f["foto"]:
        for n in (f["foto"], "k_" + f["foto"]):
            try:
                os.unlink(os.path.join(FL.ordner(DB), n))
            except OSError:
                pass
    db().execute("DELETE FROM filterlager WHERE id=?", (id_,))
    db().commit()
    return redirect(url_for("filterlager_liste"))


# --- Externer Service an einer Maschine/einem Fahrzeug: Nachweis (Rechnung, Servicebericht) scannen, fotografieren oder hochladen ---
@app.post("/scan/start")
def scan_start_json():
    """Wie scan_start, aber ohne Weiterleitung (für Seiten, die selbst auf den Scan warten)."""
    _ls_aufraeumen()
    db().execute("UPDATE scanauftraege SET status='fehler', fehler='abgebrochen' WHERE status IN ('offen','laeuft')")
    cur = db().execute("INSERT INTO scanauftraege (erstellt) VALUES (?)", (datetime.now().strftime("%Y-%m-%d %H:%M:%S"),))
    db().commit()
    return jsonify(id=cur.lastrowid)


@app.route("/fahrzeug/<int:id_>/service-nachweis", methods=["GET", "POST"])
def service_nachweis(id_):
    fz = query("SELECT * FROM fahrzeuge WHERE id=?", (id_,), one=True)
    if not fz:
        abort(404)
    zurueck = url_for("fahrzeug_bearbeiten", id_=id_) + "#dokumente"
    if request.method == "POST":
        from lieferschein_import import bilder_zu_pdf
        datum = request.form.get("datum", "").strip() or date.today().isoformat()
        firma = request.form.get("firma", "").strip()[:80]
        was = request.form.get("was", "").strip()[:120]
        zaehlt = request.form.get("kundendienst") == "1"
        stand = request.form.get("stand", type=int) or 0
        try:
            d = datetime.strptime(datum, "%Y-%m-%d")
        except ValueError:
            return redirect(_meldung_url(url_for("service_nachweis", id_=id_), "fehler", "Bitte ein gültiges Datum angeben."))
        seiten = [f.read() for f in request.files.getlist("fotos") if f and f.filename]
        dateien = [f for f in request.files.getlist("dateien") if f and f.filename]
        if not seiten and not dateien:
            return redirect(_meldung_url(url_for("service_nachweis", id_=id_), "fehler", "Bitte erst scannen, fotografieren oder eine Datei wählen."))
        titel = f"Externer Service {d.strftime('%d.%m.%Y')}" + (f" – {firma}" if firma else "") + (f" – {was}" if was else "")
        gespeichert = 0
        def ablegen(inhalt, original, ende):
            nonlocal gespeichert
            name = f"{secrets.token_hex(8)}{ende}"
            pfad = os.path.join(_dok_ordner(), name)
            with open(pfad, "wb") as fh:
                fh.write(inhalt)
            db().execute("INSERT INTO dokumente (fahrzeug_id, art, titel, dateiname, datei, groesse, erstellt) VALUES (?,?,?,?,?,?,?)",
                         (id_, SERVICE_EXTERN, titel, original, name, len(inhalt), datetime.now().isoformat(timespec="seconds")))
            gespeichert += 1
        try:
            if seiten:                                           # Fotos/Scan-Seiten → ein PDF
                teile = [b if b.startswith(b"%PDF") else bilder_zu_pdf([b]) for b in seiten]       # Scan-PDFs und Fotos zu einem PDF zusammenfügen
                if len(teile) == 1:
                    pdf = teile[0]
                else:
                    import io
                    from pypdf import PdfReader, PdfWriter
                    w = PdfWriter()
                    for t in teile:
                        for sei in PdfReader(io.BytesIO(t)).pages:
                            w.add_page(sei)
                    o = io.BytesIO(); w.write(o); pdf = o.getvalue()
                ablegen(pdf, f"Service_{d.strftime('%Y-%m-%d')}.pdf", ".pdf")
            for f in dateien:
                original = os.path.basename(f.filename)
                ende = os.path.splitext(original)[1].lower()
                if ende not in DOK_ENDUNGEN:
                    continue
                ablegen(f.read(), original, ende)
        except Exception as e:
            return redirect(_meldung_url(url_for("service_nachweis", id_=id_), "fehler", f"Konnte nicht gespeichert werden: {e}"))
        if gespeichert and zaehlt:
            kundendienst_nachtragen(id_, d.strftime("%Y-%m-%d"), stand, request.form.get("stand_einheit"))
        db().commit()
        if not gespeichert:
            return redirect(_meldung_url(url_for("service_nachweis", id_=id_), "fehler", "Dateityp nicht erlaubt."))
        return redirect(_meldung_url(zurueck, "ok", "Service-Nachweis gespeichert." + (" Letzter Kundendienst aktualisiert." if zaehlt else "")))
    fruehere = query("SELECT id, titel, erstellt FROM dokumente WHERE fahrzeug_id=? AND art=? ORDER BY id DESC", (id_, SERVICE_EXTERN))
    return render_template("service_nachweis.html", fz=fz, fruehere=fruehere, heute=date.today().isoformat(), zurueck=zurueck)


@app.route("/dokument/<int:did>")
def dokument_ansehen(did):
    d = query("SELECT * FROM dokumente WHERE id=?", (did,), one=True)
    if not d:
        abort(404)
    pfad = os.path.join(_dok_ordner(), d["datei"])
    if not os.path.exists(pfad):
        abort(404)
    ende = os.path.splitext(d["datei"])[1].lower()
    from urllib.parse import quote
    modus = "inline" if ende in DOK_INLINE and not request.args.get("download") else "attachment"
    with open(pfad, "rb") as f:
        daten = f.read()
    return Response(daten, mimetype=DOK_ENDUNGEN.get(ende, "application/octet-stream"),
                    headers={"Content-Disposition": f"{modus}; filename*=UTF-8''{quote(d['dateiname'])}",
                             "X-Content-Type-Options": "nosniff"})


@app.post("/dokument/<int:did>/aendern")
def dokument_aendern(did):
    d = query("SELECT * FROM dokumente WHERE id=?", (did,), one=True)
    if not d:
        abort(404)
    fid = request.form.get("fahrzeug_id", type=int) or None
    if fid and not query("SELECT id FROM fahrzeuge WHERE id=?", (fid,), one=True):
        fid = None
    db().execute("UPDATE dokumente SET art=?, titel=?, fahrzeug_id=? WHERE id=?",
                 (request.form.get("art", "").strip() or d["art"], request.form.get("titel", "").strip() or d["titel"], fid, did))
    db().commit()
    return redirect(_sicheres_ziel(request.form.get("weiter", "")) if request.form.get("weiter") else url_for("dokumente_liste"))


@app.post("/dokument/<int:did>/loeschen")
def dokument_loeschen(did):
    d = query("SELECT * FROM dokumente WHERE id=?", (did,), one=True)
    if not d:
        abort(404)
    try:
        os.remove(os.path.join(_dok_ordner(), d["datei"]))
    except OSError:
        pass
    db().execute("DELETE FROM dokumente WHERE id=?", (did,))
    db().commit()
    return redirect(_sicheres_ziel(request.form.get("weiter", "")) if request.form.get("weiter") else url_for("dokumente_liste"))


@app.template_filter("groesse")
def groesse_filter(n):
    n = n or 0
    return f"{n / 1024 / 1024:.1f} MB".replace(".", ",") if n >= 1024 * 1024 else f"{max(1, round(n / 1024))} KB"


# ----------------------------------------------------------------------
#  Fahrzeugschein (Zulassungsbescheinigung Teil I) hinterlegen / auslesen
# ----------------------------------------------------------------------
SCHEIN_ENDUNGEN = {".pdf": "application/pdf", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png",
                   ".webp": "image/webp", ".gif": "image/gif"}


def _scheine_ordner():
    ordner = os.path.join(os.path.dirname(DB) or ".", "scheine")
    os.makedirs(ordner, exist_ok=True)
    return ordner


def _schein_datei_loeschen(s):
    try:
        os.remove(os.path.join(_scheine_ordner(), s["datei"]))
    except OSError:
        pass


@app.post("/fahrzeug/<int:id_>/schein")
def schein_hochladen(id_):
    if not query("SELECT id FROM fahrzeuge WHERE id=?", (id_,), one=True):
        abort(404)
    for datei in request.files.getlist("scheine"):
        if not datei or not datei.filename:
            continue
        ende = os.path.splitext(datei.filename)[1].lower()
        if ende not in SCHEIN_ENDUNGEN:
            continue
        name = f"{id_}_{secrets.token_hex(6)}{ende}"
        datei.save(os.path.join(_scheine_ordner(), name))
        db().execute("INSERT INTO fahrzeug_scheine (fahrzeug_id, dateiname, datei, erstellt) VALUES (?,?,?,?)",
                     (id_, os.path.basename(datei.filename), name, datetime.now().isoformat(timespec="seconds")))
    db().commit()
    return redirect(url_for("fahrzeug_bearbeiten", id_=id_) + "#schein")


@app.route("/schein/<int:sid>")
def schein_ansehen(sid):
    s = query("SELECT * FROM fahrzeug_scheine WHERE id=?", (sid,), one=True)
    if not s:
        abort(404)
    pfad = os.path.join(_scheine_ordner(), s["datei"])
    if not os.path.exists(pfad):
        abort(404)
    with open(pfad, "rb") as f:
        daten = f.read()
    return Response(daten, mimetype=SCHEIN_ENDUNGEN.get(os.path.splitext(s["datei"])[1], "application/octet-stream"),
                    headers={"Content-Disposition": "inline"})


@app.post("/schein/<int:sid>/loeschen")
def schein_loeschen(sid):
    s = query("SELECT * FROM fahrzeug_scheine WHERE id=?", (sid,), one=True)
    if not s:
        abort(404)
    _schein_datei_loeschen(s)
    db().execute("DELETE FROM fahrzeug_scheine WHERE id=?", (sid,))
    db().commit()
    return redirect(url_for("fahrzeug_bearbeiten", id_=s["fahrzeug_id"]) + "#schein")


@app.post("/schein/<int:sid>/auslesen")
def schein_auslesen(sid):
    from schein_import import auslesen
    s = query("SELECT * FROM fahrzeug_scheine WHERE id=?", (sid,), one=True)
    if not s:
        abort(404)
    try:
        with open(os.path.join(_scheine_ordner(), s["datei"]), "rb") as f:
            felder, text, unsicher = auslesen(f.read(), s["datei"])
    except Exception as e:      # fehlende Texterkennung, defekte Datei ...
        return jsonify(fehler=str(e)[:300])
    return jsonify(felder=felder, unsicher=unsicher, text=text[:2000])


# ----------------------------------------------------------------------
#  Kunden
# ----------------------------------------------------------------------
@app.route("/kunden")
def kunden():
    q = request.args.get("q", "").strip().lower()
    rows = [k for k in query("SELECT * FROM kunden ORDER BY firma")
            if not q or q in " ".join(str(v) for v in dict(k).values()).lower()]
    return render_template("kunden.html", kunden=rows, q=q)


def kunde_formular(id_=None):
    if request.method == "POST":
        d = formdaten(KUNDEN_FELDER)
        if not d["firma"]:
            return render_template("kunde_form.html", k=d, id=id_, fehler="Bitte Name/Firma eingeben.")
        id_ = speichern("kunden", d, id_)
        return redirect(request.form.get("weiter") or rueck_ziel() or url_for("kunden"))
    k = query("SELECT * FROM kunden WHERE id=?", (id_,), one=True) if id_ else None
    if id_ and not k:
        abort(404)
    return render_template("kunde_form.html", k=k, id=id_, fehler=None)


@app.route("/kunde/neu", methods=["GET", "POST"])
def kunde_neu():
    return kunde_formular()


@app.route("/kunde/<int:id_>", methods=["GET", "POST"])
def kunde_bearbeiten(id_):
    return kunde_formular(id_)


@app.post("/kunde/<int:id_>/loeschen")
def kunde_loeschen(id_):
    db().execute("UPDATE fahrzeuge SET kunde_id=NULL WHERE kunde_id=?", (id_,))
    db().execute("UPDATE nachweise SET kunde_id=NULL WHERE kunde_id=?", (id_,))
    db().execute("DELETE FROM kunden WHERE id=?", (id_,))
    db().commit()
    return redirect(url_for("kunden"))


# ----------------------------------------------------------------------
#  Nachweise (Arbeiten am Fahrzeug)
# ----------------------------------------------------------------------
def summen(positionen):
    netto = sum((p["menge"] or 0) * (p["einzelpreis"] or 0) for p in positionen)
    return netto, netto * MWST / 100, netto * (1 + MWST / 100)


@app.route("/nachweise")
def nachweise():
    q = request.args.get("q", "").strip().lower()
    fz = request.args.get("fahrzeug", "")
    rows = query("""SELECT n.*, f.kennzeichen, f.marke, f.modell, k.firma,
                    (SELECT group_concat(bezeichnung, '; ') FROM positionen p WHERE p.nachweis_id=n.id) AS arbeiten
                    FROM nachweise n LEFT JOIN fahrzeuge f ON f.id=n.fahrzeug_id
                    LEFT JOIN kunden k ON k.id=n.kunde_id ORDER BY n.datum DESC, n.id DESC""")
    rows = [r for r in rows
            if (not q or q in " ".join(str(v or "") for v in dict(r).values()).lower())
            and (not fz or str(r["fahrzeug_id"]) == fz)]
    return render_template("nachweise.html", nachweise=rows, q=q, fz=fz,
                           fahrzeuge=query("SELECT id, kennzeichen, marke, modell, fz_nr, kategorie FROM fahrzeuge "
                                           "ORDER BY kategorie, fz_nr, kennzeichen"))


REST_SQL = """SELECT p.*, p.menge - COALESCE((SELECT SUM(z.menge) FROM lieferschein_zuordnung z WHERE z.position_id=p.id), 0) AS rest
              FROM lieferschein_positionen p"""


def lieferscheine_offen():
    """Lieferscheine, bei denen noch Positionen (oder Teilmengen) keinem Nachweis zugeordnet sind."""
    anzahl = {}
    for p in query(REST_SQL):
        if p["rest"] > 0.0001:
            anzahl[p["lieferschein_id"]] = anzahl.get(p["lieferschein_id"], 0) + 1
    rows = query("SELECT * FROM lieferscheine ORDER BY datum DESC, id DESC")
    return [{**dict(r), "anzahl": anzahl[r["id"]]} for r in rows if r["id"] in anzahl]


def _datum_de(iso):
    return ".".join(reversed(iso.split("-"))) if iso else ""


def naechste_vorschlag(monate=6):
    """Vorschlag für „Nächste Wartung“: in 6 Monaten (YYYY-MM); Klimaservice: 24 Monate."""
    heute = date.today()
    gesamt = heute.year * 12 + heute.month - 1 + monate
    return f"{gesamt // 12}-{gesamt % 12 + 1:02d}"


def haken_aus_formular():
    """Angekreuzte Etikett-Kästchen aus dem Formular (JSON-Liste); leer = automatisch aus den Positionen."""
    from etikett import LEFT, RIGHT
    if request.form.get("haken_gesetzt") != "1":
        return ""
    return json.dumps([h for h in request.form.getlist("haken") if h in LEFT + RIGHT], ensure_ascii=False)


@app.post("/api/etikett-haken")
def api_etikett_haken():
    from etikett import haken_aus_positionen
    return jsonify(haken_aus_positionen((request.get_json(silent=True) or {}).get("bez", [])))


KUNDENDIENST_ARTEN = ("Kundendienst", "Inspektion")     # Nachweise dieser Auftragsart zählen als Kundendienst


def fahrzeuge_zur_auswahl(felder, behalten=None):
    """Fahrzeuge für Auswahllisten (Auftrag/Nachweis): ohne Kategorien aus INAKTIV (Schrott/Verkauft) –
    ausser dem bereits gewählten Fahrzeug, damit alte Einträge beim Bearbeiten nicht leer erscheinen."""
    rows = query(f"SELECT id, {felder}, kategorie, fz_nr FROM fahrzeuge ORDER BY kategorie='', kategorie, fz_nr, kennzeichen")
    return [r for r in rows if (r["kategorie"] or "").strip() not in INAKTIV or r["id"] == behalten]


def kundendienst_nachtragen(fahrzeug_id, datum, stand=0, einheit="km"):
    """„Letzter Kundendienst“ (Datum und km-/Std.-Stand) des Fahrzeugs setzen – nur wenn das Datum neuer ist als der bisherige
    Eintrag (bei gleichem Datum wird nur ein fehlender Stand ergänzt)."""
    if fahrzeug_id and re.fullmatch(r"\d{4}-\d{2}-\d{2}", datum or ""):
        stand = int(stand or 0)
        einheit = "h" if einheit == "h" else "km"
        db().execute("UPDATE fahrzeuge SET kundendienst=?, kundendienst_stand=?, kundendienst_einheit=? "
                     "WHERE id=? AND (kundendienst IS NULL OR kundendienst='' OR kundendienst<?)",
                     (datum, stand, einheit, fahrzeug_id, datum))
        if stand:
            db().execute("UPDATE fahrzeuge SET kundendienst_stand=?, kundendienst_einheit=? "
                         "WHERE id=? AND kundendienst=? AND (kundendienst_stand IS NULL OR kundendienst_stand=0)",
                         (stand, einheit, fahrzeug_id, datum))


def nachweis_formular(id_=None):
    if request.method == "POST":
        d = formdaten(NACHWEIS_FELDER, zahlenfelder=("km_stand", "naechste_nach", "klima_fuell"), idfelder=("fahrzeug_id", "kunde_id"))
        d["etikett_haken"] = haken_aus_formular()
        id_ = speichern("nachweise", d, id_)
        if d.get("auftragsart") in KUNDENDIENST_ARTEN:
            kundendienst_nachtragen(d.get("fahrzeug_id"), d.get("datum"), d.get("km_stand"), d.get("stand_einheit"))
            db().commit()
        db().execute("DELETE FROM positionen WHERE nachweis_id=?", (id_,))
        bez = request.form.getlist("bez")
        arts = request.form.getlist("art")
        mengen = request.form.getlist("menge")
        preise = request.form.getlist("preis")
        for i, b in enumerate(bez):
            art = arts[i].strip() if i < len(arts) else ""
            if b.strip() or art:
                db().execute(
                    "INSERT INTO positionen (nachweis_id, pos, bezeichnung, menge, einzelpreis, artnummer) "
                    "VALUES (?,?,?,?,?,?)",
                    (id_, i + 1, b.strip() or art, kommazahl(mengen[i], 1), kommazahl(preise[i]), art))
        for zid in request.form.getlist("ls_loesen"):
            if zid.isdigit():
                db().execute("DELETE FROM lieferschein_zuordnung WHERE id=? AND nachweis_id=?", (int(zid), id_))
        for z in request.form.getlist("lz"):          # "Positions-ID:Menge" aus dem Lieferschein-Bereich
            pid, _, m = z.partition(":")
            p = query(REST_SQL + " WHERE p.id=?", (int(pid),), one=True) if pid.isdigit() else None
            menge = min(kommazahl(m, 0), p["rest"]) if p else 0
            if menge > 0:
                db().execute("INSERT INTO lieferschein_zuordnung (position_id, nachweis_id, menge) VALUES (?,?,?)",
                             (int(pid), id_, menge))
        if request.form.get("auftrag_id", "").isdigit():      # aus einem Auftrag fortgeführt → Auftrag ist erledigt
            db().execute("UPDATE auftraege SET status='erledigt', nachweis_id=? WHERE id=?", (id_, int(request.form["auftrag_id"])))
            aufgabe_merken(int(request.form["auftrag_id"]))
        db().commit()
        # Kilometerstand am Fahrzeug nachführen, wenn höher
        if d["fahrzeug_id"] and d["km_stand"]:
            db().execute("UPDATE fahrzeuge SET km_stand=? WHERE id=? AND km_stand<?",
                         (d["km_stand"], d["fahrzeug_id"], d["km_stand"]))
            db().commit()
        ergebnisse = []
        if request.form.get("etikett") == "1":
            ergebnisse.append(etikett_drucken(id_))
        if request.form.get("klima_etikett") == "1":
            ergebnisse.append(etikett_drucken(id_, "klima"))
        if ergebnisse:
            status = "ok" if all(e[0] == "ok" for e in ergebnisse) else "vorgemerkt"
            return redirect(url_for("nachweise", etikett=status, meldung=" ".join(dict.fromkeys(e[1] for e in ergebnisse))))
        return redirect(rueck_ziel() or url_for("nachweise"))
    n = query("SELECT * FROM nachweise WHERE id=?", (id_,), one=True) if id_ else None
    if id_ and not n:
        abort(404)
    pos = query("SELECT * FROM positionen WHERE nachweis_id=? ORDER BY pos", (id_,)) if id_ else []
    vorgabe = {"datum": date.today().isoformat(), "fahrzeug_id": request.args.get("fahrzeug_id", type=int),
               "kunde_id": None, "km_stand": 0, "auftragsart": "", "bearbeiter": "", "bemerkung": "",
               "naechste": naechste_vorschlag(), "stand_einheit": "km", "naechste_nach": 0, "etikett_haken": "",
               "klima_fuell": 0, "klima_naechste": naechste_vorschlag(24)}
    if not n and vorgabe["fahrzeug_id"]:
        f = query("SELECT kunde_id, km_stand FROM fahrzeuge WHERE id=?", (vorgabe["fahrzeug_id"],), one=True)
        if f:
            vorgabe["kunde_id"], vorgabe["km_stand"] = f["kunde_id"], f["km_stand"]
    auftrag = None
    if not n and request.args.get("auftrag", type=int):       # Nachweis aus einem Auftrag vorbelegen
        auftrag = query("SELECT * FROM auftraege WHERE id=?", (request.args.get("auftrag", type=int),), one=True)
        if auftrag:
            vorgabe["fahrzeug_id"] = auftrag["fahrzeug_id"]
            vorgabe["kunde_id"] = auftrag["kunde_id"]
            vorgabe["auftragsart"] = auftrag["auftragsart"]
            vorgabe["bemerkung"] = auftrag["notiz"]
            fz = query("SELECT km_stand FROM fahrzeuge WHERE id=?", (auftrag["fahrzeug_id"],), one=True) if auftrag["fahrzeug_id"] else None
            vorgabe["km_stand"] = fz["km_stand"] if fz else 0
            pos = [dict(p) for p in query("SELECT bezeichnung, menge, einzelpreis, artnummer FROM auftrag_positionen WHERE auftrag_id=? ORDER BY pos", (auftrag["id"],))]
            if not pos and auftrag["titel"]:
                pos = [{"bezeichnung": auftrag["titel"], "menge": 1, "einzelpreis": 0, "artnummer": ""}]
    from etikett import LEFT, RIGHT, haken_aus_positionen
    gespeichert = (n["etikett_haken"] if n else "") or ""
    haken_an = set(json.loads(gespeichert)) if gespeichert else {k for k, v in haken_aus_positionen(
        [p["bezeichnung"] for p in pos]).items() if v}
    return render_template(
        "nachweis_form.html", n=n or vorgabe, id=id_, pos=pos, auftrag=auftrag, haken_links=LEFT, haken_rechts=RIGHT,
        haken_an=haken_an, haken_manuell=bool(gespeichert),
        uvv=query("SELECT id FROM uvv_pruefungen WHERE nachweis_id=?", (id_,), one=True) if id_ else None,
        ls_offen=lieferscheine_offen(),
        ls_zugeordnet=query("""SELECT z.id, z.menge, p.bezeichnung, p.hersteller, l.nummer FROM lieferschein_zuordnung z
                               JOIN lieferschein_positionen p ON p.id=z.position_id JOIN lieferscheine l ON l.id=p.lieferschein_id
                               WHERE z.nachweis_id=? ORDER BY l.datum, p.pos""", (id_,)) if id_ else [],
        fahrzeuge=fahrzeuge_zur_auswahl("kennzeichen, marke, modell, fz_klasse", (n["fahrzeug_id"] if n else vorgabe["fahrzeug_id"])),
        kunden=query("SELECT * FROM kunden ORDER BY firma"), auftragsarten=AUFTRAGSARTEN)


def etikett_daten_fuer(id_, typ="wartung"):
    from etikett import etikett_daten, klima_daten
    n = query("SELECT * FROM nachweise WHERE id=?", (id_,), one=True)
    if not n:
        abort(404)
    if typ == "klima":
        return klima_daten(n)
    pos = [p["bezeichnung"] for p in query("SELECT bezeichnung FROM positionen WHERE nachweis_id=? ORDER BY pos", (id_,))]
    return etikett_daten(n, pos)


def etikett_zpl_fuer(id_):
    from etikett import zpl_aus_daten
    return zpl_aus_daten(etikett_daten_fuer(id_))


_druck_sperre = threading.Lock()


def _zpl_aktuell(e):
    """ZPL immer mit den aktuellen Druckeinstellungen (Versatz, Länge …) aus den gespeicherten Etikett-Daten neu bauen."""
    from etikett import zpl_aus_daten
    try:
        if e["daten"]:
            return zpl_aus_daten(json.loads(e["daten"]))
    except (ValueError, KeyError, TypeError):
        pass
    return e["zpl"]


def etikett_abarbeiten(db_conn, etikett_id):
    """Schickt ein vorgemerktes Etikett an den Drucker. Gibt (gedruckt?, meldung) zurück."""
    from etikett import senden
    with _druck_sperre:   # verhindert Doppeldruck, wenn Hintergrund-Job und Seite gleichzeitig zugreifen
        e = db_conn.execute("SELECT * FROM etiketten WHERE id=?", (etikett_id,)).fetchone()
        if not e or e["status"] != "offen":
            return False, "Schon gedruckt."
        if ABHOLER:      # Druck-Rechner im Firmennetz holt die Etiketten selbst ab (etikett-abholer.py)
            return False, "Etikett ist vorgemerkt – der Druck-Rechner holt es in Kürze ab."
        ok, meldung = senden(_zpl_aktuell(e))
        if ok:
            db_conn.execute("UPDATE etiketten SET status='gedruckt', gedruckt=?, fehler='' WHERE id=?",
                            (datetime.now().strftime("%Y-%m-%d %H:%M"), etikett_id))
        else:
            db_conn.execute("UPDATE etiketten SET fehler=? WHERE id=?", (meldung, etikett_id))
        db_conn.commit()
        return ok, meldung


def etikett_drucken(id_, typ="wartung"):
    """Merkt das Etikett vor und versucht sofort zu drucken. Gibt (status, meldung) zurück."""
    n = query("SELECT datum FROM nachweise WHERE id=?", (id_,), one=True)
    fz = query("SELECT f.kennzeichen FROM nachweise n LEFT JOIN fahrzeuge f ON f.id=n.fahrzeug_id WHERE n.id=?",
               (id_,), one=True)
    from etikett import zpl_aus_daten, daten_json
    daten = etikett_daten_fuer(id_, typ)
    eid = speichern("etiketten", {"nachweis_id": id_, "zpl": zpl_aus_daten(daten), "daten": daten_json(daten),
                                  "titel": f"{'Klimaservice ' if typ == 'klima' else ''}{(fz['kennzeichen'] if fz else '') or ''} "
                                           f"{n['datum'] if n else ''}".strip(),
                                  "status": "offen", "erstellt": datetime.now().strftime("%Y-%m-%d %H:%M")})
    ok, meldung = etikett_abarbeiten(db(), eid)
    if ok:
        return "ok", meldung
    if ABHOLER:
        return "vorgemerkt", meldung
    return "vorgemerkt", ("Drucker nicht erreichbar – Etikett ist vorgemerkt und wird gedruckt, sobald der Drucker "
                          "wieder erreichbar ist (siehe „Etiketten“).")


def _druck_hintergrund():
    import time
    while True:
        time.sleep(int(os.environ.get("ETIKETT_INTERVALL", "30")))
        try:
            if ABHOLER or not os.environ.get("ZEBRA_HOST", "").strip() or os.environ.get("ETIKETT_AUTODRUCK", "1") != "1":
                continue
            c = sqlite3.connect(DB)
            c.row_factory = sqlite3.Row
            try:
                for e in c.execute("SELECT id FROM etiketten WHERE status='offen' ORDER BY id").fetchall():
                    ok, _ = etikett_abarbeiten(c, e["id"])
                    if not ok:
                        break   # Drucker offline: später erneut versuchen
            finally:
                c.close()
        except Exception:
            pass


@app.post("/nachweis/<int:id_>/etikett")
def nachweis_etikett(id_):
    status, meldung = etikett_drucken(id_)
    return redirect(url_for("nachweis_bearbeiten", id_=id_, etikett=status, meldung=meldung))


def _vorschau(daten, titel, zurueck, nachweis_id=None, etikett_id=None, zpl=None):
    from etikett import svg_aus_daten, zpl_aus_daten
    return render_template("etikett_vorschau.html", svg=svg_aus_daten(daten) if daten else "",
                           zpl=zpl or zpl_aus_daten(daten), titel=titel, zurueck=zurueck,
                           nachweis_id=nachweis_id, etikett_id=etikett_id,
                           klima=bool(daten and daten.get("typ") == "klima"))


@app.route("/nachweis/<int:id_>/etikett")
def nachweis_etikett_vorschau(id_):
    return _vorschau(etikett_daten_fuer(id_), f"Etikett zu Nachweis {id_}", url_for("nachweis_bearbeiten", id_=id_),
                     nachweis_id=id_)


@app.post("/nachweis/<int:id_>/klima-etikett")
def nachweis_klima_etikett(id_):
    status, meldung = etikett_drucken(id_, "klima")
    return redirect(url_for("nachweis_bearbeiten", id_=id_, etikett=status, meldung=meldung))


@app.route("/nachweis/<int:id_>/klima-etikett")
def nachweis_klima_etikett_vorschau(id_):
    return _vorschau(etikett_daten_fuer(id_, "klima"), f"Klimaservice-Etikett zu Nachweis {id_}",
                     url_for("nachweis_bearbeiten", id_=id_), nachweis_id=id_)


@app.post("/nachweis/klima-etikett-vorschau")
def nachweis_klima_vorschau_form():
    """Klimaservice-Vorschau direkt aus dem (noch ungespeicherten) Formular."""
    from etikett import klima_daten
    d = formdaten(NACHWEIS_FELDER, zahlenfelder=("km_stand", "naechste_nach", "klima_fuell"), idfelder=("fahrzeug_id", "kunde_id"))
    return _vorschau(klima_daten(d), "Klimaservice-Vorschau (noch nicht gespeichert)", None)


@app.post("/nachweis/etikett-vorschau")
def nachweis_etikett_vorschau_form():
    """Vorschau direkt aus dem (noch ungespeicherten) Formular."""
    from etikett import etikett_daten
    d = formdaten(NACHWEIS_FELDER, zahlenfelder=("km_stand", "naechste_nach", "klima_fuell"), idfelder=("fahrzeug_id", "kunde_id"))
    d["etikett_haken"] = haken_aus_formular()
    pos = [b.strip() for b in request.form.getlist("bez") if b.strip()]
    return _vorschau(etikett_daten(d, pos), "Vorschau (noch nicht gespeichert)", None)


@app.route("/etikett/<int:id_>")
def etikett_ansehen(id_):
    e = query("SELECT * FROM etiketten WHERE id=?", (id_,), one=True)
    if not e:
        abort(404)
    daten = json.loads(e["daten"]) if e["daten"] else None
    return _vorschau(daten, f"Etikett {e['titel']}", url_for("etiketten_liste"), e["nachweis_id"], id_, zpl=_zpl_aktuell(e))


@app.route("/etiketten")
def etiketten_liste():
    offen = query("SELECT * FROM etiketten WHERE status='offen' ORDER BY id")
    erledigt = query("SELECT * FROM etiketten WHERE status!='offen' ORDER BY id DESC LIMIT 30")
    return render_template("etiketten.html", offen=offen, erledigt=erledigt)


@app.post("/etikett/<int:id_>/drucken")
def etikett_nochmal(id_):
    e = query("SELECT * FROM etiketten WHERE id=?", (id_,), one=True)
    if not e:
        abort(404)
    if e["status"] != "offen":   # bereits gedruckt: bewusst noch einmal drucken
        db().execute("UPDATE etiketten SET status='offen' WHERE id=?", (id_,))
        db().commit()
    ok, meldung = etikett_abarbeiten(db(), id_)
    return redirect(url_for("etiketten_liste", etikett="ok" if ok else ("info" if ABHOLER else "fehler"), meldung=meldung))


@app.post("/etiketten/alle")
def etiketten_alle():
    anzahl = 0
    meldung = "Keine offenen Etiketten."
    for e in query("SELECT id FROM etiketten WHERE status='offen' ORDER BY id"):
        ok, meldung = etikett_abarbeiten(db(), e["id"])
        if not ok:
            if ABHOLER:      # kein Fehler: der Druck-Rechner holt die Etiketten selbst ab
                return redirect(url_for("etiketten_liste", etikett="info", meldung=meldung))
            return redirect(url_for("etiketten_liste", etikett="fehler", meldung=meldung))
        anzahl += 1
    return redirect(url_for("etiketten_liste", etikett="ok", meldung=f"{anzahl} Etikett(en) gedruckt." if anzahl else meldung))


@app.route("/api/etiketten/offen")
def api_etiketten_offen():
    """Für den Druck-Rechner: alle vorgemerkten Etiketten mit ihrem ZPL-Code."""
    return jsonify([{"id": e["id"], "titel": e["titel"], "zpl": _zpl_aktuell(e)}
                    for e in query("SELECT id, titel, zpl, daten FROM etiketten WHERE status='offen' ORDER BY id")])


@app.post("/api/etikett/<int:id_>/gedruckt")
def api_etikett_gedruckt(id_):
    """Der Druck-Rechner meldet: gedruckt (ok) oder Fehler."""
    daten = request.get_json(silent=True) or {}
    with _druck_sperre:
        e = query("SELECT status FROM etiketten WHERE id=?", (id_,), one=True)
        if not e:
            abort(404)
        if daten.get("fehler"):
            db().execute("UPDATE etiketten SET fehler=? WHERE id=?", (str(daten["fehler"])[:300], id_))
        elif e["status"] == "offen":
            db().execute("UPDATE etiketten SET status='gedruckt', gedruckt=?, fehler='' WHERE id=?",
                         (datetime.now().strftime("%Y-%m-%d %H:%M"), id_))
        db().commit()
    return jsonify(ok=True)


@app.post("/etikett/<int:id_>/loeschen")
def etikett_loeschen(id_):
    db().execute("DELETE FROM etiketten WHERE id=?", (id_,))
    db().commit()
    return redirect(url_for("etiketten_liste"))


@app.route("/nachweis/<int:id_>/etikett.zpl")
def nachweis_etikett_zpl(id_):
    return Response(etikett_zpl_fuer(id_), mimetype="text/plain; charset=utf-8")


# ----------------------------------------------------------------------
#  Aufträge (offene Aufgaben) – werden später als Nachweis fortgeführt
# ----------------------------------------------------------------------
@app.route("/auftraege")
def auftraege():
    q = request.args.get("q", "").strip()
    alle = request.args.get("alle") == "1"
    sql = """SELECT a.*, f.kennzeichen, f.marke, f.modell, k.firma,
                    (SELECT group_concat(bezeichnung, ' · ') FROM auftrag_positionen WHERE auftrag_id=a.id) AS arbeiten
             FROM auftraege a LEFT JOIN fahrzeuge f ON f.id=a.fahrzeug_id LEFT JOIN kunden k ON k.id=a.kunde_id WHERE 1=1"""
    par = []
    if not alle:
        sql += " AND a.status='offen'"
    if q:
        sql += " AND (a.titel LIKE ? OR a.notiz LIKE ? OR f.kennzeichen LIKE ? OR f.marke LIKE ? OR f.modell LIKE ? OR k.firma LIKE ?)"
        par += [f"%{q}%"] * 6
    sql += " ORDER BY a.status='erledigt', a.faellig='', a.faellig, a.id DESC"
    return render_template("auftraege.html", auftraege=query(sql, par), q=q, alle=alle)


def auftrag_formular(id_=None):
    if request.method == "POST":
        d = formdaten(["titel", "auftragsart", "notiz", "faellig", "fahrzeug_id", "kunde_id"], idfelder=("fahrzeug_id", "kunde_id"))
        if not d["kunde_id"] and d["fahrzeug_id"]:            # Kunde vom Fahrzeug übernehmen
            f = query("SELECT kunde_id FROM fahrzeuge WHERE id=?", (d["fahrzeug_id"],), one=True)
            d["kunde_id"] = f["kunde_id"] if f else None
        if id_ is None:
            d["erstellt"] = date.today().isoformat()
        id_ = speichern("auftraege", d, id_)
        db().execute("DELETE FROM auftrag_positionen WHERE auftrag_id=?", (id_,))
        mengen, preise, arts = request.form.getlist("menge"), request.form.getlist("preis"), request.form.getlist("art")
        for i, b in enumerate(request.form.getlist("bez")):
            art = arts[i].strip() if i < len(arts) else ""
            if b.strip() or art:
                db().execute("INSERT INTO auftrag_positionen (auftrag_id, pos, bezeichnung, menge, einzelpreis, artnummer) VALUES (?,?,?,?,?,?)",
                             (id_, i + 1, b.strip() or art, kommazahl(mengen[i], 1) if i < len(mengen) else 1,
                              kommazahl(preise[i]) if i < len(preise) else 0, art))
        aufgabe_merken(id_)
        db().commit()
        aufgaben_anstossen()
        if request.form.get("weiter") == "nachweis":
            return redirect(url_for("nachweis_neu", auftrag=id_))
        return redirect(url_for("auftraege"))
    a = query("SELECT * FROM auftraege WHERE id=?", (id_,), one=True) if id_ else None
    if id_ and not a:
        abort(404)
    vorgabe = {"fahrzeug_id": request.args.get("fahrzeug_id", type=int), "kunde_id": None, "titel": "", "auftragsart": "",
               "notiz": "", "faellig": "", "status": "offen", "nachweis_id": None}
    pos = query("SELECT * FROM auftrag_positionen WHERE auftrag_id=? ORDER BY pos", (id_,)) if id_ else []
    kopie = None
    if not a and request.args.get("aus_nachweis", type=int):      # neuen Auftrag aus einem erledigten Nachweis vorbelegen (noch nicht gespeichert)
        kopie = query("SELECT * FROM nachweise WHERE id=?", (request.args.get("aus_nachweis", type=int),), one=True)
        if kopie:
            vorgabe.update(fahrzeug_id=kopie["fahrzeug_id"], kunde_id=kopie["kunde_id"], auftragsart=kopie["auftragsart"] or "",
                           titel=kopie["auftragsart"] or f"Arbeiten wie am {_datum_de(kopie['datum'])}")
            pos = [dict(p) for p in query("SELECT bezeichnung, menge, einzelpreis, artnummer FROM positionen WHERE nachweis_id=? ORDER BY pos", (kopie["id"],))]
    dokus = query("SELECT id, art, titel, dateiname FROM dokumente WHERE auftrag_id=? ORDER BY id", (id_,)) if id_ else []
    return render_template("auftrag_form.html", a=a or vorgabe, id=id_, kopie=kopie, dokus=dokus,
                           pos=pos, ls_offen=lieferscheine_offen(),
                           fahrzeuge=fahrzeuge_zur_auswahl("kennzeichen, marke, modell", (a["fahrzeug_id"] if a else vorgabe["fahrzeug_id"])),
                           kunden=query("SELECT id, firma FROM kunden ORDER BY firma"), auftragsarten=AUFTRAGSARTEN)


@app.route("/auftrag/neu", methods=["GET", "POST"])
def auftrag_neu():
    return auftrag_formular()


@app.route("/auftrag/<int:id_>", methods=["GET", "POST"])
def auftrag_bearbeiten(id_):
    return auftrag_formular(id_)


# ----------------------------------------------------------------------
#  Aufträge an die Aufgaben-App melden (AUFGABEN_URL + AUFGABEN_TOKEN in der .env; Gegenstück: KFZ_TOKEN dort)
# ----------------------------------------------------------------------
AUFGABEN_URL = os.environ.get("AUFGABEN_URL", "").strip().rstrip("/")
AUFGABEN_TOKEN = os.environ.get("AUFGABEN_TOKEN", "").strip()
_aufg_wecker = threading.Event()


def aufgabe_merken(auftrag_id):
    """Auftrag zum Melden vormerken (nicht für Aufträge, die selbst aus der Aufgaben-App kommen)."""
    if AUFGABEN_URL and AUFGABEN_TOKEN:
        db().execute("UPDATE auftraege SET aufg_offen=1 WHERE id=? AND COALESCE(ext_id,'') NOT LIKE 'aufgabe-%'", (auftrag_id,))


def aufgaben_anstossen():
    _aufg_wecker.set()


def _aufgabe_senden(c, a):
    import urllib.request
    f = c.execute("SELECT f.id, f.kennzeichen, f.fz_nr, f.marke, f.modell, k.firma FROM fahrzeuge f "
                  "LEFT JOIN kunden k ON k.id=f.kunde_id WHERE f.id=?", (a["fahrzeug_id"],)).fetchone() if a["fahrzeug_id"] else None
    teile = []
    if a["auftragsart"]:
        teile.append(f"Auftragsart: {a['auftragsart']}")
    pos = c.execute("SELECT bezeichnung, menge FROM auftrag_positionen WHERE auftrag_id=? ORDER BY pos", (a["id"],)).fetchall()
    if pos:
        teile.append("Positionen:\n" + "\n".join(f"- {p['menge']:g} × {p['bezeichnung']}" for p in pos))
    if a["notiz"]:
        teile.append(a["notiz"])
    daten = {"ext_id": f"kfz-auftrag-{a['id']}", "titel": a["titel"] or a["auftragsart"] or f"Auftrag {a['id']}",
             "notiz": "\n\n".join(teile), "faellig": a["faellig"] or "", "status": a["status"], "auftrag": a["id"],
             "url": f"/auftrag/{a['id']}"}
    if f:
        kurz = f["kennzeichen"] or f"Nr. {f['fz_nr'] or f['id']} {f['marke'] or ''}".strip()
        daten["fz"] = {"id": f["id"], "short": kurz,
                       "text": kurz + " – " + " ".join(x for x in (f["marke"], f["modell"]) if x) + (f" ({f['firma']})" if f["firma"] else "")}
    req = urllib.request.Request(AUFGABEN_URL + "/api/kfz/eingang", data=json.dumps(daten).encode("utf-8"), method="POST",
                                 headers={"Content-Type": "application/json", "X-Token": AUFGABEN_TOKEN})
    with urllib.request.urlopen(req, timeout=10) as r:
        return 200 <= r.status < 300


def _aufgaben_hintergrund():
    """Meldet vorgemerkte Aufträge an die Aufgaben-App; klappt es nicht (App aus), wird es nach kurzer Zeit erneut versucht."""
    while True:
        _aufg_wecker.wait(timeout=60)
        _aufg_wecker.clear()
        if not (AUFGABEN_URL and AUFGABEN_TOKEN):
            continue
        try:
            c = sqlite3.connect(DB)
            c.row_factory = sqlite3.Row
            try:
                for a in c.execute("SELECT * FROM auftraege WHERE aufg_offen=1 ORDER BY id").fetchall():
                    try:
                        if _aufgabe_senden(c, a):
                            c.execute("UPDATE auftraege SET aufg_offen=0 WHERE id=? AND "
                                      "(SELECT status FROM auftraege WHERE id=?)=?", (a["id"], a["id"], a["status"]))
                            c.commit()
                    except Exception:
                        break      # Aufgaben-App nicht erreichbar: später erneut
            finally:
                c.close()
        except Exception:
            pass


@app.post("/auftrag/<int:id_>/loeschen")
def auftrag_loeschen(id_):
    db().execute("DELETE FROM auftrag_positionen WHERE auftrag_id=?", (id_,))
    db().execute("DELETE FROM auftraege WHERE id=?", (id_,))
    db().commit()
    return redirect(url_for("auftraege"))


@app.post("/auftrag/<int:id_>/status")
def auftrag_status(id_):
    """Ohne Nachweis als erledigt markieren bzw. wieder öffnen."""
    neu = "offen" if request.form.get("status") == "offen" else "erledigt"
    db().execute("UPDATE auftraege SET status=? WHERE id=?", (neu, id_))
    aufgabe_merken(id_)
    db().commit()
    aufgaben_anstossen()
    return redirect(url_for("auftraege"))


@app.route("/nachweis/neu", methods=["GET", "POST"])
def nachweis_neu():
    return nachweis_formular()


@app.route("/nachweis/<int:id_>", methods=["GET", "POST"])
def nachweis_bearbeiten(id_):
    return nachweis_formular(id_)


def _nachweis_entfernen(id_):
    db().execute("DELETE FROM lieferschein_zuordnung WHERE nachweis_id=?", (id_,))   # Lieferschein-Teile werden wieder frei
    db().execute("DELETE FROM positionen WHERE nachweis_id=?", (id_,))
    db().execute("DELETE FROM nachweise WHERE id=?", (id_,))


@app.post("/nachweis/<int:id_>/loeschen")
def nachweis_loeschen(id_):
    _nachweis_entfernen(id_)
    db().commit()
    return redirect(url_for("nachweise"))


@app.post("/nachweise/fahrzeug-zuweisen")
def nachweise_fahrzeug_zuweisen():
    """Mehrere Nachweise auf einmal einem anderen Fahrzeug zuordnen (Haken in der Liste)."""
    ids = [int(i) for i in request.form.getlist("ids") if i.isdigit()]
    fz = request.form.get("fahrzeug_neu", "")
    ziel = query("SELECT id FROM fahrzeuge WHERE id=?", (int(fz),), one=True) if fz.isdigit() else None
    if ziel and ids:
        for i in ids:
            db().execute("UPDATE nachweise SET fahrzeug_id=? WHERE id=?", (ziel["id"], i))
        db().commit()
    return redirect(url_for("nachweise", **({"q": request.form["q"]} if request.form.get("q") else {}),
                            **({"fahrzeug": request.form["fahrzeug"]} if request.form.get("fahrzeug") else {})))


@app.post("/nachweise/loeschen")
def nachweise_loeschen():
    """Mehrere Nachweise auf einmal löschen (Haken in der Liste)."""
    ids = [int(i) for i in request.form.getlist("ids") if i.isdigit()]
    for i in ids:
        _nachweis_entfernen(i)
    db().commit()
    return redirect(url_for("nachweise", **({"q": request.form["q"]} if request.form.get("q") else {}),
                            **({"fahrzeug": request.form["fahrzeug"]} if request.form.get("fahrzeug") else {})))


@app.route("/nachweis/<int:id_>/druck")
def nachweis_druck(id_):
    n = query("SELECT * FROM nachweise WHERE id=?", (id_,), one=True)
    if not n:
        abort(404)
    pos = query("SELECT * FROM positionen WHERE nachweis_id=? ORDER BY pos", (id_,))
    f = query("SELECT * FROM fahrzeuge WHERE id=?", (n["fahrzeug_id"],), one=True)
    k = query("SELECT * FROM kunden WHERE id=?", (n["kunde_id"],), one=True)
    netto, mwst, brutto = summen(pos)
    return render_template("nachweis_druck.html", n=n, pos=pos, f=f, k=k, netto=netto, mwst=mwst,
                           brutto=brutto, mit_preisen=netto > 0, mwst_satz=MWST)


# ----------------------------------------------------------------------
#  Terminübersicht
# ----------------------------------------------------------------------
def monat_verschieben(monat, delta):
    j, m = int(monat[:4]), int(monat[5:7])
    gesamt = j * 12 + (m - 1) + delta
    return f"{gesamt // 12}-{gesamt % 12 + 1:02d}"


@app.route("/termine")
def termine():
    heute_monat = date.today().strftime("%Y-%m")
    monat = request.args.get("monat", heute_monat)
    try:
        datetime.strptime(monat, "%Y-%m")
    except ValueError:
        monat = heute_monat
    alle = request.args.get("alle") == "1"
    rows = query("""
        SELECT f.id AS fid, f.fz_nr, f.kennzeichen, f.marke, f.modell, f.kategorie,
               'HU' AS art, f.hu || '-01' AS datum, '' AS notiz
          FROM fahrzeuge f LEFT JOIN kategorie_einstellungen ke ON ke.kategorie = f.kategorie
         WHERE f.hu != '' AND COALESCE(f.keine_hu, 0) = 0 AND COALESCE(ke.keine_hu, 0) = 0
        UNION ALL
        SELECT f.id, f.fz_nr, f.kennzeichen, f.marke, f.modell, f.kategorie, t.art, t.datum, t.notiz
          FROM termine t JOIN fahrzeuge f ON f.id = t.fahrzeug_id WHERE t.datum != ''""")
    rows = [r for r in rows if alle or (r["kategorie"] or "").strip() not in INAKTIV]
    im_monat = sorted((r for r in rows if r["datum"][:7] == monat), key=lambda r: (r["datum"], r["art"]))
    ueberfaellig = sorted((r for r in rows if r["datum"][:7] < heute_monat),
                          key=lambda r: r["datum"], reverse=True)
    j, m = int(monat[:4]), int(monat[5:7])
    return render_template(
        "termine.html", im_monat=im_monat, ueberfaellig=ueberfaellig, monat=monat,
        monat_name=f"{MONATE[m - 1]} {j}", vor=monat_verschieben(monat, -1),
        nach=monat_verschieben(monat, 1), ist_heute=(monat == heute_monat), alle=alle,
        heute_monat=heute_monat, inaktiv=", ".join(INAKTIV))


@app.route("/kategorien", methods=["GET", "POST"])
def kategorien_einstellungen():
    """Pro Kategorie festlegen, dass keine HU (TÜV) erforderlich ist."""
    if request.method == "POST":
        ohne = set(request.form.getlist("keine_hu"))
        for r in query("SELECT DISTINCT kategorie FROM fahrzeuge"):
            kat = r[0] or ""
            db().execute("INSERT INTO kategorie_einstellungen (kategorie, keine_hu) VALUES (?, ?) "
                         "ON CONFLICT(kategorie) DO UPDATE SET keine_hu=excluded.keine_hu",
                         (kat, 1 if kat in ohne else 0))
        db().commit()
        return redirect(url_for("kategorien_einstellungen", gespeichert=1))
    rows = query("""SELECT f.kategorie, COUNT(*) AS anzahl,
                           SUM(CASE WHEN f.hu != '' THEN 1 ELSE 0 END) AS mit_hu,
                           COALESCE(MAX(ke.keine_hu), 0) AS keine_hu
                      FROM fahrzeuge f LEFT JOIN kategorie_einstellungen ke ON ke.kategorie = f.kategorie
                     GROUP BY f.kategorie ORDER BY LOWER(f.kategorie)""")
    return render_template("kategorien.html", rows=rows, gespeichert=request.args.get("gespeichert"))


# ----------------------------------------------------------------------
#  Import aus KFZ-Faktura (Excel-Export "Fahrzeuge.xlsx")
# ----------------------------------------------------------------------
def _text(x):
    return "" if x is None else str(x).strip()


def _zahl(x):
    try:
        return int(float(str(x).replace(",", ".")))
    except (ValueError, TypeError):
        return 0


def _datum(x, ab=date(2000, 1, 2)):
    """Datum aus Excel; 01.01.2000 (und älter) ist in KFZ-Faktura der Platzhalter für 'leer'."""
    if isinstance(x, datetime):
        x = x.date()
    if isinstance(x, date) and ab <= x <= date(2099, 12, 31):
        return x
    return None


IMPORT_TERMINE = [("NAECHSTESP", "Sicherheitsprüfung (SP)"), ("NAECHSTE57B", "§57b-Prüfung")]


def excel_importieren(daten, leeren=False):
    import openpyxl
    # kein read_only: manche Exporte melden eine falsche Tabellengröße (1x1)
    wb = openpyxl.load_workbook(io.BytesIO(daten), data_only=True)
    ws = wb.active
    zeilen = ws.iter_rows(values_only=True)
    kopf = [(_text(h)) for h in next(zeilen)]
    if "Fahrzeugnummer" not in kopf or "Kennzeichen" not in kopf:
        raise ValueError("Das sieht nicht nach dem Fahrzeuge-Export aus KFZ-Faktura aus "
                         "(Spalten „Fahrzeugnummer“ und „Kennzeichen“ fehlen).")
    if leeren:
        for t in ("termine", "fahrzeuge"):
            db().execute(f"DELETE FROM {t}")
    neu = uebersprungen = termine_n = 0
    vorhanden = {(r["kategorie"], r["fz_nr"], r["kennzeichen"], r["fin"])
                 for r in query("SELECT kategorie, fz_nr, kennzeichen, fin FROM fahrzeuge")}
    for zeile in zeilen:
        z = dict(zip(kopf, zeile))
        if not any(z.values()):
            continue
        hsn = _text(z.get("HSN"))
        hsn = hsn.zfill(4) if hsn.isdigit() else hsn
        hu = _datum(z.get("DatumHU"), ab=date(2010, 1, 2))
        ez = _datum(z.get("Erstzulassung"))
        kat_alt = _text(z.get("Katalysator")).upper()
        plak = {"GRÜN": "grün", "GELB": "gelb", "ROT": "rot", "OHNE": "keine"}.get(
            _text(z.get("Umweltplatte")).upper(), "")
        notiz = []
        for spalte, label in [("INDFELD2", "Feld 2"), ("INDFELD3", "Feld 3"), ("INDFELD4", "Feld 4"),
                              ("INDFELD5", "Feld 5"), ("FARBCODE", "Farbcode"), ("RADIOCODE", "Radiocode"),
                              ("SCHLUSSELNR", "Schlüssel-Nr."), ("FRZBRIEFNR", "Fahrzeugbrief-Nr.")]:
            if _text(z.get(spalte)):
                notiz.append(f"{label}: {_text(z.get(spalte))}")
        for spalte, label in [("ZR", "Zahnriemen"), ("KLIMA", "Klima")]:
            d = _datum(z.get(spalte))
            if d:
                notiz.append(f"{label}: {d.strftime('%m.%Y')}")
        f = {
            "fz_nr": _zahl(z.get("Fahrzeugnummer")), "kennzeichen": _text(z.get("Kennzeichen")).upper(),
            "hsn": hsn, "tsn": _text(z.get("TSN")), "marke": _text(z.get("Marke")),
            "modell": _text(z.get("Modell")), "kategorie": _text(z.get("INDFELD1")),
            "fin": _text(z.get("FzIdentNr")).upper(), "erstzulassung": ez.isoformat() if ez else "",
            "hubraum": _zahl(z.get("Hubraum")), "ps": _zahl(z.get("PS")), "kw": _zahl(z.get("KW")),
            "tachostand": _zahl(z.get("Tachostand")), "km_stand": _zahl(z.get("TatsaetlicheKmStand")),
            "hu": hu.strftime("%Y-%m") if hu else "", "reifen1": _text(z.get("Bereifung1")),
            "reifen2": _text(z.get("Bereifung2")), "motorcode": _text(z.get("Motonummer")),
            "kraftstoff": _text(z.get("Kraftstoff")), "getriebe": _text(z.get("Getriebe")),
            "plakette": plak, "emission": kat_alt.replace("EURO", "Euro ") if kat_alt.startswith("EURO") else "",
            "notiz": "\n".join(notiz),
        }
        schluessel = (f["kategorie"], f["fz_nr"], f["kennzeichen"], f["fin"])
        if schluessel in vorhanden:
            uebersprungen += 1
            continue
        vorhanden.add(schluessel)
        fid = speichern("fahrzeuge", f)
        neu += 1
        for spalte, art in IMPORT_TERMINE:
            d = _datum(z.get(spalte))
            if d and d.year < 2100:
                db().execute("INSERT INTO termine (fahrzeug_id, art, datum, notiz) VALUES (?,?,?,?)",
                             (fid, art, d.isoformat(), ""))
                termine_n += 1
    db().commit()
    return neu, uebersprungen, termine_n


@app.route("/import", methods=["GET", "POST"])
def import_excel():
    ergebnis = fehler = None
    if request.method == "POST":
        datei = request.files.get("datei")
        if not datei or not datei.filename:
            fehler = "Bitte eine Excel-Datei auswählen."
        else:
            try:
                ergebnis = excel_importieren(datei.read(), leeren=request.form.get("leeren") == "1")
            except Exception as ex:
                fehler = f"Import fehlgeschlagen: {ex}"
    return render_template("import.html", ergebnis=ergebnis, fehler=fehler)


# ----------------------------------------------------------------------
#  Import von Rechnungs-PDFs aus KFZ-Faktura -> Nachweise
# ----------------------------------------------------------------------
def _norm(text):
    return "".join(ch for ch in (text or "").upper() if ch.isalnum())


def _gleich(a, b):
    a, b = _norm(a), _norm(b)
    return bool(a and b and (a in b or b in a))


def _fahrzeug_finden(fz):
    """Ordnet die Rechnung einem vorhandenen Fahrzeug zu. Gibt (id oder None, Hinweis) zurück."""
    if fz["fin"]:
        f = query("SELECT id FROM fahrzeuge WHERE upper(replace(fin,' ',''))=?", (fz["fin"].upper().replace(" ", ""),), one=True)
        if f:
            return f["id"], ""
    if not _norm(fz["kennzeichen"]):
        return None, ""
    kand = [f for f in query("SELECT id, kennzeichen, marke, modell FROM fahrzeuge")
            if _norm(f["kennzeichen"]) == _norm(fz["kennzeichen"])]
    if len(kand) <= 1:
        return (kand[0]["id"] if kand else None), ""
    # mehrere Fahrzeuge mit demselben Kennzeichen/Fahrer-Namen: Marke und Modell der Rechnung entscheiden
    for kriterium in (lambda f: _gleich(f["marke"], fz["marke"]) and _gleich(f["modell"], fz["modell"]),
                      lambda f: _gleich(f["marke"], fz["marke"]), lambda f: _gleich(f["modell"], fz["modell"])):
        treffer = [f for f in kand if kriterium(f)]
        if len(treffer) == 1:
            return treffer[0]["id"], ""
    return kand[0]["id"], (f"„{fz['kennzeichen']}“ gehört zu mehreren Fahrzeugen und {fz['marke']} {fz['modell']} ließ sich "
                           "nicht eindeutig zuordnen – bitte Fahrzeug im Nachweis prüfen")


def rechnung_uebernehmen(daten, dateiname=""):
    """Legt aus einer Rechnungs-PDF einen Nachweis an. Gibt ein dict mit dem Ergebnis zurück."""
    from rechnung_import import parse_rechnung
    r = parse_rechnung(daten)
    res = {"datei": dateiname, "rechnung_nr": r["rechnung_nr"], "warnungen": list(r["warnungen"]),
           "hinweise": [], "status": "neu"}
    if r["rechnung_nr"]:
        vorh = query("SELECT id FROM nachweise WHERE rechnung_nr=?", (r["rechnung_nr"],), one=True)
        if vorh:
            res.update(status="doppelt", nachweis_id=vorh["id"])
            return res
    fz, ku = r["fahrzeug"], r["kunde"]

    # Kunde suchen oder anlegen
    kunde_id = None
    if ku.get("firma"):
        for k in query("SELECT id, firma, plz FROM kunden"):
            if _norm(k["firma"]) == _norm(ku["firma"]):
                kunde_id = k["id"]
                break
        if kunde_id is None:
            kunde_id = speichern("kunden", {
                "typ": "Firma" if ku["anrede"].lower() == "firma" else "Privat", "anrede": ku["anrede"],
                "firma": ku["firma"], "zusatz": ku["zusatz"], "strasse": ku["strasse"], "land": "",
                "plz": ku["plz"], "ort": ku["ort"], "telefon": "", "mobil": "", "email": "", "notiz": ""})
            res["hinweise"].append(f"Kunde „{ku['firma']}“ neu angelegt")
        res["kunde"] = ku["firma"]

    # Fahrzeug suchen: FIN (eindeutig), sonst Kennzeichen – bei mehreren Treffern entscheiden Marke/Modell
    fz_id, hinweis = _fahrzeug_finden(fz)
    if hinweis:
        res["hinweise"].append(hinweis)
    if fz_id is None:
        res["hinweise"].append(f"Fahrzeug {fz['kennzeichen'] or fz['fin'] or '?'} war noch nicht vorhanden – neu angelegt "
                               "(Kategorie bitte nachtragen)")
        nr = query("SELECT COALESCE(MAX(fz_nr),0)+1 AS n FROM fahrzeuge WHERE kategorie=''", one=True)["n"]
        fz_id = speichern("fahrzeuge", {
            "fz_nr": nr, "kennzeichen": fz["kennzeichen"], "marke": fz["marke"], "modell": fz["modell"],
            "fin": fz["fin"], "erstzulassung": fz["erstzulassung"], "km_stand": fz["km"], "hu": fz["hu"],
            "kunde_id": kunde_id})
    elif kunde_id:
        db().execute("UPDATE fahrzeuge SET kunde_id=? WHERE id=? AND kunde_id IS NULL", (kunde_id, fz_id))
        db().commit()
    res["kennzeichen"] = fz["kennzeichen"]
    res["fahrzeug_id"] = fz_id

    nid = speichern("nachweise", {
        "datum": r["datum"], "fahrzeug_id": fz_id, "kunde_id": kunde_id, "km_stand": fz["km"],
        "auftragsart": "", "bearbeiter": "",
        "bemerkung": f"Rechnung Nr. {r['rechnung_nr']} vom {_datum_de(r['datum'])} (aus PDF übernommen)" if r["rechnung_nr"] else "aus PDF übernommen",
        "rechnung_nr": r["rechnung_nr"]})
    for p in r["positionen"]:
        zusatz = p["nummer"] or p["beschreibung"]
        if p["nummer"] and p["beschreibung"]:
            zusatz = f"{p['nummer']}, {p['beschreibung']}"
        bez = f"{p['bezeichnung']} ({zusatz})" if zusatz else p["bezeichnung"]
        db().execute("INSERT INTO positionen (nachweis_id, pos, bezeichnung, menge, einzelpreis) VALUES (?,?,?,?,?)",
                     (nid, p["pos"], bez, p["menge"], p["einzelpreis"]))
    db().commit()
    if fz["km"]:
        db().execute("UPDATE fahrzeuge SET km_stand=? WHERE id=? AND km_stand<?", (fz["km"], fz_id, fz["km"]))
        db().commit()
    res.update(nachweis_id=nid, datum=r["datum"], positionen=len(r["positionen"]), netto=r["netto"])
    return res


@app.route("/nachweise/import", methods=["GET", "POST"])
def nachweise_import():
    ergebnisse = []
    if request.method == "POST":
        for datei in request.files.getlist("dateien"):
            if not datei.filename:
                continue
            try:
                ergebnisse.append(rechnung_uebernehmen(datei.read(), datei.filename))
            except Exception as ex:
                ergebnisse.append({"datei": datei.filename, "status": "fehler", "fehler": str(ex),
                                   "warnungen": [], "hinweise": []})
    return render_template("nachweis_import.html", ergebnisse=ergebnisse, gesendet=request.method == "POST")


# ----------------------------------------------------------------------
#  Artikel (Teile & Leistungen zum Auswählen im Nachweis)
# ----------------------------------------------------------------------
def _artikel_alle():
    return query("SELECT * FROM artikel ORDER BY bezeichnung COLLATE NOCASE")


@app.route("/artikel")
def artikel_liste():
    from artikel_suche import suche
    q = request.args.get("q", "").strip()
    alle = _artikel_alle()
    rows = suche(alle, q, limit=300) if q else alle[:500]
    return render_template("artikel.html", artikel=rows, q=q, gesamt=len(alle), info=request.args.get("info", ""))


@app.route("/api/artikel")
def api_artikel():
    from artikel_suche import suche
    q = request.args.get("q", "").strip()
    rows = suche(_artikel_alle(), q, limit=12) if q else []
    return jsonify([{"id": a["id"], "nr": a["artnummer"], "bez": a["bezeichnung"], "bez2": a["bezeichnung2"],
                     "hersteller": a["hersteller"], "einheit": a["einheit"], "vk": a["vk"] or 0} for a in rows])


def artikel_formular(id_=None):
    if request.method == "POST":
        d = formdaten(ARTIKEL_FELDER)
        d["vk"], d["ek"] = kommazahl(d["vk"]), kommazahl(d["ek"])
        if not d["bezeichnung"]:
            return render_template("artikel_form.html", a=d, id=id_, fehler="Bitte eine Bezeichnung eingeben.",
                                   q=request.form.get("q", ""))
        speichern("artikel", d, id_)
        return redirect(url_for("artikel_liste", q=request.form.get("q", "") or None))
    a = query("SELECT * FROM artikel WHERE id=?", (id_,), one=True) if id_ else None
    if id_ and not a:
        abort(404)
    return render_template("artikel_form.html", a=a, id=id_, fehler=None, q=request.args.get("q", ""),
                           info=request.args.get("info", ""))


@app.route("/artikel/neu", methods=["GET", "POST"])
def artikel_neu():
    return artikel_formular()


@app.route("/artikel/<int:id_>", methods=["GET", "POST"])
def artikel_bearbeiten(id_):
    return artikel_formular(id_)


@app.post("/artikel/<int:id_>/loeschen")
def artikel_loeschen(id_):
    a = query("SELECT modell_glb, modell_usdz FROM artikel WHERE id=?", (id_,), one=True)
    if a:
        _modell_datei_weg(a["modell_glb"], a["modell_usdz"])
    db().execute("DELETE FROM artikel WHERE id=?", (id_,))
    db().commit()
    return redirect(url_for("artikel_liste", q=request.form.get("q", "") or None))


# ----------------------------------------------------------------------
#  3D-Modelle je Artikel (Scan mit iPad/iPhone, z. B. Scaniverse/Polycam/KIRI → GLB, optional USDZ für AR auf Apple)
# ----------------------------------------------------------------------
MODELL_MAX = 100 * 1024 * 1024
_MODELL_NAME = re.compile(r"a\d+_[0-9a-f]{8}\.(glb|usdz)")
_MODELL_MIME = {"glb": "model/gltf-binary", "usdz": "model/vnd.usdz+zip"}


def modell_ordner():
    o = os.path.join(os.path.dirname(os.path.abspath(DB)), "modelle")
    os.makedirs(o, exist_ok=True)
    return o


def _modell_datei_weg(*namen):
    for n in namen:
        if n and _MODELL_NAME.fullmatch(n):
            try:
                os.unlink(os.path.join(modell_ordner(), n))
            except OSError:
                pass


def modell_art(roh, dateiname=""):
    """Dateityp am Inhalt erkennen: GLB beginnt mit „glTF“, USDZ ist ein ZIP mit .usd*-Datei darin. → "glb" | "usdz" | ""."""
    if roh[:4] == b"glTF":
        return "glb"
    if roh[:4] == b"PK\x03\x04":
        import zipfile
        try:
            with zipfile.ZipFile(io.BytesIO(roh)) as z:
                if any(n.lower().endswith((".usd", ".usda", ".usdc")) for n in z.namelist()):
                    return "usdz"
        except zipfile.BadZipFile:
            return ""
    return ""


@app.route("/modell/<name>")
def modell_datei(name):
    if not _MODELL_NAME.fullmatch(name):
        abort(404)
    pfad = os.path.join(modell_ordner(), name)
    if not os.path.exists(pfad):
        abort(404)
    return send_file(pfad, mimetype=_MODELL_MIME[name.rsplit(".", 1)[1]], max_age=86400)


@app.post("/artikel/<int:id_>/modell")
def artikel_modell_hochladen(id_):
    a = query("SELECT * FROM artikel WHERE id=?", (id_,), one=True)
    if not a:
        abort(404)
    q = request.form.get("q", "")
    dateien = [f for f in request.files.getlist("modell") if f and f.filename]
    if not dateien:
        return redirect(url_for("artikel_bearbeiten", id_=id_, q=q or None, info="Keine Datei ausgewählt."))
    meldungen = []
    for f in dateien:
        roh = f.read(MODELL_MAX + 1)
        if len(roh) > MODELL_MAX:
            meldungen.append(f"{f.filename}: zu groß (max. 100 MB) – beim Export der Scan-App die Qualität/Polygonzahl verringern.")
            continue
        art = modell_art(roh, f.filename)
        if not art:
            meldungen.append(f"{f.filename}: kein GLB/USDZ – in der Scan-App bitte als GLB (oder USDZ) exportieren.")
            continue
        name = f"a{id_}_{secrets.token_hex(4)}.{art}"
        with open(os.path.join(modell_ordner(), name), "wb") as out:
            out.write(roh)
        spalte = "modell_" + art
        _modell_datei_weg(a[spalte])                        # altes Modell derselben Art ersetzen
        db().execute(f"UPDATE artikel SET {spalte}=? WHERE id=?", (name, id_))
        db().commit()
        meldungen.append(f"{f.filename}: als {art.upper()} gespeichert.")
    return redirect(url_for("artikel_bearbeiten", id_=id_, q=q or None, info=" ".join(meldungen)))


@app.post("/artikel/<int:id_>/modell/loeschen")
def artikel_modell_loeschen(id_):
    a = query("SELECT modell_glb, modell_usdz FROM artikel WHERE id=?", (id_,), one=True)
    if not a:
        abort(404)
    _modell_datei_weg(a["modell_glb"], a["modell_usdz"])
    db().execute("UPDATE artikel SET modell_glb='', modell_usdz='' WHERE id=?", (id_,))
    db().commit()
    return redirect(url_for("artikel_bearbeiten", id_=id_, q=request.form.get("q", "") or None, info="3D-Modell gelöscht."))


def _filter_kandidaten():
    """Artikel, die nach Filter aussehen: Warengruppe oder Bezeichnung enthält „filter“ (auch Ölfilter, Luftfilter …)."""
    return query("""SELECT * FROM artikel WHERE lower(warengruppe) LIKE '%filter%' OR lower(bezeichnung) LIKE '%filter%'
                    OR lower(bezeichnung2) LIKE '%filter%' ORDER BY warengruppe, bezeichnung COLLATE NOCASE""")


@app.route("/artikel/filter-aufraeumen", methods=["GET", "POST"])
def artikel_filter_aufraeumen():
    """Einmalige Aufräumhilfe: Filter aus der Artikelliste entfernen (vor dem Übernehmen aus dem Filterlager), mit Sicherung davor."""
    if request.method == "POST":
        ids = [int(x) for x in request.form.getlist("id") if x.isdigit()]
        if not ids:
            return redirect(url_for("artikel_filter_aufraeumen"))
        import sqlite3
        sicherung = os.path.join(os.path.dirname(DB) or ".", f"sicherung_vor_filter_loeschen_{datetime.now().strftime('%Y%m%d_%H%M%S')}.db")
        ziel = sqlite3.connect(sicherung)                      # komplette Datenbank sichern, bevor etwas gelöscht wird
        db().backup(ziel)
        ziel.close()
        db().executemany("DELETE FROM artikel WHERE id=?", [(i,) for i in ids])
        db().commit()
        return redirect(url_for("artikel_liste", info=f"{len(ids)} Filter-Artikel gelöscht. Sicherung: {os.path.basename(sicherung)} (Ordner daten)."))
    return render_template("artikel_filter_aufraeumen.html", zeilen=_filter_kandidaten(),
                           im_lager=query("SELECT COUNT(*) AS n FROM filterlager", one=True)["n"])


def artikel_importieren(daten):
    from artikel_suche import norm
    import openpyxl
    wb = openpyxl.load_workbook(io.BytesIO(daten), data_only=True)
    zeilen = list(wb.active.iter_rows(values_only=True))
    if not zeilen:
        raise ValueError("Die Datei ist leer.")
    kopf = [str(h or "").strip().upper() for h in zeilen[0]]
    if "BEZEICHNUNG1" not in kopf:
        raise ValueError("Spalte „BEZEICHNUNG1“ nicht gefunden – ist das die Artikel-Liste aus KFZ-Faktura?")
    vorhanden = {(norm(a["artnummer"]), norm(a["bezeichnung"]), norm(a["hersteller"]))
                 for a in query("SELECT artnummer, bezeichnung, hersteller FROM artikel")}
    neu = uebersprungen = 0
    for z in zeilen[1:]:
        r = dict(zip(kopf, z))
        t = lambda k: str(r.get(k) if r.get(k) is not None else "").strip()
        bez = t("BEZEICHNUNG1")
        if not bez:
            continue
        schluessel = (norm(t("ARTNUMMER")), norm(bez), norm(t("HERSTELLERNAME")))
        if schluessel in vorhanden:
            uebersprungen += 1
            continue
        vorhanden.add(schluessel)
        db().execute(
            "INSERT INTO artikel (artnummer, bezeichnung, bezeichnung2, ean, hersteller, warengruppe, einheit, vk, ek, ersetzt_durch) "
            "VALUES (?,?,?,?,?,?,?,?,?,?)",
            (t("ARTNUMMER"), bez, t("BEZEICHNUNG2"), t("EAN"), t("HERSTELLERNAME"), t("WARENGRUPPENBEZEICHNUNG"),
             t("EINHEIT").rstrip("."), kommazahl(t("VKPNETTO") or 0), kommazahl(t("EKPNETTO") or 0), t("ERSETZUNG")))
        neu += 1
    db().commit()
    return neu, uebersprungen


@app.route("/artikel/import", methods=["GET", "POST"])
def artikel_import():
    ergebnis = fehler = None
    if request.method == "POST":
        datei = request.files.get("datei")
        if not datei or not datei.filename:
            fehler = "Bitte eine Excel-Datei auswählen."
        else:
            try:
                ergebnis = artikel_importieren(datei.read())
            except Exception as ex:
                fehler = f"Import fehlgeschlagen: {ex}"
    return render_template("artikel_import.html", ergebnis=ergebnis, fehler=fehler)


# ----------------------------------------------------------------------
#  Lieferscheine: Artikel in die Artikelliste übernehmen, im Nachweis einfügen
# ----------------------------------------------------------------------
def _artikel_finden(artnummer, hersteller=""):
    from artikel_suche import norm
    n = norm(artnummer).replace(" ", "")
    if not n:
        return None
    treffer = [a for a in query("SELECT * FROM artikel") if norm(a["artnummer"]).replace(" ", "") == n]
    for a in treffer:
        if hersteller and norm(a["hersteller"]) == norm(hersteller):
            return a
    return treffer[0] if treffer else None


def _ls_ordner():
    ordner = os.path.join(os.path.dirname(DB) or ".", "lieferscheine")
    os.makedirs(ordner, exist_ok=True)
    return ordner


def _ls_aufraeumen():
    """Hochgeladene, aber nie übernommene Scans nach 3 Tagen entfernen."""
    try:
        benutzt = {r[0] for r in query("SELECT datei FROM lieferscheine WHERE datei!=''")}
        for name in os.listdir(_ls_ordner()):
            pfad = os.path.join(_ls_ordner(), name)
            if name not in benutzt and time.time() - os.path.getmtime(pfad) > 3 * 86400:
                os.remove(pfad)
    except OSError:
        pass


def ls_an_paperless(lid):
    """Schickt den Original-Scan eines Lieferscheins an Paperless und merkt sich das Ergebnis. Gibt (ok, Text) zurück."""
    import paperless
    ls = query("SELECT * FROM lieferscheine WHERE id=?", (lid,), one=True)
    if not ls or not ls["datei"]:
        return False, "Zu diesem Lieferschein ist kein Scan gespeichert."
    pfad = os.path.join(_ls_ordner(), ls["datei"])
    if not os.path.exists(pfad):
        return False, "Die Scan-Datei fehlt auf dem Server."
    titel = " ".join(x for x in ("Lieferschein", ls["nummer"], ls["lieferant"]) if x)
    ok, text = paperless.senden(pfad, ls["dateiname"] or f"{titel}.pdf", titel, ls["datum"], ls["lieferant"])
    db().execute("UPDATE lieferscheine SET paperless=? WHERE id=?",
                 (f"ok {datetime.now().strftime('%d.%m.%Y %H:%M')}" if ok else f"fehler: {text}", lid))
    db().commit()
    return ok, text


@app.route("/lieferschein/<int:id_>/scan")
def lieferschein_scan(id_):
    ls = query("SELECT * FROM lieferscheine WHERE id=?", (id_,), one=True)
    if not ls or not ls["datei"]:
        abort(404)
    pfad = os.path.join(_ls_ordner(), ls["datei"])
    if not os.path.exists(pfad):
        abort(404)
    with open(pfad, "rb") as f:
        return Response(f.read(), mimetype="application/pdf", headers={"Content-Disposition": "inline", "X-Content-Type-Options": "nosniff"})


@app.post("/lieferschein/<int:id_>/paperless")
def lieferschein_paperless(id_):
    ok, text = ls_an_paperless(id_)
    return redirect(url_for("lieferscheine_liste", etikett="ok" if ok else "fehler",
                            meldung=("Lieferschein " + text) if ok else text))


@app.post("/paperless/test")
def paperless_test():
    import paperless
    ok, text = paperless.testen()
    return redirect(url_for("lieferscheine_liste", etikett="ok" if ok else "fehler", meldung=text))


# --- Scanner im Firmennetz: Auftrag anlegen, der Scan-Rechner (scan-abholer.py) holt ihn ab und lädt das PDF hoch ---
@app.post("/lieferschein/scan-start")
def scan_start():
    _ls_aufraeumen()
    db().execute("UPDATE scanauftraege SET status='fehler', fehler='abgebrochen' WHERE status IN ('offen','laeuft')")
    cur = db().execute("INSERT INTO scanauftraege (erstellt) VALUES (?)", (datetime.now().strftime("%Y-%m-%d %H:%M:%S"),))
    db().commit()
    return redirect(url_for("scan_warten", id_=cur.lastrowid))


@app.get("/lieferschein/scan/<int:id_>")
def scan_warten(id_):
    if not query("SELECT id FROM scanauftraege WHERE id=?", (id_,), one=True):
        abort(404)
    return render_template("lieferschein_scan.html", id_=id_)


@app.get("/lieferschein/scan/<int:id_>/status")
def scan_status(id_):
    a = query("SELECT status, fehler FROM scanauftraege WHERE id=?", (id_,), one=True)
    if not a:
        abort(404)
    if a["status"] == "offen" and (datetime.now() - datetime.strptime(
            query("SELECT erstellt FROM scanauftraege WHERE id=?", (id_,), one=True)["erstellt"], "%Y-%m-%d %H:%M:%S")).total_seconds() > 180:
        db().execute("UPDATE scanauftraege SET status='fehler', fehler=? WHERE id=?",
                     ("Der Scan-Rechner hat sich nicht gemeldet (läuft scan-abholer.py?).", id_))
        db().commit()
        a = query("SELECT status, fehler FROM scanauftraege WHERE id=?", (id_,), one=True)
    return jsonify(status=a["status"], fehler=a["fehler"])


@app.get("/lieferschein/scan/<int:id_>/datei")
def scan_datei(id_):
    a = query("SELECT datei FROM scanauftraege WHERE id=? AND status='fertig'", (id_,), one=True)
    if not a or not a["datei"]:
        abort(404)
    return send_file(os.path.join(_ls_ordner(), a["datei"]), mimetype="application/pdf")


@app.get("/api/scan/offen")
def api_scan_offen():
    """Für den Scan-Rechner: offene Scan-Aufträge (werden dabei auf 'läuft' gesetzt)."""
    zeilen = query("SELECT id FROM scanauftraege WHERE status='offen' ORDER BY id")
    for z in zeilen:
        db().execute("UPDATE scanauftraege SET status='laeuft' WHERE id=?", (z["id"],))
    db().commit()
    return jsonify([{"id": z["id"]} for z in zeilen])


@app.post("/api/scan/<int:id_>/fertig")
def api_scan_fertig(id_):
    """Der Scan-Rechner liefert das PDF (Feld 'datei') oder meldet einen Fehler (Feld 'fehler')."""
    if not query("SELECT id FROM scanauftraege WHERE id=?", (id_,), one=True):
        abort(404)
    f = request.files.get("datei")
    if f:
        roh = f.read()
        if not roh.startswith(b"%PDF"):
            from lieferschein_import import bilder_zu_pdf
            roh = bilder_zu_pdf([roh])
        name = f"scan_{secrets.token_hex(8)}.pdf"
        with open(os.path.join(_ls_ordner(), name), "wb") as fh:
            fh.write(roh)
        db().execute("UPDATE scanauftraege SET status='fertig', datei=?, fehler='' WHERE id=?", (name, id_))
    else:
        db().execute("UPDATE scanauftraege SET status='fehler', fehler=? WHERE id=?",
                     (str(request.form.get("fehler") or "Scan fehlgeschlagen")[:300], id_))
    db().commit()
    return jsonify(ok=True)


@app.route("/lieferschein/import", methods=["GET", "POST"])
def lieferschein_import():
    from lieferschein_import import parse_lieferschein, bilder_zu_pdf
    docs = []
    if request.method == "POST":
        _ls_aufraeumen()
        eingang = []                                   # (Name, PDF-Bytes)
        for datei in request.files.getlist("dateien"):
            if datei.filename:
                roh = datei.read()
                if not roh.startswith(b"%PDF"):        # Foto/Bild statt PDF → in PDF wandeln
                    try:
                        roh = bilder_zu_pdf([roh])
                    except Exception:
                        docs.append({"datei": datei.filename, "fehler": "Datei ist weder PDF noch Bild."})
                        continue
                eingang.append((datei.filename, roh))
        fotos = [f.read() for f in request.files.getlist("fotos") if f.filename]
        if fotos:                                      # alle Kamera-Fotos = Seiten EINES Lieferscheins
            try:
                eingang.append((f"Foto_{datetime.now():%Y%m%d_%H%M%S}.pdf", bilder_zu_pdf(fotos)))
            except Exception as ex:
                docs.append({"datei": "Fotos", "fehler": str(ex)})
        for name, roh in eingang:
            datei = type("D", (), {"filename": name})()
            try:
                d = parse_lieferschein(roh)
            except Exception as ex:
                docs.append({"datei": datei.filename, "fehler": str(ex)})
                continue
            d["datei"] = datei.filename
            d["gespeichert"] = ""
            if d["nummer"]:
                vorh = query("SELECT id FROM lieferscheine WHERE nummer=? AND lieferant=?", (d["nummer"], d["lieferant"]), one=True)
                d["doppelt"] = vorh["id"] if vorh else None
            if not d.get("doppelt"):                      # Original-Scan aufbewahren (für „Scan öffnen“ und Paperless)
                d["gespeichert"] = f"{secrets.token_hex(8)}.pdf"
                with open(os.path.join(_ls_ordner(), d["gespeichert"]), "wb") as f:
                    f.write(roh)
            for p in d["positionen"]:
                a = _artikel_finden(p["artnummer"], p["hersteller"])
                p["vorhanden"] = a["id"] if a else None
            docs.append(d)
    return render_template("lieferschein_import.html", docs=docs, gesendet=request.method == "POST", ergebnis=None)


@app.post("/lieferschein/speichern")
def lieferschein_speichern():
    neu = akt = anzahl_ls = 0
    nummern = []
    lids = []
    for i in range(request.form.get("n_docs", type=int) or 0):
        f = lambda k: request.form.get(f"d{i}_{k}", "").strip()
        L = lambda k: request.form.getlist(f"d{i}_{k}")
        zeilen = []
        for j, bez in enumerate(L("bez")):
            art = L("art")[j].strip()
            if not (bez.strip() or art):
                continue
            zeilen.append({"art": art, "bez": bez.strip() or art, "her": L("her")[j].strip(), "menge": kommazahl(L("menge")[j], 1) or 1,
                           "einh": L("einh")[j].strip(), "preis": kommazahl(L("preis")[j]), "edv": L("edv")[j].strip()})
        if not zeilen:
            continue
        scan = f("datei") if re.fullmatch(r"[0-9a-f]{16}\.pdf", f("datei")) and os.path.exists(os.path.join(_ls_ordner(), f("datei"))) else ""
        lid = speichern("lieferscheine", {"nummer": f("nummer"), "datum": f("datum"), "lieferant": f("lieferant"),
                                          "empfaenger": f("empfaenger"), "nachweis_id": None,
                                          "erstellt": datetime.now().strftime("%Y-%m-%d %H:%M"),
                                          "datei": scan, "dateiname": os.path.basename(f("orig")), "paperless": ""})
        anzahl_ls += 1
        lids.append(lid if scan else None)
        nummern.append(f("nummer"))
        for k, z in enumerate(zeilen, 1):
            a = _artikel_finden(z["art"], z["her"])
            if a:
                if z["preis"] > 0:
                    db().execute("UPDATE artikel SET ek=? WHERE id=?", (z["preis"], a["id"]))
                if z["her"] and not a["hersteller"]:
                    db().execute("UPDATE artikel SET hersteller=? WHERE id=?", (z["her"], a["id"]))
                if z["einh"] and not a["einheit"]:
                    db().execute("UPDATE artikel SET einheit=? WHERE id=?", (z["einh"], a["id"]))
                akt += 1
                aid = a["id"]
            else:
                notiz = f"{(f('lieferant') or 'Lieferant').split(' ')[0]} EDV-Nr {z['edv']}" if z["edv"] else ""
                aid = speichern("artikel", {"artnummer": z["art"], "bezeichnung": z["bez"], "bezeichnung2": "", "ean": "",
                                            "hersteller": z["her"], "warengruppe": "", "einheit": z["einh"], "vk": 0,
                                            "ek": z["preis"], "ersetzt_durch": "", "notiz": notiz})
                neu += 1
            db().execute("INSERT INTO lieferschein_positionen (lieferschein_id, pos, artnummer, bezeichnung, hersteller, menge, "
                         "einheit, preis, edv, artikel_id) VALUES (?,?,?,?,?,?,?,?,?,?)",
                         (lid, k, z["art"], z["bez"], z["her"], z["menge"], z["einh"], z["preis"], z["edv"], aid))
        db().commit()
    import paperless
    paper = None
    if paperless.automatisch() and any(lids):
        gut = [ls_an_paperless(lid)[0] for lid in lids if lid]
        paper = {"ok": sum(gut), "fehler": len(gut) - sum(gut)}
    return render_template("lieferschein_import.html", docs=[], gesendet=True, paper=paper,
                           ergebnis={"ls": anzahl_ls, "neu": neu, "akt": akt, "nummern": nummern})


@app.route("/lieferscheine")
def lieferscheine_liste():
    rows = query("SELECT * FROM lieferscheine ORDER BY datum DESC, id DESC")
    pos = {}
    for p in query(REST_SQL + " ORDER BY p.lieferschein_id, p.pos"):
        zu = query("""SELECT z.menge, z.nachweis_id, f.kennzeichen FROM lieferschein_zuordnung z
                      JOIN nachweise n ON n.id=z.nachweis_id LEFT JOIN fahrzeuge f ON f.id=n.fahrzeug_id
                      WHERE z.position_id=?""", (p["id"],))
        pos.setdefault(p["lieferschein_id"], []).append({**dict(p), "zu": zu})
    import paperless
    return render_template("lieferscheine.html", rows=rows, pos=pos, paperless_an=paperless.konfiguriert())


@app.post("/lieferschein/<int:id_>/loeschen")
def lieferschein_loeschen(id_):
    db().execute("DELETE FROM lieferschein_zuordnung WHERE position_id IN "
                 "(SELECT id FROM lieferschein_positionen WHERE lieferschein_id=?)", (id_,))
    db().execute("DELETE FROM lieferschein_positionen WHERE lieferschein_id=?", (id_,))
    db().execute("DELETE FROM lieferscheine WHERE id=?", (id_,))
    db().commit()
    return redirect(url_for("lieferscheine_liste"))


@app.route("/api/lieferschein/<int:id_>")
def api_lieferschein(id_):
    """Noch nicht zugeordnete Positionen (mit Restmenge) eines Lieferscheins."""
    out = []
    for p in query(REST_SQL + " WHERE p.lieferschein_id=? ORDER BY p.pos", (id_,)):
        if p["rest"] <= 0.0001:
            continue
        bez = p["bezeichnung"]
        if p["hersteller"] and p["hersteller"].lower() not in bez.lower():
            bez += f" {p['hersteller']}"
        out.append({"pid": p["id"], "art": p["artnummer"] or "", "bez": bez, "menge": p["menge"], "rest": p["rest"], "preis": p["preis"] or 0})   # Einkaufspreis
    return jsonify(out)


@app.route("/api/lieferscheine")
def api_lieferscheine():
    return jsonify([{k: r[k] for k in ("id", "nummer", "datum", "lieferant", "anzahl")} for r in lieferscheine_offen()])


# ----------------------------------------------------------------------
#  UVV-Prüfung (Prüfliste am Handy ausfüllen → Protokoll + Eintrag in der Historie)
# ----------------------------------------------------------------------
UVV_FOTO_MAX = 1600


def _uvv_ordner():
    ordner = os.path.join(os.path.dirname(DB) or ".", "uvv")
    os.makedirs(ordner, exist_ok=True)
    return ordner


def _monat_plus(iso_datum, monate):
    try:
        d = datetime.strptime(iso_datum, "%Y-%m-%d")
    except ValueError:
        d = datetime.now()
    gesamt = d.year * 12 + d.month - 1 + monate
    return f"{gesamt // 12}-{gesamt % 12 + 1:02d}"


def _uvv_foto_speichern(uid, punkt, inhalt):
    from PIL import Image, ImageOps
    im = ImageOps.exif_transpose(Image.open(io.BytesIO(inhalt))).convert("RGB")
    im.thumbnail((UVV_FOTO_MAX, UVV_FOTO_MAX))
    name = f"{secrets.token_hex(8)}.jpg"
    im.save(os.path.join(_uvv_ordner(), name), "JPEG", quality=82)
    db().execute("INSERT INTO uvv_fotos (uvv_id, punkt, datei, erstellt) VALUES (?,?,?,?)",
                 (uid, punkt, name, datetime.now().isoformat(timespec="seconds")))


def _uvv_nachweis(uid):
    """Legt zur UVV-Prüfung einen Nachweis an (bzw. aktualisiert ihn) – damit steht sie in der Historie des Fahrzeugs."""
    import uvv
    u = query("SELECT * FROM uvv_pruefungen WHERE id=?", (uid,), one=True)
    if not u or not u["fahrzeug_id"]:
        return
    f = query("SELECT kunde_id FROM fahrzeuge WHERE id=?", (u["fahrzeug_id"],), one=True)
    punkte = json.loads(u["punkte"] or "{}")
    maengel = [f"{text}: {(punkte.get(k) or {}).get('n', '').strip() or 'Mangel'}"
               for _ab, k, text, _h in uvv.alle_punkte(u["vorlage"], u["hebezeug"], u["antrieb"]) if (punkte.get(k) or {}).get("s") == "mangel"]
    bem = uvv.ERGEBNISSE.get(u["ergebnis"], "")
    if u["naechste"]:
        bem += f"\nNächste Prüfung: {u['naechste'][5:7]}/{u['naechste'][:4]}"
    if maengel:
        bem += "\nMängel:\n- " + "\n- ".join(maengel)
    if u["bemerkung"]:
        bem += "\n" + u["bemerkung"]
    d = {"datum": u["datum"], "fahrzeug_id": u["fahrzeug_id"], "kunde_id": f["kunde_id"] if f else None,
         "km_stand": u["betriebsstunden"] or 0, "stand_einheit": "h", "auftragsart": "UVV-Prüfung",
         "bearbeiter": u["pruefer"], "bemerkung": bem.strip()}
    nid = u["nachweis_id"] if u["nachweis_id"] and query("SELECT id FROM nachweise WHERE id=?", (u["nachweis_id"],), one=True) else None
    nid = speichern("nachweise", d, nid)
    db().execute("DELETE FROM positionen WHERE nachweis_id=?", (nid,))
    db().execute("INSERT INTO positionen (nachweis_id, pos, bezeichnung, menge, einzelpreis, artnummer) VALUES (?,?,?,?,?,?)",
                 (nid, 1, f"UVV-Prüfung (BetrSichV § 14 / DGUV V1) – {bem.splitlines()[0] if bem else ''}".strip(" –"), 1, 0, ""))
    db().execute("UPDATE uvv_pruefungen SET nachweis_id=? WHERE id=?", (nid, uid))
    if u["betriebsstunden"]:
        db().execute("UPDATE fahrzeuge SET km_stand=? WHERE id=? AND km_stand<?", (u["betriebsstunden"], u["fahrzeug_id"], u["betriebsstunden"]))
    db().commit()


@app.route("/uvv")
def uvv_liste():
    import uvv
    q = request.args.get("q", "").strip()
    sql = """SELECT u.*, f.kennzeichen, f.marke, f.modell, f.kategorie FROM uvv_pruefungen u
             LEFT JOIN fahrzeuge f ON f.id=u.fahrzeug_id WHERE 1=1"""
    par = []
    if q:
        sql += " AND (f.kennzeichen LIKE ? OR f.marke LIKE ? OR f.modell LIKE ? OR u.pruefer LIKE ?)"
        par += [f"%{q}%"] * 4
    rows = query(sql + " ORDER BY u.datum DESC, u.id DESC", par)
    return render_template("uvv_liste.html", rows=rows, q=q, ergebnisse=uvv.ERGEBNISSE, fahrzeuge=_fz_auswahl())


def uvv_formular(id_=None):
    import uvv
    u = query("SELECT * FROM uvv_pruefungen WHERE id=?", (id_,), one=True) if id_ else None
    if id_ and not u:
        abort(404)
    fz_id = u["fahrzeug_id"] if u else request.values.get("fahrzeug_id", type=int)
    fz = query("SELECT * FROM fahrzeuge WHERE id=?", (fz_id,), one=True) if fz_id else None
    if not fz:
        return redirect(url_for("uvv_liste", waehlen=1))
    if request.method == "POST":
        vorlage_name = request.form.get("vorlage", "")
        if vorlage_name not in uvv.VORLAGEN:
            vorlage_name = uvv.vorlage_fuer(fz["kategorie"], fz["fz_klasse"])
        v = uvv.vorlage(vorlage_name)
        hebezeug = 1 if v.get("hebezeug") and request.form.get("hebezeug") == "1" else 0
        antrieb = request.form.get("antrieb", "")
        if antrieb not in (v.get("antriebe") or []):
            antrieb = uvv.antrieb_fuer(vorlage_name, fz["kategorie"])
        punkte = {}
        for _ab, key, _t, _h in uvv.alle_punkte(vorlage_name, alle=True):
            s = request.form.get(f"p_{key}", "")
            n = request.form.get(f"n_{key}", "").strip()[:500]
            if s in uvv.STATUS or n:
                punkte[key] = {"s": s if s in uvv.STATUS else "", "n": n}
        z = uvv.zaehlen(punkte, vorlage_name, hebezeug, antrieb)
        ergebnis = request.form.get("ergebnis", "")
        if ergebnis not in uvv.ERGEBNISSE:
            ergebnis = "maengel" if z["mangel"] else "ok"
        datum = request.form.get("datum", "").strip() or date.today().isoformat()
        jetzt = datetime.now().isoformat(timespec="seconds")
        d = {"fahrzeug_id": fz["id"], "vorlage": vorlage_name, "datum": datum,
             "pruefer": request.form.get("pruefer", "").strip()[:80],
             "betriebsstunden": zahl(request.form.get("betriebsstunden", "0")), "hebezeug": hebezeug, "antrieb": antrieb,
             "punkte": json.dumps(punkte, ensure_ascii=False), "ergebnis": ergebnis,
             "mangel_frist": request.form.get("mangel_frist", "").strip(),
             "naechste": request.form.get("naechste", "").strip()[:7],
             "bemerkung": request.form.get("bemerkung", "").strip()[:2000],
             "name_betreiber": request.form.get("name_betreiber", "").strip()[:80], "geaendert": jetzt}
        for feld in ("unterschrift_pruefer", "unterschrift_betreiber"):
            wert = request.form.get(feld, "")
            if wert == "leer":
                d[feld] = ""
            elif wert.startswith("data:image/png;base64,") and len(wert) < 600_000:
                d[feld] = wert
        if not id_:
            d["erstellt"] = jetzt
        id_ = speichern("uvv_pruefungen", d, id_)
        for fid in request.form.getlist("foto_weg"):
            r = query("SELECT * FROM uvv_fotos WHERE id=? AND uvv_id=?", (int(fid), id_), one=True) if fid.isdigit() else None
            if r:
                try:
                    os.remove(os.path.join(_uvv_ordner(), r["datei"]))
                except OSError:
                    pass
                db().execute("DELETE FROM uvv_fotos WHERE id=?", (r["id"],))
        fehler = 0
        for feldname in request.files:
            if not feldname.startswith("f_"):
                continue
            for datei in request.files.getlist(feldname):
                if datei and datei.filename:
                    try:
                        _uvv_foto_speichern(id_, feldname[2:], datei.read())
                    except Exception:
                        fehler += 1
        db().commit()
        _uvv_nachweis(id_)
        meldung = "UVV-Prüfung gespeichert." + (f" {fehler} Foto(s) konnten nicht gelesen werden." if fehler else "")
        return redirect(_meldung_url(url_for("uvv_protokoll", id_=id_), "fehler" if fehler else "ok", meldung))
    vorher = query("SELECT vorlage, hebezeug, antrieb FROM uvv_pruefungen WHERE fahrzeug_id=? AND id!=? ORDER BY datum DESC, id DESC LIMIT 1",
                   (fz["id"], id_ or 0), one=True)
    vorlage_name = request.args.get("vorlage", "")
    if vorlage_name not in uvv.VORLAGEN:      # gewählt > gespeichert > wie bei der letzten Prüfung > passend zur Kategorie
        vorlage_name = (u["vorlage"] if u else (vorher["vorlage"] if vorher else "")) or uvv.vorlage_fuer(fz["kategorie"], fz["fz_klasse"])
    v = uvv.vorlage(vorlage_name)
    if u:
        werte = dict(u)
    else:
        letzte = query("SELECT pruefer FROM uvv_pruefungen ORDER BY id DESC LIMIT 1", one=True)
        werte = {"datum": date.today().isoformat(), "pruefer": letzte["pruefer"] if letzte else "",
                 "betriebsstunden": fz["km_stand"] or "", "hebezeug": vorher["hebezeug"] if vorher else 0, "punkte": "{}",
                 "antrieb": vorher["antrieb"] if vorher else "",
                 "ergebnis": "", "mangel_frist": "", "naechste": _monat_plus(date.today().isoformat(), 12),
                 "bemerkung": "", "name_betreiber": "", "unterschrift_pruefer": "", "unterschrift_betreiber": ""}
    if werte.get("antrieb") not in (v.get("antriebe") or []):
        werte["antrieb"] = uvv.antrieb_fuer(vorlage_name, fz["kategorie"])
    fotos = {}
    for r in (query("SELECT * FROM uvv_fotos WHERE uvv_id=? ORDER BY id", (id_,)) if id_ else []):
        fotos.setdefault(r["punkt"], []).append(r)
    letzte_pruefung = query("SELECT datum FROM uvv_pruefungen WHERE fahrzeug_id=? AND id!=? ORDER BY datum DESC LIMIT 1",
                            (fz["id"], id_ or 0), one=True)
    return render_template("uvv_form.html", u=werte, id=id_, fz=fz, abschnitte=v["abschnitte"], vorlage_titel=v["titel"],
                           vorlage_name=vorlage_name, vorlage=v, vorlagen={k: x["titel"] for k, x in uvv.VORLAGEN.items()},
                           antriebe=uvv.ANTRIEBE, vorschlag=uvv.vorlage_fuer(fz["kategorie"], fz["fz_klasse"]), punkte=json.loads(werte["punkte"] or "{}"), fotos=fotos,
                           status=uvv.STATUS, ergebnisse=uvv.ERGEBNISSE, letzte_pruefung=letzte_pruefung)


@app.route("/uvv/neu", methods=["GET", "POST"])
def uvv_neu():
    return uvv_formular()


@app.route("/uvv/<int:id_>", methods=["GET", "POST"])
def uvv_bearbeiten(id_):
    return uvv_formular(id_)


@app.route("/uvv/<int:id_>/protokoll")
def uvv_protokoll(id_):
    import uvv
    u = query("SELECT * FROM uvv_pruefungen WHERE id=?", (id_,), one=True)
    if not u:
        abort(404)
    fz = query("SELECT * FROM fahrzeuge WHERE id=?", (u["fahrzeug_id"],), one=True)
    k = query("SELECT * FROM kunden WHERE id=?", (fz["kunde_id"],), one=True) if fz and fz["kunde_id"] else None
    punkte = json.loads(u["punkte"] or "{}")
    v = uvv.vorlage(u["vorlage"])
    abschnitte = [ab for ab in v["abschnitte"] if uvv.gilt(ab, u["hebezeug"], u["antrieb"])]
    fotos = query("SELECT * FROM uvv_fotos WHERE uvv_id=? ORDER BY id", (id_,))
    texte = {key: text for ab in v["abschnitte"] for key, text, _h in ab["punkte"]}
    return render_template("uvv_protokoll.html", u=u, fz=fz, k=k, punkte=punkte, abschnitte=abschnitte, vorlage_titel=v["titel"], vorlage=v,
                           antrieb_text=uvv.ANTRIEBE.get(u["antrieb"], ""),
                           status=uvv.STATUS, ergebnisse=uvv.ERGEBNISSE, grundlage=v["grundlage"], fotos=fotos, texte=texte,
                           z=uvv.zaehlen(punkte, u["vorlage"], u["hebezeug"], u["antrieb"]))


@app.post("/uvv/<int:id_>/loeschen")
def uvv_loeschen(id_):
    u = query("SELECT * FROM uvv_pruefungen WHERE id=?", (id_,), one=True)
    if u:
        for r in query("SELECT datei FROM uvv_fotos WHERE uvv_id=?", (id_,)):
            try:
                os.remove(os.path.join(_uvv_ordner(), r["datei"]))
            except OSError:
                pass
        db().execute("DELETE FROM uvv_fotos WHERE uvv_id=?", (id_,))
        if u["nachweis_id"]:
            _nachweis_entfernen(u["nachweis_id"])
        db().execute("DELETE FROM uvv_pruefungen WHERE id=?", (id_,))
        db().commit()
    return redirect(url_for("uvv_liste"))


@app.route("/uvv/foto/<name>")
def uvv_foto(name):
    if not re.fullmatch(r"[0-9a-f]{16}\.jpg", name):
        abort(404)
    pfad = os.path.join(_uvv_ordner(), name)
    if not os.path.exists(pfad):
        abort(404)
    return send_file(pfad, mimetype="image/jpeg")



# ----------------------------------------------------------------------
#  Schnittstelle für die Aufgaben-App (Anmeldung wie /api/: Basic-Auth)
# ----------------------------------------------------------------------
@app.get("/api/fahrzeuge")
def api_fahrzeuge():
    rows = query("""SELECT f.id, f.fz_nr, f.kennzeichen, f.marke, f.modell, f.kategorie, k.firma AS kunde
                    FROM fahrzeuge f LEFT JOIN kunden k ON k.id=f.kunde_id ORDER BY f.kennzeichen, f.marke""")
    return jsonify([dict(r) for r in rows])


@app.post("/api/auftrag-import")
def api_auftrag_import():
    """Legt einen Auftrag aus einer Aufgabe an bzw. aktualisiert ihn (gleiche ext_id). Status/Positionen bleiben unberührt."""
    d = request.get_json(silent=True) or {}
    ext = str(d.get("ext_id") or "").strip()[:64]
    titel = str(d.get("titel") or "").strip()[:300]
    if not ext or not titel:
        return jsonify(fehler="ext_id und titel fehlen"), 400
    fid = d.get("fahrzeug_id")
    fid = int(fid) if str(fid or "").isdigit() and query("SELECT id FROM fahrzeuge WHERE id=?", (int(fid),), one=True) else None
    kid = None
    if fid:
        f = query("SELECT kunde_id FROM fahrzeuge WHERE id=?", (fid,), one=True)
        kid = f["kunde_id"] if f else None
    faellig = str(d.get("faellig") or "")[:10]
    if faellig and not re.fullmatch(r"\d{4}-\d\d-\d\d", faellig):
        faellig = ""
    daten = {"titel": titel, "notiz": str(d.get("notiz") or "")[:20000], "faellig": faellig,
             "fahrzeug_id": fid, "kunde_id": kid, "quelle": q if re.match(r"https?://", q := str(d.get("quelle") or "")[:500]) else ""}
    alt = query("SELECT id FROM auftraege WHERE ext_id=?", (ext,), one=True)
    if alt:
        speichern("auftraege", daten, alt["id"])
        db().execute("UPDATE dokumente SET fahrzeug_id=? WHERE auftrag_id=?", (fid, alt["id"]))   # Fahrzeug geändert → Dateien mitnehmen
        db().commit()
        aid, neu = alt["id"], False
    else:
        daten.update(ext_id=ext, erstellt=date.today().isoformat(), status="offen",
                     auftragsart=str(d.get("auftragsart") or "")[:100])
        aid, neu = speichern("auftraege", daten), True
    return jsonify(id=aid, neu=neu, url=url_for("auftrag_bearbeiten", id_=aid))


@app.post("/api/auftrag/<int:aid>/dokument")
def api_auftrag_dokument(aid):
    a = query("SELECT id, fahrzeug_id FROM auftraege WHERE id=?", (aid,), one=True)
    if not a:
        return jsonify(fehler="Auftrag nicht gefunden"), 404
    original = os.path.basename(request.args.get("name", "datei"))[:200] or "datei"
    ende = os.path.splitext(original)[1].lower()
    if ende not in DOK_ENDUNGEN:
        return jsonify(fehler=f"Dateityp {ende or '(ohne Endung)'} nicht erlaubt"), 415
    art = request.args.get("art", "")
    art = art if art in DOK_ARTEN else ("Rechnung / Beleg" if art == "Rechnung" else "Sonstiges")
    name = f"{secrets.token_hex(8)}{ende}"
    pfad = os.path.join(_dok_ordner(), name)
    with open(pfad, "wb") as fh:
        while True:
            stueck = request.stream.read(1 << 16)
            if not stueck:
                break
            fh.write(stueck)
    titel = request.args.get("titel", "").strip()[:300] or os.path.splitext(original)[0]
    cur = db().execute("INSERT INTO dokumente (fahrzeug_id, art, titel, dateiname, datei, groesse, erstellt, auftrag_id) VALUES (?,?,?,?,?,?,?,?)",
                       (a["fahrzeug_id"], art, titel, original, name, os.path.getsize(pfad),
                        datetime.now().isoformat(timespec="seconds"), aid))
    db().commit()
    return jsonify(id=cur.lastrowid)


init_db()
if os.environ.get("ETIKETT_WORKER", "1") == "1":
    threading.Thread(target=_druck_hintergrund, daemon=True).start()
    threading.Thread(target=_aufgaben_hintergrund, daemon=True).start()

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 8080)), debug=False)
