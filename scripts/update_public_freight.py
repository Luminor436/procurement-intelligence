#!/usr/bin/env python3
"""Public indicative lane minima, never booked offers. Keep the last valid history on failure."""
import csv, datetime as dt, json, re, time, urllib.request, urllib.robotparser
from html.parser import HTMLParser
from pathlib import Path
DATA=Path(__file__).resolve().parents[1]/"data"
BASE="https://www.rateseek.cn"
PORTS={"Tianjin":"cntjn","Shenzhen":"cnszx","Ningbo":"cnnbo","Shanghai":"cnsha"}
UA="ProcurementIntelligence/1.0"
class Text(HTMLParser):
    def __init__(self): super().__init__(); self.parts=[]; self.skip=0
    def handle_starttag(self,tag,attrs):
        if tag in ("script","style"): self.skip+=1
    def handle_endtag(self,tag):
        if tag in ("script","style"): self.skip=max(0,self.skip-1)
    def handle_data(self,data):
        if not self.skip and data.strip(): self.parts.append(data.strip())
def get(url):
    req=urllib.request.Request(url,headers={"User-Agent":UA,"Accept":"text/html,text/plain"})
    with urllib.request.urlopen(req,timeout=25) as f:
        if not f.geturl().startswith(BASE+"/"): raise ValueError("unexpected redirect")
        return f.read(3_000_000).decode("utf-8","replace")
def parse(html,port,code,today):
    p=Text();p.feed(html); t=" ".join(p.parts)
    t=re.sub(r"\s+"," ",t)
    if not re.search(rf"{re.escape(port)}\s*\({code}\)\s*[→➝-]\s*Genova\s*\(ITGOA\)",t,re.I): raise ValueError("route not verified")
    m=re.search(r"LIVE RATES\s+Updated\s+(\d{4}-\d{2}-\d{2})\s*[·|]?\s*Valid until\s+(\d{4}-\d{2}-\d{2})",t,re.I)
    if not m: raise ValueError("missing source date or validity")
    start,end=map(dt.date.fromisoformat,m.groups())
    if not start<=today<=end or (today-start).days>30: raise ValueError("invalid or stale source dates")
    block=t[m.end():m.end()+650]
    card=re.search(r"\b40HQ\s+\$\s*([\d,]+(?:\.\d{1,2})?)\b",block,re.I)
    faq=re.search(r"\b40HQ\s+from\s+\$\s*([\d,]+(?:\.\d{1,2})?)\b",t,re.I)
    prices=[float(q[1].replace(",","")) for q in (card,faq) if q]
    if not prices: raise ValueError("explicit 40HQ USD price missing; header="+block[:220])
    if len(set(prices))>1: raise ValueError("40HQ header and FAQ disagree")
    price=prices[0]
    if not 100<=price<=50000: raise ValueError("implausible price")
    days=re.search(r"Fastest\s+(\d{1,3})\s+days",block,re.I)
    return dict(origin=port,destination="Genova",container_type="40HQ",carrier="RateSeek (minimo indicativo)",usd_per_container=str(price),valid_from=str(start),valid_to=str(end),transit_days=days[1] if days else "",category="PUBLIC_INDICATIVE",source_url=BASE+"/en/fcl/"+code+"-itgoa",notes="Minimo pubblico port-to-port; non offerta confermata; transit time minimo della tratta, non necessariamente associato alla tariffa.")
def main():
    now=dt.datetime.now(dt.timezone.utc); today=now.date()
    path=DATA/"public_freight_rates.csv"
    with path.open(encoding="utf-8-sig",newline="") as f:
        reader=csv.DictReader(f); fields=reader.fieldnames; rows=list(reader)
    status={"checked_at_utc":now.isoformat(),"ports":{}}
    try:
        robot=urllib.robotparser.RobotFileParser(); robot.parse(get(BASE+"/robots.txt").splitlines())
    except Exception as e:
        robot=None; status["error"]="robots.txt non verificabile: "+str(e)
    added=0
    for port,code in PORTS.items():
        url=BASE+"/en/fcl/"+code+"-itgoa"
        try:
            if robot is None or not robot.can_fetch(UA,url): raise ValueError("acquisizione non autorizzata o non verificabile")
            time.sleep(2)
            row=parse(get(url),port,code,today)
            same=[x for x in rows if x.get("origin")==port and x.get("source_url")==url and x.get("valid_from")==row["valid_from"] and x.get("carrier")==row["carrier"]]
            if same and not any(float(x["usd_per_container"])==float(row["usd_per_container"]) for x in same):
                raise ValueError("valore discordante per stessa data fonte; richiede verifica")
            if not same:
                row["notes"]+=" Rilevato UTC: "+now.isoformat(); rows.append(row); added+=1
            status["ports"][port]={"status":"ok","source_date":row["valid_from"],"valid_to":row["valid_to"],"usd":float(row["usd_per_container"]),"source":url}
        except Exception as e:
            status["ports"][port]={"status":"error","error":str(e),"source":url}
    if added:
        tmp=path.with_suffix(".tmp")
        with tmp.open("w",encoding="utf-8",newline="") as f:
            writer=csv.DictWriter(f,fieldnames=fields);writer.writeheader();writer.writerows(rows)
        tmp.replace(path)
    status["added"]=added
    (DATA/"freight_collection_status.json").write_text(json.dumps(status,ensure_ascii=False,indent=2)+"\n")
    print(json.dumps(status,ensure_ascii=False))
if __name__=="__main__": main()
