#!/usr/bin/env python3
"""Collecte SolarEdge pour Cottens (Python 3.9+, macOS ou Linux).

Définir SOLAREDGE_SITE_ID et SOLAREDGE_API_KEY dans l'environnement ou
dans ~/.config/cottens/solar.env (une affectation NOM=valeur par ligne).
Exemple : python3 logger_solar.py --data-dir ./data --once --days 7

solar.csv et solar_AAAA-MM-JJ.csv : début du quart en heure suisse,
production en Wh et puissance moyenne calculée en W.
solar_overview.json : dernière puissance publiée et cumuls du site.
Lancer une seule instance par site. Le quota local ne voit pas les autres clients.
"""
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
LIMIT = 260  # Réserve de 40 appels sur 300, fenêtre glissante de 24 h.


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
    now = time.time()
    calls = json.loads(path.read_text()) if path.exists() else []
    calls = [t for t in calls if t > now - 86400]
    if len(calls) >= LIMIT:
        logging.warning("Plafond local de %d appels sur 24 h atteint", LIMIT)
        raise RuntimeError("Quota local atteint")
    save(path, calls + [now])  # Même les appels en échec sont comptés.


class API:
    def __init__(self, folder, site, key):
        self.folder, self.site, self.key = folder, site, key

    def get(self, endpoint, **params):
        query = urlencode(dict(params, api_key=self.key))
        conn = HTTPSConnection("monitoringapi.solaredge.com", timeout=30)
        reserve(self.folder / ".solar_calls.json")
        try:
            conn.request("GET", f"/site/{self.site}/{endpoint}?{query}",
                         headers={"Accept": "application/json"})
            response = conn.getresponse()
            if response.status != 200:
                logging.error("SolarEdge %s : HTTP %s", endpoint, response.status)
                if response.status in (401, 403, 404):
                    raise SystemExit("Vérifier la clé et les droits du site SolarEdge.")
                raise RuntimeError("Réponse HTTP invalide")
            return json.load(response)[endpoint]
        finally:
            conn.close()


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


def energy(api, start, end, now):
    result = api.get("energy", timeUnit="QUARTER_OF_AN_HOUR",
                     startDate=start.isoformat(), endDate=end.isoformat())
    if result["unit"] != "Wh" or result["timeUnit"] != "QUARTER_OF_AN_HOUR":
        raise ValueError("Unité ou période inattendue")
    days = {}
    for item in result["values"]:
        stamp = datetime.fromisoformat(item["date"])
        value = item.get("value")
        if value is None or not start <= stamp.date() <= end:
            continue
        if stamp.replace(tzinfo=TZ).timestamp() + 900 > now.timestamp():
            continue  # Ne pas figer une période encore ouverte.
        wh = float(value)
        if not math.isfinite(wh) or wh < 0:
            continue
        days.setdefault(stamp.date(), {})[stamp.isoformat()] = (wh, wh * 4)
    for day, rows in days.items():
        path = api.folder / "solar.csv" if day == now.date() else archive(api.folder, day)
        merge(path, rows)
    logging.info("%s au %s : %d quarts reçus", start, end, sum(map(len, days.values())))


def collect(api, days):
    now = datetime.now(TZ)
    today = now.date()
    last = rotate(api.folder, today)
    overview = api.get("overview")
    snapshot = {
        "timestamp": datetime.fromisoformat(overview["lastUpdateTime"]).isoformat(),
        "fetched_at": now.isoformat(timespec="seconds"),
        "power_w": overview["currentPower"].get("power"),
        "today_wh": overview["lastDayData"].get("energy"),
        "month_wh": overview["lastMonthData"].get("energy"),
        "lifetime_wh": overview["lifeTimeData"].get("energy"),
    }
    save(api.folder / "solar_overview.json", snapshot)
    logging.info("Mesure %s : %s W", snapshot["timestamp"], snapshot["power_w"])
    marker = api.folder / ".solar_sync"
    if marker.exists():
        last = min(last, date.fromisoformat(marker.read_text()))
    start = min(last, today - DAY * (days - 1))
    with atomic(marker) as out:
        out.write(start.isoformat())
    end = today
    while end >= start:
        begin = max(start, end - 6 * DAY)
        energy(api, begin, end, now)
        end = begin - DAY
    with atomic(marker) as out:
        out.write(today.isoformat())


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--data-dir", type=Path, default=Path("/home/pi/gPlug/data"))
    parser.add_argument("--env-file", type=Path, default=Path("~/.config/cottens/solar.env"))
    parser.add_argument("--once", action="store_true", help="Un seul cycle")
    parser.add_argument("--days", type=int, default=4, help="Jours initiaux, aujourd’hui inclus (1 à 365)")
    args = parser.parse_args()
    if not 1 <= args.days <= 365:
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
    key = values.get("SOLAREDGE_API_KEY", "").strip()
    if not site.isdigit() or not key:
        parser.error("Configurer SOLAREDGE_SITE_ID et SOLAREDGE_API_KEY")
    folder = args.data_dir.expanduser()
    folder.mkdir(parents=True, exist_ok=True)
    api = API(folder, site, key)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    with (folder / ".solar.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            parser.error("Une collecte solaire est déjà active dans ce dossier")
        days = args.days
        while True:
            try:
                collect(api, days)
                days = 2  # Relire la veille pour intégrer les corrections tardives.
            except (OSError, HTTPException, ValueError, TypeError, KeyError, RuntimeError, AttributeError) as exc:
                # Ne jamais journaliser l'URL, qui contient la clé.
                logging.error("Échec de collecte (%s)", type(exc).__name__)
                if args.once:
                    return 1
            if args.once:
                return 0
            time.sleep(900)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        pass
