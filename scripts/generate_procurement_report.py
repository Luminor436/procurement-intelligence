#!/usr/bin/env python3
"""Daily immutable reports from repository market data; no invented observations or trained ML."""
import csv, json, math, statistics as st, calendar
from pathlib import Path
from datetime import datetime, date, timedelta, timezone
from zoneinfo import ZoneInfo
DATA=Path(__file__).resolve().parents[1]/"data"
OUT=DATA/"reports"
def dump(path,obj):
    tmp=path.with_suffix(".tmp"); tmp.write_text(json.dumps(obj,ensure_ascii=False,indent=2,allow_nan=False)+"\n");tmp.replace(path)
def read_csv(name,field,today):
    out={}
    with (DATA/name).open(encoding="utf-8-sig",newline="") as f:
        for r in csv.DictReader(f):
            try:
                d=date.fromisoformat(r["date"]); v=float(r[field])
                if d<=today and math.isfinite(v) and v>0: out[d]=v
            except (KeyError,ValueError,TypeError): continue
    return dict(sorted(out.items()))
def read_status(name):
    try:return json.loads((DATA/name).read_text())
    except (OSError,ValueError):return {}
def pct(a,b):return round((a/b-1)*100,2)
def indicator(series):
    if not series:return None
    d,v=list(series.items())[-1]; keys=list(series); target=d-timedelta(days=30)
    older=[x for x in keys if x<=target]
    return {"date":str(d),"value":v,"change_1":pct(v,series[keys[-2]]) if len(keys)>1 else None,
            "change_5":pct(v,series[keys[-6]]) if len(keys)>5 else None,
            "change_30":pct(v,series[older[-1]]) if older and (target-older[-1]).days<=4 else None}
def add_month(d,n):
    y,m=divmod(d.year*12+d.month-1+n,12);m+=1
    return date(y,m,min(d.day,calendar.monthrange(y,m)[1]))
def scenario(series,h,curve=None, anchor=None):
    vals=list(series.values()); v=vals[-1]; n=min(len(vals),60)
    if n<20:return None
    # Equal weight among qualitative ensemble components, chosen up front, not fitted.
    # Trend scaled sublinearly and attenuated to avoid extrapolating a long drift.
    t20=math.log(v/vals[-20]);t60=math.log(v/vals[-n])
    growth=(t20+t60)/2*min(math.sqrt(h/20),2)/2
    candidates=[v,v*math.exp(growth),v+(st.mean(vals[-n:])-v)*min(h/120,0.5)]
    if curve is not None and curve>0:
        candidates.append(v+(curve-v)*min(h/60,1))
    center=round(st.mean(candidates),4)
    vol=st.stdev([math.log(b/a) for a,b in zip(vals[-n:-1],vals[-n+1:])])
    width=vol*math.sqrt(h)*1.5
    return {"central":center,"low":round(center*math.exp(-width),4),"high":round(center*math.exp(width),4),
            "benchmark":v,"direction":"rialzo" if center>v else "ribasso" if center<v else "stabile",
            "momentum20_pct":pct(v,vals[-20]),"momentum60_pct":pct(v,vals[-60]) if len(vals)>=60 else None}
def validation(reports,series,today):
    rows=[]
    for r in reports:
        for forecast in r.get("forecasts",[]):
            target=date.fromisoformat(forecast["target"])
            if target>today:continue
            for key,actual in series.items():
                p=forecast.get(key)
                if not p:continue
                # first observed fixing on/after target, at most seven days; no look-ahead
                ds=[d for d in actual if target<=d<=target+timedelta(days=7)]
                if not ds:continue
                d=min(ds);a=actual[d];value=p["central"];base=p["benchmark"]
                rows.append(dict(issued=r["date"],target=str(target),realized_date=str(d),horizon=forecast["horizon"],metric=key,forecast=value,actual=a,naive=base,error=abs(a-value),naive_error=abs(a-base),ape=abs(a-value)/a*100,naive_ape=abs(a-base)/a*100,direction=(value>base)-(value<base)==(a>base)-(a<base)))
    summary=[]
    for key in series:
        for h in ("1 settimana","1 mese","3 mesi","6 mesi"):
            group=[x for x in rows if x["metric"]==key and x["horizon"]==h]
            if len(group)<5:continue
            summary.append(dict(metric=key,horizon=h,n=len(group),mae=st.mean(x["error"] for x in group),naive_mae=st.mean(x["naive_error"] for x in group),mape=st.mean(x["ape"] for x in group),naive_mape=st.mean(x["naive_ape"] for x in group),direction_accuracy=100*st.mean(x["direction"] for x in group)))
    return {"rows":rows,"summary":summary,"note":"Include i centrali storici originali copiati dai report 7–16 novembre 2026. Almeno 5 osservazioni per metrica/orizzonte; campioni sovrapposti, non stima robusta. Target non lavorativo: prima quotazione disponibile successiva entro 7 giorni."}
def main():
    now=datetime.now(ZoneInfo("Europe/Rome"));today=now.date();OUT.mkdir(parents=True,exist_ok=True)
    fx=read_csv("eurusd_ecb.csv","eurusd",today);cu=read_csv("copper_westmetall_history.csv","cash_usd_t",today)
    m3=read_csv("copper_westmetall_history.csv","three_month_usd_t",today);stocks=read_csv("copper_westmetall_history.csv","lme_stocks_t",today)
    common=sorted(fx.keys()&cu.keys());eur={d:cu[d]/fx[d] for d in common}
    status=read_status("copper_sources_status.json"); series={"fx":fx,"cash":cu,"eur":eur}
    report={"date":str(today),"issued_at":now.isoformat(),"market_closed_weekend":today.weekday()>=5,
            "indicators":{k:indicator(v) for k,v in {**series,"three_month":m3,"stocks":stocks}.items()},"copper_source_status":status,"forecasts":[],"monthly":[],"alerts":[],
            "model":"v1: media aritmetica di persistenza, trend 20/60 attenuato e mean reversion; rame anche curva 3M, se allineata. Range da volatilità logaritmica recente scalata per orizzonte (fattore illustrativo 1,5), non intervalli statistici. Macro e tassi consultabili separatamente: non usati nella formula, nessun peso inventato. Confidenza bassa; non ML; non consenso analisti.",
            "sources":{"fx":"https://www.ecb.europa.eu/stats/policy_and_exchange_rates/euro_reference_exchange_rates/html/index.en.html","cash":"https://www.westmetall.com/en/markdaten.php?action=table&field=LME_Cu_cash","crosscheck":"https://www.ftmercati.com/en/quotazioni.html"}}
    if fx:
        x=next(reversed(fx.values()))
        if x<1.10:report["alerts"].append("EUR/USD sotto 1,10")
        for threshold in (1.15,1.17):
            if x>threshold:report["alerts"].append(f"EUR/USD sopra {threshold}")
    if cu:
        for k,th in (("change_1",2),("change_5",5)):
            p=report["indicators"]["cash"][k]
            if p is not None and abs(p)>th:report["alerts"].append("LME "+k+": "+str(p)+"%")
    good=bool(common and len(common)>=20 and (today-common[-1]).days<=7 and status.get("result") in ("verified","single_source_only"))
    report["signal"]="SCAGLIONA" if good else "ATTENDI (solo quota flessibile; dati non verificati)"
    report["decision"]="Proteggere ordini indispensabili e lead time; non rinviare fabbisogno critico. Separare esposizione USD, media LME mensile e offerta logistica. Stockout e CNY richiedono dati aziendali/fornitore; non stimati."
    report["macro_limits"]="Driver macro e benchmark: snapshot separato della stessa data, se disponibile. Non costituiscono input calibrati del modello; non usare l'assenza di aggiornamenti come assenza di rischio."
    if common:
        d=common[-1];report["example"]={"date":str(d),"invoice_eur":200000/fx[d],"copper_eur":eur[d],"total_separate_exposures_eur":(200000+cu[d])/fx[d]}
        for h,horizon,target in [(5,"1 settimana",today+timedelta(days=7)),(22,"1 mese",add_month(today,1)),(66,"3 mesi",add_month(today,3)),(132,"6 mesi",add_month(today,6))]:
            if not good:break
            F=scenario({k:fx[k] for k in common},h);C=scenario({k:cu[k] for k in common},h,m3.get(d))
            if not F or not C:continue
            E={"central":C["central"]/F["central"],"low":C["low"]/F["high"],"high":C["high"]/F["low"],"benchmark":eur[d]}
            E["direction"]="rialzo" if E["central"]>eur[d] else "ribasso" if E["central"]<eur[d] else "stabile"
            report["forecasts"].append(dict(horizon=horizon,target=str(target),fx=F,cash=C,eur=E))
    for month in sorted({d.strftime("%Y-%m") for d in cu})[-12:]:
        vals=[v for d,v in cu.items() if d.strftime("%Y-%m")==month]
        report["monthly"].append({"month":month,"mean":st.mean(vals),"n":len(vals),"partial":month==today.strftime("%Y-%m")})
    if report["forecasts"] and cu:
        fc=report["forecasts"][1]["cash"]
        for n in (0,1):
            month=add_month(today,n).strftime("%Y-%m")
            vals=[v for d,v in cu.items() if d.strftime("%Y-%m")==month]
            y,m=map(int,month.split("-"))
            remaining=sum(date(y,m,i).weekday()<5 and date(y,m,i)>max(cu) for i in range(1,calendar.monthrange(y,m)[1]+1))
            if remaining:
                report.setdefault("monthly_forecasts",[]).append({"month":month,"n_observed":len(vals),"remaining_weekdays_assumed":remaining,**{k:(sum(vals)+remaining*fc[k])/(len(vals)+remaining) for k in ("central","low","high")}})
    path=OUT/(str(today)+".json")
    if not path.exists():dump(path,report)
    reports=[json.loads(p.read_text()) for p in sorted(OUT.glob("????-??-??.json"),reverse=True)]
    dump(OUT/"index.json",[{"date":r["date"],"signal":r["signal"],"issued_at":r["issued_at"]} for r in reports])
    legacy=[]
    if (OUT/"legacy_forecasts.json").exists(): legacy=json.loads((OUT/"legacy_forecasts.json").read_text())
    dump(OUT/"validation.json",validation(reports+legacy,series,today))
    print("Archivio:",len(reports),"report; primo snapshot del giorno immutabile.")
if __name__=="__main__":main()
