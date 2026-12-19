#!/usr/bin/env python3
"""Dashboard GPlug — sélecteur de période Jour / Semaine / Mois."""

from flask import Flask, render_template_string, request
import csv
import os
from datetime import datetime, date, timedelta

app = Flask(__name__)
DATA_DIR = "/home/pi/gPlug/data"
CSV_FILE = os.path.join(DATA_DIR, "energy.csv")


def file_for_day(d):
    """Retourne le chemin du fichier correspondant à une date."""
    if d == date.today():
        return CSV_FILE
    return os.path.join(DATA_DIR, f"energy_{d.isoformat()}.csv")


def read_hourly(path):
    """Agrège la conso horaire (24 valeurs kWh) d'un fichier."""
    hourly = [0.0] * 24
    last = {"power": 0, "voltage": 0, "current": 0, "today": 0, "total": 0, "time": "-"}
    if not os.path.exists(path):
        return hourly, last
    prev_today, prev_hour = None, None
    with open(path) as f:
        for r in csv.DictReader(f):
            try:
                h = int(r["timestamp"][11:13])
                today = float(r["energy_today_kwh"] or 0)
            except (ValueError, KeyError):
                continue
            if prev_today is not None and h == prev_hour:
                d = today - prev_today
                if d > 0:
                    hourly[h] += d
            prev_today, prev_hour = today, h
            last = {
                "power": r["power_w"], "voltage": r["voltage_v"],
                "current": r["current_a"], "today": r["energy_today_kwh"],
                "total": r["energy_total_kwh"], "time": r["timestamp"][11:19],
            }
    return [round(x, 3) for x in hourly], last


def read_daily(n_days):
    """Agrège la conso journalière sur les n derniers jours (kWh/jour)."""
    labels, values = [], []
    for i in range(n_days - 1, -1, -1):
        d = date.today() - timedelta(days=i)
        path = file_for_day(d)
        total = 0.0
        if os.path.exists(path):
            with open(path) as f:
                rows = list(csv.DictReader(f))
                if rows:
                    try:
                        total = float(rows[-1]["energy_today_kwh"] or 0)
                    except (ValueError, KeyError):
                        total = 0.0
        labels.append(d.strftime("%d/%m"))
        values.append(round(total, 3))
    return labels, values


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
.card .val{font-size:28px;font-weight:700}
.card .unit{font-size:14px;color:var(--mut);margin-left:4px}
.tile-pow{background:linear-gradient(135deg,#3b6fd4,#4f8cff)}
.tile-day{background:linear-gradient(135deg,#7a4fd4,#9b6cff)}
.tile-volt{background:linear-gradient(135deg,#2d8f6f,#3bb98f)}
.tile-curr{background:linear-gradient(135deg,#c47a2d,#e0953b)}
.tile-pow .label,.tile-day .label,.tile-volt .label,.tile-curr .label{color:rgba(255,255,255,.8)}
.chart-card{grid-column:1/-1}
canvas{max-height:300px}
.foot{color:var(--mut);font-size:12px;margin-top:12px}
</style></head><body>
<h1>GPlug &middot; <span id="now"></span></h1>

<div class="tabs">
  <a href="?period=day"   class="{{'on' if period=='day' else ''}}">Jour</a>
  <a href="?period=week"  class="{{'on' if period=='week' else ''}}">Semaine</a>
  <a href="?period=month" class="{{'on' if period=='month' else ''}}">Mois</a>
</div>

<div class="grid">
  <div class="card tile-pow"><div class="label">Puissance</div>
    <div class="val">{{last.power}}<span class="unit">W</span></div></div>
  <div class="card tile-day"><div class="label">Aujourd'hui</div>
    <div class="val">{{last.today}}<span class="unit">kWh</span></div></div>
  <div class="card tile-volt"><div class="label">Tension</div>
    <div class="val">{{last.voltage}}<span class="unit">V</span></div></div>
  <div class="card tile-curr"><div class="label">Courant</div>
    <div class="val">{{last.current}}<span class="unit">A</span></div></div>
  <div class="card"><div class="label">Total cumulé</div>
    <div class="val">{{last.total}}<span class="unit">kWh</span></div></div>
</div>

<div class="grid" style="margin-top:14px">
  <div class="card chart-card"><div class="label">{{title}}</div>
    <canvas id="bar"></canvas></div>
</div>

<div class="foot">MAJ auto 30 s (vue jour) &middot; dernière mesure {{last.time}}</div>

<script>
const labels = {{chart_labels|tojson}};
const values = {{chart_values|tojson}};
document.getElementById('now').textContent = new Date().toLocaleDateString('fr-CH');
new Chart(document.getElementById('bar'),{
  type:'bar',
  data:{labels:labels,
    datasets:[{data:values,backgroundColor:'#4f8cff',borderRadius:4}]},
  options:{plugins:{legend:{display:false}},
    scales:{y:{grid:{color:'#2a2e37'},ticks:{color:'#8b93a1'}},
            x:{grid:{display:false},ticks:{color:'#8b93a1'}}}}
});
</script></body></html>"""


@app.route("/")
def index():
    # --- Préparation des données selon la période choisie ---
    period = request.args.get("period", "day")
    hourly, last = read_hourly(CSV_FILE)

    if period == "day":
        chart_labels = [f"{h}h" for h in range(24)]
        chart_values = hourly
        title = "Consommation horaire (kWh)"
    elif period == "week":
        chart_labels, chart_values = read_daily(7)
        title = "Consommation journalière — 7 jours (kWh)"
    else:  # month
        chart_labels, chart_values = read_daily(30)
        title = "Consommation journalière — 30 jours (kWh)"

    return render_template_string(
        HTML, last=last, period=period,
        chart_labels=chart_labels, chart_values=chart_values, title=title)
        

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000)

