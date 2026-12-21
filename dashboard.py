#!/usr/bin/env python3
"""Dashboard GPlug — sélecteur de période Jour / Semaine / Mois."""

from flask import Flask, render_template_string, request
from math import isfinite
import argparse
import csv
import os
from datetime import datetime, date, timedelta

app = Flask(__name__)
DATA_DIR = "/home/pi/gPlug/data"

FLOWS = ("soutiree", "injectee")


def file_for_day(day):
    suffix = "" if day == date.today() else "_" + day.isoformat()
    for name in ("energy", "energie"):
        path = os.path.join(DATA_DIR, name + suffix + ".csv")
        if os.path.isfile(path):
            return path
    return None


def number(value):
    try:
        n = float(value)
        return n if isfinite(n) else None
    except (ValueError, TypeError):
        return None


def read_day(day, previous):
    """Attribue chaque écart au quart d'heure du second relevé."""
    quarters = {flow: [None] * 96 for flow in FLOWS}
    last = {}
    counters = {}
    path = file_for_day(day)
    if not path:
        return quarters, last, counters
    try:
        source = open(path, newline="", encoding="utf-8-sig")
    except FileNotFoundError:  # rotation en cours
        return quarters, last, counters

    with source:
        for row in csv.DictReader(source):
            if None in row or None in row.values():
                continue
            try:
                stamp = datetime.fromisoformat(row["timestamp"])
            except (KeyError, ValueError):
                continue
            if stamp.date() != day:
                continue
            last = row
            slot = stamp.hour * 4 + stamp.minute // 15
            for flow in FLOWS:
                prefix = f"energy_{flow}_"
                total = number(row.get(prefix + "totale_kwh"))
                hp = number(row.get(prefix + "hp_kwh"))
                hc = number(row.get(prefix + "hc_kwh"))
                # Le logger peut sommer un seul tarif si l'autre manque.
                if total is None or total < 0 or ((hp is None) != (hc is None)):
                    continue
                before = counters.get(flow, previous.get(flow))
                counters[flow] = total
                if before is not None and total >= before:
                    bins = quarters[flow]
                    bins[slot] = (bins[slot] or 0) + total - before
    return quarters, last, counters


def dashboard(days):
    today = date.today()
    start = today - timedelta(days=days - 1)
    _, _, previous = read_day(start - timedelta(days=1), {})
    labels = []
    series = {flow: [] for flow in FLOWS}
    for i in range(days):
        day = start + timedelta(days=i)
        quarters, last, previous = read_day(day, previous)
        labels.append(day.strftime("%d/%m"))
        for flow, bins in quarters.items():
            valid = [v for v in bins if v is not None]
            series[flow].append(round(sum(valid), 3) if valid else None)

    power = number(last.get("power_w"))
    if power:
        power = -abs(power)
    cards = [
        ("Puissance soutirée", power, "W", "pow"),
        ("Puissance injectée", number(last.get("power_injected_w")), "W", "volt"),
        ("Soutirage du jour", series["soutiree"][-1], "kWh", "day"),
        ("Injection du jour", series["injectee"][-1], "kWh", "curr"),
        ("Tension moyenne", number(last.get("voltage_v")), "V", ""),
        ("Courant moyen", number(last.get("current_a")), "A", ""),
    ]
    for flow, label in zip(FLOWS, ("Soutirage", "Injection")):
        for key, tariff in (("totale", "total"), ("hp", "HT"), ("hc", "BT")):
            value = number(last.get(f"energy_{flow}_{key}_kwh"))
            cards.append((f"{label} · index {tariff}", value, "kWh", ""))

    if days == 1:
        labels = [f"{h:02d}:{m:02d}" for h in range(24) for m in (0, 15, 30, 45)]
        series = {flow: [round(v, 3) if v is not None else None for v in bins]
                  for flow, bins in quarters.items()}
    return labels, series, cards, last.get("timestamp", "")[11:19] or "—"


@app.template_filter("swiss")
def swiss(value):
    if value is None:
        return "—"
    return f"{value:,.3f}".rstrip("0").rstrip(".").replace(",", "'")


HTML = """<!doctype html><html lang="fr"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
{% if period == 'day' %}<meta http-equiv="refresh" content="30">{% endif %}
<script src="https://cdn.jsdelivr.net/npm/chart.js@4"></script>
<style>
:root{--bg:#111318;--card:#1c1f26;--txt:#e6e9ef;--mut:#8b93a1;--acc:#4f8cff;--acc2:#9b6cff;}
*{box-sizing:border-box;margin:0;padding:0;font-family:'Segoe UI',sans-serif}
body{background:var(--bg);color:var(--txt);padding:18px}
h1{font-size:18px;font-weight:600;margin-bottom:14px}
.tabs{display:flex;gap:6px;margin-bottom:16px}
.tabs a{padding:7px 16px;border-radius:20px;text-decoration:none;color:var(--mut);
  background:var(--card);font-size:14px}
.tabs a.on{background:var(--acc);color:#fff}
.grid{display:grid;gap:14px;grid-template-columns:repeat(auto-fit,minmax(170px,1fr))}
.card{background:var(--card);border-radius:14px;padding:18px;box-shadow:0 2px 8px rgba(0,0,0,.4)}
.card .label{color:var(--mut);font-size:13px;margin-bottom:6px}
.card .val{font-size:clamp(18px,2vw,26px);overflow-wrap:anywhere;font-weight:700}
.card .unit{font-size:14px;color:var(--mut);margin-left:4px}
.tile-pow{background:linear-gradient(135deg,#3b6fd4,#4f8cff)}
.tile-day{background:linear-gradient(135deg,#7a4fd4,#9b6cff)}
.tile-volt{background:linear-gradient(135deg,#2d8f6f,#3bb98f)}
.tile-curr{background:linear-gradient(135deg,#c47a2d,#e0953b)}
.tile-pow .label,.tile-day .label,.tile-volt .label,.tile-curr .label{color:rgba(255,255,255,.8)}
.tile-pow .unit,.tile-day .unit,.tile-volt .unit,.tile-curr .unit{color:#fafafa}
.chart-card{grid-column:1/-1}
canvas{max-height:300px}
.foot{color:var(--mut);font-size:12px;margin-top:12px}
</style></head><body>
<h1>Cottens &middot; <span id="now"></span></h1>

<div class="tabs">
  <a href="?period=day"   class="{{'on' if period=='day' else ''}}">Jour</a>
  <a href="?period=week"  class="{{'on' if period=='week' else ''}}">Semaine</a>
  <a href="?period=month" class="{{'on' if period=='month' else ''}}">Mois</a>
</div>

<div class="grid">
  {% for label, value, unit, color in cards %}
  <div class="card tile-{{color}}"><div class="label">{{label}}</div>
    <div class="val">{{value|swiss}}<span class="unit">{{unit}}</span></div></div>
  {% endfor %}
</div>

<div class="grid" style="margin-top:14px">
  <div class="card chart-card"><div class="label">{{title}}</div>
    <canvas id="bar"></canvas></div>
</div>

<div class="foot">MAJ auto 30 s (vue jour) &middot; dernière mesure {{time}}</div>

<script>
const labels = {{chart_labels|tojson}};
const values = {{chart_values|tojson}};
document.getElementById('now').textContent = new Date().toLocaleDateString('fr-CH');
const formatNumber = n => n.toLocaleString('en-US', {maximumFractionDigits: 3}).replaceAll(",", "'");
new Chart(document.getElementById('bar'),{
  type:'bar',
  data:{labels:labels,
    datasets:[{label:'Soutirage',data:values.soutiree,backgroundColor:'#4f8cff',borderRadius:4},
              {label:'Injection',data:values.injectee,backgroundColor:'#3bb98f',borderRadius:4}]},
  options:{plugins:{tooltip:{callbacks:{label:c=>c.dataset.label+' · '+formatNumber(c.parsed.y)+' kWh'}},legend:{labels:{color:'#e6e9ef'}}},
    scales:{y:{grid:{color:'#2a2e37'},ticks:{callback:formatNumber,color:'#8b93a1'}},
            x:{grid:{display:false},ticks:{color:'#8b93a1'}}}}
});
</script></body></html>"""


@app.route("/")
def index():
    # --- Préparation des données selon la période choisie ---
    period = request.args.get("period", "day")
    days = {"week": 7, "month": 30}.get(period, 1)
    chart_labels, chart_values, cards, time = dashboard(days)
    title = "Énergie par quart d’heure (kWh)" if days == 1 else f"Énergie par jour — {days} jours (kWh)"
    return render_template_string(
        HTML, cards=cards, time=time, period=period,
        chart_labels=chart_labels, chart_values=chart_values, title=title)
        

if __name__ == "__main__":
    parser = argparse.ArgumentParser(formatter_class=argparse.ArgumentDefaultsHelpFormatter)
    parser.add_argument("--data-dir", default=DATA_DIR, help="Dossier des fichiers CSV")
    parser.add_argument("--port", type=int, default=5000, help="Port HTTP")
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("Le port doit être compris entre 1 et 65535.")
    DATA_DIR = os.path.expanduser(args.data_dir)
    app.run(host="0.0.0.0", port=args.port)
