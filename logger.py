#!/usr/bin/env python3
"""Abonné MQTT → log CSV avec rotation quotidienne (Tasmota EB7D9F, smartmeter)."""

import paho.mqtt.client as mqtt
import csv
import os
import json
from datetime import datetime, date

BROKER = "broker.emqx.io"
TOPIC = "tele/tasmota_EB7D9F/SENSOR"
DATA_DIR = "/home/pi/gPlug/data"
CSV_FILE = os.path.join(DATA_DIR, "energy.csv")
CSV_HEADER = [
    "timestamp",
    "power_w", "power_injected_w", "voltage_v", "current_a",
    "energy_soutiree_hp_kwh", "energy_soutiree_hc_kwh", "energy_soutiree_totale_kwh",
    "energy_injectee_hp_kwh", "energy_injectee_hc_kwh", "energy_injectee_totale_kwh",
]
RETENTION_DAYS = 365

_today = date.today()


def write_header(path):
    with open(path, "w", newline="") as f:
        csv.writer(f).writerow(CSV_HEADER)


def rotate():
    global _today
    yesterday = _today
    _today = date.today()
    if _today == yesterday:
        return
    if os.path.exists(CSV_FILE) and os.path.getsize(CSV_FILE) > 0:
        archive = os.path.join(DATA_DIR, f"energy_{yesterday.isoformat()}.csv")
        os.replace(CSV_FILE, archive)
    write_header(CSV_FILE)
    cleanup()


def cleanup():
    if RETENTION_DAYS <= 0:
        return
    cutoff = date.today().toordinal() - RETENTION_DAYS
    for name in os.listdir(DATA_DIR):
        if not (name.startswith("energy_") and name.endswith(".csv")):
            continue
        try:
            d = datetime.strptime(name[7:-4], "%Y-%m-%d").date()
        except ValueError:
            continue
        if d.toordinal() < cutoff:
            os.remove(os.path.join(DATA_DIR, name))


def _sum_fields(z, keys):
    """Somme des champs numériques ; chaîne vide si aucun champ valide."""
    vals = [z[k] for k in keys if isinstance(z.get(k), (int, float))]
    return round(sum(vals), 3) if vals else ""


def _mean_fields(z, keys, ndigits):
    """Moyenne des champs numériques ; chaîne vide si aucun champ valide."""
    vals = [z[k] for k in keys if isinstance(z.get(k), (int, float))]
    return round(sum(vals) / len(vals), ndigits) if vals else ""


def on_connect(client, userdata, flags, reason_code, properties=None):
    client.subscribe(TOPIC)


def on_message(client, userdata, msg):
    try:
        rotate()
        data = json.loads(msg.payload.decode())
        z = data.get("z", {})
        if "TS" not in z:
            return  # message sans télémétrie exploitable → ignoré
        row = [
            datetime.now().isoformat(timespec="seconds"),
            z.get("Pi", ""),                                   # puissance active soutirée
            z.get("Po", ""),                                   # puissance active injectée
            _mean_fields(z, ("U1", "U2", "U3"), 1),            # tension moyenne triphasée
            _mean_fields(z, ("I1", "I2", "I3"), 2),            # courant moyen triphasé
            z.get("B1", ""),                                   # soutiré haut tarif
            z.get("B2", ""),                                   # soutiré bas tarif
            _sum_fields(z, ("B1", "B2")),                      # soutiré total
            z.get("E1", ""),                                   # injecté haut tarif
            z.get("E2", ""),                                   # injecté bas tarif
            _sum_fields(z, ("E1", "E2")),                      # injecté total
        ]
        with open(CSV_FILE, "a", newline="") as f:
            csv.writer(f).writerow(row)
    except Exception as e:
        print(f"Erreur: {e}")


def main():
    os.makedirs(DATA_DIR, exist_ok=True)
    if not os.path.exists(CSV_FILE):
        write_header(CSV_FILE)

    client = mqtt.Client(callback_api_version=mqtt.CallbackAPIVersion.VERSION2)
    client.on_connect = on_connect
    client.on_message = on_message
    client.connect(BROKER, 1883, 60)
    client.loop_forever()


if __name__ == "__main__":
    main()
