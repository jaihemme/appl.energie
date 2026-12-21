#!/usr/bin/env python3
"""SolarEdge Monitoring V2, accès propriétaire (Python 3.9+).

Créer une application Site Access avec SITE_DATA, origine http://localhost:8080
et redirection http://localhost:8080/oauth/callback. Dans ~/.config/cottens/solar.env
définir SOLAREDGE_SITE_ID, SOLAREDGE_CLIENT_ID et SOLAREDGE_CLIENT_SECRET.
Lancer avec --authorize --once, puis sans ces options pour la collecte continue.
Utiliser un seul collecteur par site et garder les jetons hors du dépôt.
"""
import secrets
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlsplit
from datetime import timezone
import argparse
import csv
import fcntl
import json
import logging
import math
import os
import tempfile
import time
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from http.client import HTTPSConnection, HTTPException
from pathlib import Path
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Europe/Zurich")
DAY = timedelta(days=1)
HEADER = ["timestamp", "energy_wh", "average_power_w"]

@contextmanager
def atomic(path):
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", newline="",
                                     dir=path.parent, delete=False) as out:
        tmp = Path(out.name)
        try:
            yield out
            out.close()
            tmp.replace(path)
        finally:
            tmp.unlink(missing_ok=True)


def save(path, obj):
    with atomic(path) as out:
        json.dump(obj, out, indent=2, allow_nan=False)



def reserve(path):
    """Garde une marge sous 2 000 crédits et 10 appels/minute."""
    now = time.time()
    calls = json.loads(path.read_text()) if path.exists() else []
    calls = sorted(t for t in calls if t > now - 31 * 86400)
    if len(calls) >= 1950:
        raise SystemExit("Plafond local de 1 950 appels sur 31 jours atteint.")
    if len(calls) >= 9:
        time.sleep(max(0, calls[-9] + 61 - now))
    save(path, calls + [time.time()])


def oauth_error(response, grant):
    """Traduire les erreurs connues sans recopier de données confidentielles."""
    try:
        body = json.load(response)
    except ValueError:
        body = None
    if not isinstance(body, dict):
        return "OAuth : réponse d’erreur illisible."
    error = str(body.get("error", ""))
    description = str(body.get("error_description", "")).lower()
    if error == "invalid_client":
        return ("OAuth invalid_client : vérifier SOLAREDGE_CLIENT_ID et SOLAREDGE_CLIENT_SECRET "
                "de la même application. Les variables d’environnement priment sur solar.env.")
    if "redirect" in description:
        return "OAuth : vérifier l’adresse de redirection par défaut dans la console SolarEdge."
    if error in ("invalid_request", "invalid_grant"):
        if grant == "refresh_token":
            return f"OAuth {error} : renouvellement refusé. Relancer --authorize."
        if "invalid code" in description or error == "invalid_grant":
            return f"OAuth {error} : code refusé ou expiré. Relancer --authorize avec un nouveau lien."
        return "OAuth invalid_request : requête d’échange refusée."
    if error == "invalid_scope":
        return "OAuth invalid_scope : vérifier la permission SITE_DATA dans l’application SolarEdge."
    if error in ("unauthorized_client", "unsupported_grant_type", "access_denied"):
        return f"OAuth {error} : vérifier la configuration Site Access."
    return "OAuth : échec de l’échange sans motif reconnu."


def request(path, token=None, payload=None):
    conn = HTTPSConnection("monitoringapi.solaredge.com", timeout=30)
    headers = {"Accept": "application/json"}
    try:
        if payload:
            headers["Content-Type"] = "application/json"
            conn.request("POST", "/v2/" + path, json.dumps(payload), headers)
        else:
            headers["Authorization"] = "Bearer " + token
            conn.request("GET", "/v2/" + path, headers=headers)
        response = conn.getresponse()
        if response.status == 200:
            return json.load(response)
        logging.error("SolarEdge V2 %s HTTP %s", path.split("?")[0], response.status)
        if payload and response.status in (400, 401, 403):
            raise SystemExit(oauth_error(response, payload["grant_type"]))
        if response.status == 401 and not payload:
            raise PermissionError
        if response.status in (400, 401, 403, 404, 410):
            raise SystemExit("Vérifier les identifiants V2, le site et SITE_DATA. Relancer --authorize si nécessaire.")
        raise RuntimeError("API indisponible ou limite atteinte")
    finally:
        conn.close()


def authorize(client, site):
    nonce = secrets.token_hex(24)
    # SolarEdge utilise la redirection enregistrée pour cette application.
    params = dict(client_id=client, external_id=nonce)
    url = "https://connect.solaredge.com/authorize?" + urlencode(params)

    class Callback(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass  # Le code OAuth est confidentiel.

        def do_GET(self):
            parsed = urlsplit(self.path)
            if parsed.path not in ("/", "/oauth/callback"):
                self.send_error(404, "Chemin OAuth inconnu")
                return
            q = parse_qs(parsed.query, keep_blank_values=True)
            if q.get("site_id") != [site]:
                self.send_error(400, "Site absent ou different de SOLAREDGE_SITE_ID")
                return
            if q.get("state", q.get("external_id")) != [nonce]:
                self.send_error(400, "Session incorrecte. Utilisez le dernier lien du terminal")
                return
            codes = q.get("code", [])
            if len(codes) != 1 or not codes[0]:
                self.send_error(400, "Code OAuth absent ou ambigu")
                return
            self.server.code = codes[0]
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(b"Code recu. Fermez cet onglet et consultez le terminal.")

    with HTTPServer(("127.0.0.1", 8080), Callback) as server:
        server.timeout = 2
        server.code = None
        print("Ouvrir sur la même machine ou via un tunnel SSH vers le port 8080 :", url, sep="\n", flush=True)
        deadline = time.monotonic() + 600
        while not server.code and time.monotonic() < deadline:
            server.handle_request()
        if not server.code:
            raise SystemExit("Délai dépassé. Relancer --authorize.")
        return server.code


class API:
    def __init__(self, folder, site, client, secret, cache):
        self.folder, self.site, self.cache = folder, site, cache
        self.credentials = dict(client_id=client, client_secret=secret)

    def exchange(self, **grant):
        reserve(self.folder / ".solar_calls.json")
        data = request("oauth2/token", payload={**self.credentials, **grant})
        tokens = dict(access_token=data["access_token"], refresh_token=data["refresh_token"],
                      expires=time.time() + int(data["expires_in"]), site=self.site)
        save(self.cache, tokens)
        return tokens

    def get(self, endpoint, **params):
        tokens = json.loads(self.cache.read_text())
        if tokens["site"] != self.site:
            raise SystemExit("Site différent. Relancer --authorize.")
        path = f"sites/{self.site}/{endpoint}"
        if params:
            path += "?" + urlencode(params)
        for attempt in range(2):
            if attempt or tokens["expires"] <= time.time() + 90:
                tokens = self.exchange(grant_type="refresh_token", refresh_token=tokens["refresh_token"])
            reserve(self.folder / ".solar_calls.json")
            try:
                return request(path, token=tokens["access_token"])
            except PermissionError:
                if attempt:
                    raise SystemExit("Autorisation refusée. Relancer --authorize.")


def archive(folder, day):
    return folder / f"solar_{day}.csv"


def rotate(folder, today):
    current = folder / "solar.csv"
    if current.exists():
        with current.open() as f:
            reader = csv.reader(f)
            if next(reader, None) != HEADER:
                raise ValueError("Format solar.csv inconnu")
            first = next(reader, None)
        if first:
            day = date.fromisoformat(first[0][:10])
            if day < today:
                target = archive(folder, day)
                if target.exists():
                    raise FileExistsError(target)
                current.rename(target)
                return day
    return today


def merge(path, updates):
    rows = {}
    if path.exists():
        with path.open(newline="") as f:
            reader = csv.reader(f)
            if next(reader, None) != HEADER:
                raise ValueError("Format CSV inconnu")
            for stamp, wh, watts in reader:
                rows[stamp] = (wh, watts)
    rows.update(updates)
    with atomic(path) as out:
        writer = csv.writer(out)
        writer.writerow(HEADER)
        for stamp in sorted(rows):
            writer.writerow([stamp, *rows[stamp]])



def energy(api, start, end, today):
    params = {"from": start.isoformat(), "to": end.isoformat(), "resolution": "QUARTER_HOUR"}
    result = api.get("energy", **params)
    factor = {"WH": 1, "KWH": 1000, "MWH": 1000000}[result["unit"].upper()]
    if result["resolution"] != "QUARTER_HOUR":
        raise ValueError("Résolution inattendue")
    days = {}
    for item in result["values"]:
        stamp = datetime.fromisoformat(item["timestamp"].replace("Z", "+00:00"))
        if stamp.tzinfo is None:
            raise ValueError("Décalage horaire absent")
        if item.get("value") is None or not start <= stamp < end:
            continue
        wh = float(item["value"]) * factor
        if math.isfinite(wh) and wh >= 0:
            local = stamp.astimezone(TZ)
            days.setdefault(local.date(), {})[local.isoformat()] = (wh, wh * 4)
    for day, rows in days.items():
        path = api.folder / "solar.csv" if day == today else archive(api.folder, day)
        merge(path, rows)
    logging.info("%s au %s : %d quarts reçus", start, end, sum(map(len, days.values())))


def overview(api, now):
    today = now.date()
    month = today.replace(day=1)
    total = daily = 0.0
    count = 0
    latest = None
    for i in range(today.day):
        day = month + i * DAY
        path = api.folder / "solar.csv" if day == today else archive(api.folder, day)
        if not path.exists():
            continue
        with path.open() as f:
            for row in csv.DictReader(f):
                total += float(row["energy_wh"])
                count += 1
                if day == today:
                    daily += float(row["energy_wh"])
                    latest = row
    snapshot = dict(fetched_at=now.isoformat(timespec="seconds"),
                    timestamp=latest["timestamp"] if latest else None,
                    power_w=float(latest["average_power_w"]) if latest else None,
                    power_basis="quarter_hour_average", today_wh=daily if latest else None,
                    month_wh=total if count else None, month_samples=count)
    path = api.folder / "solar_overview.json"
    old = json.loads(path.read_text()) if path.exists() else {}
    if old.get("lifetime_checked") == str(today):
        snapshot.update(lifetime_wh=old["lifetime_wh"], lifetime_checked=str(today))
    else:
        life = api.get("lifetime-energy")
        factor = {"WH": 1, "KWH": 1000, "MWH": 1000000}[life["unit"].upper()]
        snapshot.update(lifetime_wh=float(life["energy"]) * factor, lifetime_checked=str(today))
    save(path, snapshot)


def collect(api, days):
    now = datetime.now(TZ)
    today = now.date()
    end = datetime.fromtimestamp(int(now.timestamp()) // 900 * 900, timezone.utc)
    marker = api.folder / ".solar_v2_sync"
    start = end - timedelta(hours=12)
    if marker.exists():
        start = min(start, datetime.fromisoformat(marker.read_text()))
    if days:
        midnight = datetime.combine(today - (days - 1) * DAY, datetime.min.time(), TZ)
        start = min(start, midnight.astimezone(timezone.utc)) if marker.exists() else midnight.astimezone(timezone.utc)
    rotate(api.folder, today)
    while start < end:
        stop = min(end, start + timedelta(hours=12))
        energy(api, start, stop, today)
        with atomic(marker) as out:
            out.write(stop.isoformat())
        start = stop
    overview(api, now)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--data-dir", type=Path, default=Path("/home/pi/gPlug/data"))
    parser.add_argument("--env-file", type=Path, default=Path("~/.config/cottens/solar.env"))
    parser.add_argument("--authorize", action="store_true", help="Autorisation initiale OAuth V2")
    parser.add_argument("--once", action="store_true", help="Un seul cycle")
    parser.add_argument("--days", type=int, default=None, help="Jours initiaux, aujourd’hui inclus (1 à 365)")
    args = parser.parse_args()
    if args.days is not None and not 1 <= args.days <= 365:
        parser.error("--days doit être compris entre 1 et 365")
    config = args.env_file.expanduser()
    values = {}
    if config.exists():
        for line in config.read_text(encoding="utf-8").splitlines():
            name, sep, value = line.partition("=")
            if sep:
                values[name.strip()] = value.strip().strip("'\x22")
    values.update(os.environ)
    site = values.get("SOLAREDGE_SITE_ID", "").strip()
    client = values.get("SOLAREDGE_CLIENT_ID", "").strip()
    secret = values.get("SOLAREDGE_CLIENT_SECRET", "").strip()
    if not site.isdigit() or not client or not secret:
        parser.error("V2 : définir SOLAREDGE_SITE_ID, SOLAREDGE_CLIENT_ID et SOLAREDGE_CLIENT_SECRET")
    cache = Path.home() / ".config" / "cottens" / f"tokens-{site}.json"
    cache.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    folder = args.data_dir.expanduser()
    folder.mkdir(parents=True, exist_ok=True)
    api = API(folder, site, client, secret, cache)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    with cache.with_suffix(".lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            parser.error("Une collecte solaire est déjà active dans ce dossier")
        if args.authorize:
            api.exchange(grant_type="authorization_code", code=authorize(client, site))
            logging.info("Autorisation SolarEdge enregistrée")
        if not cache.exists():
            parser.error("Première connexion : ajouter --authorize")
        days = args.days or (0 if (folder / ".solar_v2_sync").exists() else 4)
        while True:
            try:
                collect(api, days)
                days = 0
            except (OSError, HTTPException, ValueError, TypeError, KeyError, RuntimeError, AttributeError) as exc:
                # Ne jamais journaliser l'URL, qui contient la clé.
                logging.error("Échec de collecte (%s)", type(exc).__name__)
                if args.once:
                    return 1
            if args.once:
                return 0
            time.sleep(2700)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        pass

