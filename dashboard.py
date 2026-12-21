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


def solar_day(day):
    """Les CSV SolarEdge indiquent le début du quart en heure suisse."""
    bins = [None] * 96
    name = "solar.csv" if day == date.today() else f"solar_{day}.csv"
    try:
        with open(os.path.join(DATA_DIR, name), newline="", encoding="utf-8-sig") as source:
            for row in csv.DictReader(source):
                try:
                    stamp = datetime.fromisoformat(row["timestamp"])
                except (KeyError, TypeError, ValueError):
                    continue
                wh = number(row.get("energy_wh"))
                if stamp.date() == day and stamp.minute % 15 == 0 and wh is not None and wh >= 0:
                    bins[stamp.hour * 4 + stamp.minute // 15] = wh / 1000
    except FileNotFoundError:
        pass
    return bins


def measured_sum(values):
    valid = [v for v in values if v is not None]
    return round(sum(valid), 6) if valid else None


def dashboard(days, end):
    start = end - timedelta(days=days - 1)
    _, _, previous = read_day(start - timedelta(days=1), {})
    labels = []
    series = {flow: [] for flow in FLOWS}
    production, consumption, shared, own = [], [], [], []
    latest_flow = dict(solar=None, home=None, draw=None, export=None, label=None)
    for i in range(days):
        day = start + timedelta(days=i)
        quarters, last, previous = read_day(day, previous)
        pv = solar_day(day)
        home = [None] * 96
        for slot, generated in enumerate(pv):
            if generated is None:
                continue
            draw, export = (quarters[key][slot] for key in FLOWS)
            stamp = datetime.combine(day, datetime.min.time()) + timedelta(minutes=15 * slot)
            latest_flow.update(solar=generated * 4000, home=None, draw=None, export=None,
                        label=stamp.strftime("%d/%m · %H:%M") + "–" +
                        (stamp + timedelta(minutes=15)).strftime("%H:%M"))
            if draw is None or export is None:
                continue
            latest_flow.update(draw=-round(draw * 4000, 3), export=export * 4000)
            used = round(generated - export, 6)
            if used < 0:  # Décalage de mesure incompatible avec un site sans batterie.
                continue
            home[slot] = round(used + draw, 6)
            latest_flow["home"] = home[slot] * 4000
            shared.append(generated)
            own.append(used)
        production.extend(pv)
        consumption.extend(home)
        labels.append(day.strftime("%d/%m"))
        for flow, bins in quarters.items():
            valid = [v for v in bins if v is not None]
            series[flow].append(round(sum(valid), 3) if valid else None)

    power = number(last.get("power_w"))
    if power:
        power = -abs(power)
    totals = []
    for values in series.values():
        valid = [v for v in values if v is not None]
        totals.append(round(sum(valid), 3) if valid else None)
    cards = [
        ("Puissance soutirée", power, "W", "pow"),
        ("Puissance injectée", number(last.get("power_injected_w")), "W", "volt"),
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
    series["solar"] = production if days == 1 else [
        measured_sum(production[i:i+96]) for i in range(0, len(production), 96)]
    series["home"] = consumption if days == 1 else [
        measured_sum(consumption[i:i+96]) for i in range(0, len(consumption), 96)]
    used = measured_sum(own)
    solar = dict(flow=latest_flow, production=measured_sum(production), home=measured_sum(consumption),
                 available=sum(v is not None for v in production), matched=len(shared), used=used,
                 self_rate=round(100 * sum(own) / sum(shared), 1) if sum(shared) else None,
                 autonomy=round(100 * sum(own) / sum(v for v in consumption if v is not None), 1)
                 if measured_sum(consumption) else None)
    return labels, series, cards, totals, solar, last.get("timestamp", "")[11:19] or "—"


@app.template_filter("swiss")
def swiss(value):
    if value is None:
        return "—"
    return f"{value:,.3f}".rstrip("0").rstrip(".").replace(",", "'")



MONTHS = "janvier février mars avril mai juin juillet août septembre octobre novembre décembre".split()


def short_date(day):
    return f"{day.day} {MONTHS[day.month - 1]}"


@app.route("/")
def index():
    today = date.today()
    period = request.args.get("period", "day")
    days = {"day": 1, "week": 7, "month": 30}.get(period)
    if not days:
        period, days = "day", 1
    try:
        end = min(today, date.fromisoformat(request.args.get("end", "")))
        start = end - timedelta(days=days - 1)
        earlier = end - timedelta(days=days)
    except (ValueError, OverflowError):
        end = today
        earlier = end - timedelta(days=days)
        start = earlier + timedelta(days=1)
    if days == 1:
        caption = {0: "Aujourd’hui", 1: "Hier"}.get((today - end).days, short_date(end))
    else:
        caption = f"{short_date(start)} – {short_date(end)}"
    labels, series, cards, totals, solar, time = dashboard(days, end)
    shares = [None, None]
    if None not in totals and sum(totals):
        shares = [100 * v / sum(totals) for v in totals]
    return render_template_string(
        HTML, period=period, caption=caption, earlier=earlier,
        later=min(today, end + timedelta(days=days)), live=end == today,
        labels=labels, series=series, cards=cards, totals=totals, shares=shares, solar=solar, time=time)


HTML = """<!doctype html>
<html lang="fr"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Énergie · Cottens</title>
<style>
*{box-sizing:border-box}
body{margin:0;background:#f4f6f8;color:#202c38;font:15px system-ui,sans-serif;--blue:#087dc0;--green:#008967}
header,nav,.row,h2{display:flex;align-items:center;gap:10px}
header{background:#039ddd;color:white;min-height:56px;padding:9px 18px;flex-wrap:wrap}
strong{font-size:19px;font-weight:550;margin-right:auto}
a,button{color:inherit;text-decoration:none;background:none;border:none;cursor:pointer;font:inherit}
nav{gap:0;border:1px solid white;border-radius:4px;overflow:hidden}
nav a{padding:7px 14px;font-size:13px;border-left:1px solid #ffffff80}
nav a:first-child{border:none}
nav a.active,nav a:hover{background:white;color:#006699}
.arrow{font-size:26px;padding:0 6px;line-height:1}
span.arrow{opacity:.4}
main{display:grid;grid-template-columns:minmax(0,2fr) minmax(310px,1fr);gap:12px;margin:12px auto;max-width:1540px;padding:0 12px}
section{min-height:100px;min-width:0;display:flex;flex-direction:column;gap:12px}
article{background:white;border-radius:5px;padding:16px;box-shadow:0 1px 3px #10253b36;min-width:0}
h2{font-weight:500;font-size:19px;margin:0 0 14px}
.grip{margin-left:auto;color:#798794;cursor:grab;touch-action:none;font-size:21px}
.moving{opacity:.45}
.row{justify-content:space-between;flex-wrap:wrap}
small,footer{font-size:13px;color:#566978}
.blue{color:var(--blue)}.green{color:var(--green)}
.plot{height:clamp(210px,29vh,360px);position:relative;margin-top:12px}
.plot svg{width:100%;height:100%;display:block}
output{position:absolute;pointer-events:none;background:#193549;color:white;border-radius:5px;padding:9px;font-size:12px;white-space:pre-line;top:0}
.flow{position:relative;height:224px;max-width:340px;margin:auto}
.node{position:absolute;text-align:center;font-size:13px;font-weight:500}
.node b{display:grid;place-content:center;width:96px;height:96px;border:3px solid;border-radius:50%;background:white;margin-bottom:4px}
.node svg{width:28px;height:28px;stroke:currentColor;stroke-width:1.7;fill:none;margin:auto}
.sun{top:0;left:50%;transform:translateX(-50%);color:#ad6300}
.home{right:0;bottom:0;color:#596777}.grid{left:0;bottom:0}
.meters{display:flex;justify-content:space-around;text-align:center;gap:8px;margin:16px 0}
.dial{width:100%;max-width:180px}
.dial div{background:conic-gradient(from 270deg,currentColor var(--arc),#e9eef2 0);aspect-ratio:2;position:relative;border-radius:200px 200px 0 0}
.dial b{position:absolute;inset:25% 12% 0;background:white;border-radius:200px 200px 0 0;display:flex;align-items:end;justify-content:center;font-size:17px}
table{border-collapse:collapse;width:100%;font-size:14px;font-variant-numeric:tabular-nums}
td,th{padding:8px 0;text-align:right;border-top:1px solid #e6edf1;font-weight:450}
td:first-child,th:first-child{text-align:left}
footer{text-align:center;padding:10px}
@media(max-width:800px){main{grid-template-columns:1fr}header{justify-content:center}strong{width:100%;text-align:center}article{padding:12px}}
</style>
<header><strong>ϟ &nbsp; Énergie · Cottens</strong>
<div class="row"><a class="arrow" aria-label="Période précédente" href="?period={{period}}&amp;end={{earlier}}">‹</a>
{{caption}}
{% if live %}<span class="arrow">›</span>{% else %}<a class="arrow" aria-label="Période suivante" href="?period={{period}}&amp;end={{later}}">›</a>{% endif %}</div>
<nav>{% for key,name in [('day','Jours'),('week','Semaines'),('month','Mois')] %}
<a class="{{'active' if period==key}}" href="?period={{key}}">{{name}}</a>{% endfor %}</nav>
<button id="reset" title="Réinitialiser la disposition" aria-label="Réinitialiser la disposition">↺</button></header>
<main><section>
{% for key,title in [('energy','Échanges avec le réseau'),('balance','Bilan cumulé du réseau')] %}
<article id="{{key}}"><h2>{{title}}</h2>
<div class="row"><small>kWh · {{'15 minutes' if period=='day' else 'par jour'}}</small>
{% if key=='energy' %}<small><span class="blue">● Soutirage</span> &nbsp; <span class="green">● Injection</span></small>
{% else %}<small>Soutirage moins injection</small>{% endif %}</div>
<div class="plot"></div></article>
{% endfor %}
<article id="solar"><h2>Production solaire</h2><div class="row"><small>kWh · mesures disponibles</small>
<small><span style="color:#aa6200">● Solaire</span> &nbsp; <span class="blue">● Maison</span></small></div>
<div class="plot"></div>
<small>{{solar.available}} quarts solaires · {{solar.matched}} exploitables avec le réseau. Les lacunes sont exclues des cumuls.</small></article>
</section><section>
<article id="flows"><h2>Flux d’énergie</h2>
<div class="flow">
<svg width="100%" height="100%" viewBox="0 0 300 224" preserveAspectRatio="none">
<path d="M150 120 V152 Q150 158 160 158 H245" stroke="#e39825" stroke-dasharray="5 4" fill="none"/>
<path d="M60 166 H240" stroke="#087dc0" stroke-width="2"/>
<path d="M240 181 H60" stroke="#008967" stroke-width="2"/>
<path d="M156 161l8 5-8 5" fill="#087dc0"/><path d="M144 176l-8 5 8 5" fill="#008967"/></svg>
<div class="node sun"><b><svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="5"/><path d="M12 1v4m0 14v4M1 12h4m14 0h4M4 4l3 3m10 10 3 3M4 20l3-3M17 7l3-3"/></svg>{{solar.flow.solar|swiss}} W</b>Solaire</div>
<div class="node grid blue"><b><svg viewBox="0 0 24 24"><path d="M5 23 12 1l7 22M3 8h18M1 13h22M6 21l11-8M18 21 7 13"/></svg>
{{(solar.flow.draw if solar.flow.label else cards[0][1])|swiss}} W<span class="green">{{(solar.flow.export if solar.flow.label else cards[1][1])|swiss}} W</span></b>Réseau</div>
<div class="node home"><b><svg viewBox="0 0 24 24"><path d="M1 12 12 2l11 10M5 9v12h14V9M10 21v-7h4v7"/></svg>{{solar.flow.home|swiss}} W</b>Maison</div></div>
<small>{% if solar.flow.label %}Moyennes · {{solar.flow.label}}{% else %}Dernière mesure réseau · {{time}}{% endif %}</small></article>
<article id="totals"><h2>Cumuls de la période</h2>
<div class="meters">{% for name in ['Soutirage','Injection'] %}
<div class="dial {{'blue' if loop.first else 'green'}}"><div style="--arc:{{(shares[loop.index0] or 0)*1.8}}deg">
<b>{{'%.1f'|format(shares[loop.index0]) ~ ' %' if shares[loop.index0]!=none else '—'}}</b></div>
<p>{{name}}</p><strong>{{totals[loop.index0]|swiss}}</strong> kWh</div>{% endfor %}</div>
<small>Part de chaque sens dans les échanges mesurés</small></article>
<article id="indexes"><h2>Index du compteur</h2>
<table><tr><th>kWh</th><th>Soutirage</th><th>Injection</th></tr>
{% for label in ['Total','HT','BT'] %}<tr><td>{{label}}</td><td>{{cards[4+loop.index0][1]|swiss}}</td><td>{{cards[7+loop.index0][1]|swiss}}</td></tr>{% endfor %}</table>
</article>
<article id="pvstats"><h2>Bilan solaire</h2>
<table>{% for name,value,unit in [('Production mesurée',solar.production,'kWh'),('Maison',solar.home,'kWh'),('Autoconsommée',solar.used,'kWh'),('Autoconsommation',solar.self_rate,'%'),('Autonomie',solar.autonomy,'%')] %}
<tr><td>{{name}}</td><td>{{value|swiss}} {{unit}}</td></tr>{% endfor %}</table>
<small>Maison et ratios estimés sur {{solar.matched}} quarts communs valides.</small></article>
<article id="electric"><h2>Mesures du réseau</h2><small>Dernière mesure · {{time}}</small>
{% for name,value,unit,color in cards[:4] %}<div class="row" style="padding:5px 0">{{name}}<b>{{value|swiss}} {{unit}}</b></div>{% endfor %}</article>
</section></main>
<footer>Déplacez les blocs avec ⠿ · Disposition enregistrée sur cet appareil</footer>
<script>
const labels={{labels|tojson}}, data={{series|tojson}};
const fmt=n=>n==null?'—':n.toLocaleString('en-US',{maximumFractionDigits:3}).replaceAll(",", "'");
let sum=0;
const net=data.soutiree.map((v,i)=>{
  if(v==null || data.injectee[i]==null) return null;
  sum+=v-data.injectee[i];
  return Math.round(sum*1000)/1000;
});
function draw(plot){
  const bars=plot.parentNode.id==='energy';
  const solar=plot.parentNode.id==='solar';
  const values=(solar?[...data.solar,...data.home]:bars?[...data.soutiree,...data.injectee.map(v=>v==null?null:-v)]:net).filter(v=>v!=null);
  if(!values.length){plot.textContent='Aucune mesure pour cette période';return}
  const w=plot.clientWidth,h=plot.clientHeight, left=58;
  const step=(w-left-8)/labels.length;
  const max=Math.max(0,...values),min=Math.min(0,...values);
  const tick=Math.max(.001,Math.ceil((max-min)*200)/1000);
  const top=Math.max(1,Math.ceil(max/tick)),bottom=Math.floor(min/tick);
  const y=v=>14+(top-v/tick)*(h-44)/(top-bottom);
  const x=i=>left+(i+.5)*step;
  let svg='<svg font-size="11" fill="#566978">';
  for(let k=bottom;k<=top;k++){
    svg+='<path d="M'+left+' '+y(k*tick)+' H'+(w-5)+'" stroke="'+(k?'#e1e8ed':'#8297aa')+'"/>';
    svg+='<text text-anchor="end" x="'+(left-6)+'" y="'+(y(k*tick)+4)+'">'+fmt(k*tick)+'</text>';
  }
  const stride=labels.length===96?(w<440?16:8):Math.ceil(49/step);
  let line='';
  labels.forEach((label,i)=>{
    if(i%stride===0 && x(i)<w-16)svg+='<text text-anchor="middle" x="'+x(i)+'" y="'+(h-7)+'">'+label+'</text>';
    if(solar){
      [data.solar[i],data.home[i]].forEach((v,j)=>{
        if(v==null)return;
        const barHeight=Math.max(1,y(0)-y(v));
        svg+='<rect x="'+(x(i)+(j-1)*step*.42)+'" y="'+(y(0)-barHeight)+'" width="'+step*.41+'" height="'+barHeight+'" fill="'+(j?'#087dc0':'#ee970e')+'"/>';
      });
    }else if(bars){
      [data.soutiree[i],-data.injectee[i]].forEach((v,j)=>{
        if(v)svg+='<rect x="'+(x(i)-step*.4)+'" y="'+Math.min(y(0),y(v))+'" width="'+step*.8+'" height="'+Math.abs(y(v)-y(0))+'" fill="'+(j?'#10a47f':'#239dda')+'"/>';
      });
    }else if(net[i]!=null){
      line+=(net[i-1]==null?'M':'L')+x(i)+' '+y(net[i]);
      svg+='<circle cx="'+x(i)+'" cy="'+y(net[i])+'" r="2" fill="#6958bf"/>';
    }
  });
  plot.innerHTML=svg+'<path d="'+line+'" stroke="#6958bf" stroke-width="2" fill="none"/></svg><output hidden></output>';
  const tip=plot.querySelector('output');
  plot.onpointermove=e=>{
    const i=Math.floor((e.clientX-plot.getBoundingClientRect().left-left)/step);
    tip.hidden=i<0||i>=labels.length;
    if(tip.hidden)return;
    tip.textContent=labels[i]+(solar?' · Solaire '+fmt(data.solar[i])+' kWh\\nMaison '+fmt(data.home[i]):bars?' · Soutirage '+fmt(data.soutiree[i])+' kWh\\nInjection '+fmt(data.injectee[i]):' · Bilan '+fmt(net[i]))+' kWh';
    tip.style.left=Math.max(0,Math.min(w-tip.offsetWidth,x(i)))+'px';
  };
  plot.onpointerleave=()=>tip.hidden=true;
}
const columns=[...document.querySelectorAll('section')];
const key='cottens.layout.v1';
try{
  JSON.parse(localStorage.getItem(key)||'[]').forEach((ids,i)=>ids.forEach(id=>{
    const block=document.getElementById(id);
    if(block?.matches('article'))columns[i].append(block);
  }));
}catch{}
function save(){
  try{localStorage.setItem(key,JSON.stringify(columns.map(c=>[...c.children].map(a=>a.id))))}catch{}
}
document.querySelector('#reset').onclick=()=>{localStorage.removeItem(key);location.reload()};
let dragging=false;
document.querySelectorAll('article').forEach(block=>{
  const handle=document.createElement('button');
  handle.className='grip';
  handle.textContent='⠿';
  handle.title='Déplacer le bloc · touches fléchées';
  block.querySelector('h2').append(handle);
  handle.onkeydown=e=>{
    if(!e.key.startsWith('Arrow'))return;
    e.preventDefault();
    if(e.key==='ArrowUp')block.previousElementSibling?.before(block);
    if(e.key==='ArrowDown')block.nextElementSibling?.after(block);
    if(e.key==='ArrowLeft')columns[0].append(block);
    if(e.key==='ArrowRight')columns[1].append(block);
    handle.focus();save();
  };
  handle.onpointerdown=e=>{
    if(e.button!==0)return;
    e.preventDefault();
    dragging=true;
    block.classList.add('moving');
    const move=event=>{
      const {clientX:x,clientY:y}=event;
      const col=document.elementFromPoint(x,y)?.closest('section');
      if(!col)return;
      const after=[...col.children].find(a=>{
        const r=a.getBoundingClientRect();
        return a!==block && y<r.top+r.height/2;
      });
      col.insertBefore(block,after||null);
    };
    const stop=()=>{
      dragging=false;block.classList.remove('moving');save();
      window.removeEventListener('pointermove',move);
      window.removeEventListener('pointerup',stop);
      window.removeEventListener('pointercancel',stop);
    };
    window.addEventListener('pointermove',move);
    window.addEventListener('pointerup',stop);
    window.addEventListener('pointercancel',stop);
  };
});
const observer=new ResizeObserver(entries=>entries.forEach(e=>draw(e.target)));
document.querySelectorAll('.plot').forEach(p=>observer.observe(p));
{% if live %}setInterval(()=>{if(!dragging)location.reload()},30000);{% endif %}
</script></html>"""


if __name__ == "__main__":
    parser = argparse.ArgumentParser(formatter_class=argparse.ArgumentDefaultsHelpFormatter)
    parser.add_argument("--data-dir", default=DATA_DIR, help="Dossier des fichiers CSV")
    parser.add_argument("--port", type=int, default=5000, help="Port HTTP")
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("Le port doit être compris entre 1 et 65535.")
    DATA_DIR = os.path.expanduser(args.data_dir)
    app.run(host="0.0.0.0", port=args.port)
