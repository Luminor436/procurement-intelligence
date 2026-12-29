#!/usr/bin/env python3
"""Public market context: dated observations, per-source failures, immutable daily archive."""
import csv, io, json, math, re, urllib.request, urllib.parse, urllib.robotparser, urllib.error
from datetime import date, datetime, timedelta
from html.parser import HTMLParser
from pathlib import Path
from zoneinfo import ZoneInfo
from concurrent.futures import ThreadPoolExecutor

DATA=Path(__file__).resolve().parents[1]/"data"
NOW=datetime.now(ZoneInfo("Europe/Rome"))
TODAY=NOW.date()
AGENT="ProcurementIntelligence/1.0"
MONTHS="Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
FULL="January February March April May June July August September October November December".split()
SPECS={
 "fed":("Fed: tasso effettivo overnight","DFF","%",10),
 "ecb":("BCE: tasso sui depositi","ECBDFR","%",10),
 "us10":("Treasury USA 10 anni","DGS10","%",10),
 "de10":("Titoli di Stato Germania 10 anni (media mensile)","IRLTLT01DEM156N","%",65),
 "usd":("Indice ampio USD (non DXY)","DTWEXBGS","indice",15),
 "cny":("USD/CNY","DEXCHUS","CNY/USD",15),
 "cpi":("Inflazione USA CPI (var. annua, destag.)","CPIAUCSL","% a/a",65),
}
NBS="https://www.stats.gov.cn/english/PressRelease/"
DREWRY="https://www.drewry.co.uk/supply-chain-advisors/world-container-index-weekly-update/world-container-index-assessed-by-drewry"
FREIGHTOS="https://www.freightos.com/freight-resources/"
FALLBACK_NBS=NBS+"202612/t20261201_1965979.html"
FALLBACK_FBX=FREIGHTOS+"transpac-ocean-rates-rebounding-on-possible-frontloading-december-15-2026-update/"
META={k:(v[0],v[2],v[3],"https://fred.stlouisfed.org/series/"+v[1]) for k,v in SPECS.items()}
META.update({
 "pmi":("PMI manifatturiero Cina (NBS)","indice",65,NBS),
 "wci":("Drewry WCI globale","USD/40ft",16,DREWRY),
 "genoa":("Drewry Shanghai–Genova","USD/40ft",16,DREWRY),
 "fbx13":("Freightos FBX13 Asia–Mediterraneo","% settimanale",16,FREIGHTOS),
})
def get(url, html=False):
    if html:
        root=urllib.parse.urlsplit(url)
        robot=urllib.robotparser.RobotFileParser()
        robot.set_url(root.scheme+"://"+root.netloc+"/robots.txt")
        try:
            robot.parse(get(robot.url).splitlines())
        except urllib.error.HTTPError as ex:
            if ex.code!=404: raise
            robot.parse([])
        if not robot.can_fetch(AGENT,url):raise ValueError("robots.txt non consente la lettura")
    req=urllib.request.Request(url,headers={"User-Agent":AGENT,"Accept":"text/html,text/csv,application/xml,*/*"})
    with urllib.request.urlopen(req,timeout=18) as res:
        if urllib.parse.urlsplit(res.geturl()).scheme!="https":raise ValueError("redirect non HTTPS")
        raw=res.read(3500000)
        return raw.decode(res.headers.get_content_charset() or "utf-8",errors="replace")
class Page(HTMLParser):
    def __init__(self,body,url):
        super().__init__(convert_charrefs=True);self.parts=[];self.links=[];self.skip=0;self.a=None;self.url=url;self.feed(body)
    def handle_starttag(self,tag,attrs):
        if tag in ("script","style"):self.skip+=1
        if tag=="a":
            href=dict(attrs).get("href","");self.a=[urllib.parse.urljoin(self.url,href),[]]
    def handle_endtag(self,tag):
        if tag in ("script","style"):self.skip=max(0,self.skip-1)
        if tag=="a" and self.a:
            self.links.append((self.a[0]," ".join(self.a[1])));self.a=None
    def handle_data(self,data):
        if not self.skip:
            s=" ".join(data.split())
            if s:self.parts.append(s)
            if s and self.a:self.a[1].append(s)
    @property
    def text(self):return " ".join(self.parts)
def page(url):return Page(get(url,True),url)
def number(s):return float(s.replace(",",""))
def valid(d,v,src,**extra):
    if d>TODAY or not math.isfinite(v):raise ValueError("data o valore non valido")
    return {"date":str(d),"value":v,"source":src,**extra}
def fred(key,spec):
    _,sid,_,_=spec;src=META[key][3]
    rows={}
    u="https://fred.stlouisfed.org/graph/fredgraph.csv?"+urllib.parse.urlencode({"id":sid,"cosd":str(TODAY-timedelta(days=470))})
    for r in csv.DictReader(io.StringIO(get(u).lstrip("\ufeff"))):
        try:
            d=date.fromisoformat(r.get("observation_date") or r["DATE"]);v=float(r[sid])
            if d<=TODAY and math.isfinite(v):rows[d]=v
        except (ValueError,TypeError,KeyError):continue
    if not rows:raise ValueError("CSV privo di osservazioni")
    d=max(rows);v=rows[d]
    if key=="cpi":
        prior=rows.get(d.replace(year=d.year-1))
        if not prior:raise ValueError("CPI: confronto annuo mancante")
        v=round((v/prior-1)*100,2)
    return valid(d,v,src)
def month_title(s):
    m=re.search(r"Purchasing Managers[’']?\s* Index for ("+"|".join(FULL)+r")\s+(\d{4})",s,re.I)
    return date(int(m[2]),FULL.index(m[1].title())+1,1) if m else None
def pmi():
    candidates={FALLBACK_NBS}
    for base in (NBS,NBS+"index_1.html"):
        try:
            candidates.update(link for link,title in page(base).links if month_title(title) and link.startswith(NBS))
        except Exception as e:print("NBS elenco:",str(e)[:150])
    out=[]
    for url in sorted(candidates,reverse=True)[:5]:
        try:
            t=page(url).text;d=month_title(t)
            m=re.search(r"manufacturing industry was\s+(\d{1,2}(?:\.\d+)?)\s*%",t,re.I)
            if d and m:out.append(valid(d,number(m[1]),url))
        except Exception as e:print("NBS articolo:",str(e)[:150])
    if not out:raise ValueError("PMI non disponibile")
    return max(out,key=lambda x:x["date"])
def drewry():
    t=page(DREWRY).text
    m=re.search(r"(?i)detailed assessment for\s+(?:\w+,\s*)?(\d{1,2})\s+(\w+)\s+(\d{4})",t)
    if not m:raise ValueError("data assessment non trovata")
    d=date(int(m[3]),MONTHS.index(m[2][:3].title())+1,int(m[1]))
    out={}
    a=re.search(r"(?i)World Container Index\s*\(WCI\)[^.]{0,160}?\bto\s+\$\s*([\d,]+(?:\.\d+)?)\s+per 40ft container",t)
    if a:out["wci"]=valid(d,number(a[1]),DREWRY)
    b=re.search(r"(?i)Shanghai to Rotterdam and Shanghai to Genoa[^.]{0,120}?\bto\s+\$\s*[\d,]+(?:\.\d+)?\s+and\s+\$\s*([\d,]+(?:\.\d+)?)\s+per 40ft container,\s*respectively",t)
    if not b:b=re.search(r"(?i)(?:rates from|rates on the route from|Shanghai to)\s*Shanghai to Genoa[^.]{0,80}?\bto\s+\$\s*([\d,]+(?:\.\d+)?)\s+per 40ft container",t)
    if not b:b=re.search(r"(?i)Shanghai to Genoa\s+(?:rates\s+)?(?:increased|decreased|rose|fell|remained stable)[^.]{0,70}?\b(?:to|at)\s+\$\s*([\d,]+(?:\.\d+)?)\s+per 40ft container",t)
    if b:out["genoa"]=valid(d,number(b[1]),DREWRY)
    return out
def fbx():
    candidates={FALLBACK_FBX}
    for url in (FREIGHTOS,FREIGHTOS+"trends/","https://www.freightos.com/?post_type=post"):
        try:
            for link,title in page(url).links:
                if link.startswith(FREIGHTOS) and re.search(r"\b(?:ocean|rates|freight|transpac|asia)\b",title,re.I) and re.search(r"\bupdate\b",title,re.I) and re.search(r"20\d\d",link):
                    candidates.add(link)
        except Exception as e:print("Freightos elenco:",str(e)[:150])
    def sort_key(u):
        m=re.search(r"("+"|".join(x.lower() for x in FULL)+r")-(\d{1,2})-(\d{4})",u)
        return date(int(m[3]),FULL.index(m[1].title())+1,int(m[2])) if m else date.min
    selected=sorted(candidates,key=sort_key,reverse=True)[:5]
    if FALLBACK_FBX not in selected:selected.append(FALLBACK_FBX)
    out=[]
    for u in selected:
        try:
            t=page(u).text
            m=re.search(r"(?:Published:\s*|min read\s+)("+"|".join(FULL)+r")\s+(\d{1,2}),\s*(\d{4})",t,re.I)
            b=re.search(r"FBX13 Weekly\)\s*(increased|decreased|rose|fell|unchanged|remained unchanged)(?:\s+(\d+(?:\.\d+)?)\s*%)?",t,re.I)
            if m and b:
                d=date(int(m[3]),FULL.index(m[1].title())+1,int(m[2]))
                verb=b[1].lower()
                if "unchanged" in verb:v=0
                elif b[2]:v=number(b[2])*(-1 if verb in ("decreased","fell") else 1)
                else:continue
                out.append(valid(d,v,u,date_kind="pubblicazione"))
        except Exception as e:print("Freightos articolo:",str(e)[:150])
    if not out:raise ValueError("FBX13 non disponibile")
    return max(out,key=lambda x:x["date"])
USTR="https://www.ustr.gov/about-us/policy-offices/press-office/press-releases"
def ustr_news():
    p=page(USTR)
    result=[]
    for url,title in p.links:
        if not title or not re.search(r"\b(?:China|tariff[s]?|Section 301|WTO|trade agreement|trade deal|trade policy)\b",title,re.I):continue
        if urllib.parse.urlsplit(url).hostname not in ("ustr.gov","www.ustr.gov") or "/press-releases/" not in url:continue
        m=re.search(r"(\d{4}-\d{2}-\d{2})\s+"+re.escape(title),p.text)
        if not m:continue
        d=date.fromisoformat(m[1])
        if d<=TODAY and (TODAY-d).days<=45:
            result.append({"date":str(d),"title":title,"source":url})
    if not result:raise ValueError("nessun comunicato datato riconosciuto")
    return sorted({x["source"]:x for x in result}.values(),key=lambda x:x["date"],reverse=True)[:8]
def dump(p,obj):
    p.parent.mkdir(parents=True,exist_ok=True)
    tmp=p.with_suffix(".tmp");tmp.write_text(json.dumps(obj,ensure_ascii=False,indent=2,allow_nan=False)+"\n");tmp.replace(p)
def main():
    current=DATA/"market_context.json"
    try:previous=json.loads(current.read_text())
    except (OSError,ValueError):previous={}
    old=previous.get("series",{})
    found={};fail={}
    def collect(key,fn):
        try:return key,fn(),None
        except Exception as e:return key,None,str(e)[:180]
    with ThreadPoolExecutor(max_workers=5) as ex:
        jobs=[ex.submit(collect,k,lambda k=k,s=s:fred(k,s)) for k,s in SPECS.items()]
        jobs.extend([ex.submit(collect,"pmi",pmi),ex.submit(collect,"drewry",drewry),ex.submit(collect,"fbx13",fbx),ex.submit(collect,"ustr_news",ustr_news)])
        for j in jobs:
            k,v,e=j.result()
            if e:fail[k]=e
            elif k=="drewry":found.update(v)
            else:found[k]=v
    series={}
    for k,(label,unit,max_age,source) in META.items():
        new=found.get(k);prev=old.get(k,{})
        if new and prev.get("date","")>new["date"]:new=None
        row=dict(new or {x:prev[x] for x in ("date","value","source","date_kind") if x in prev})
        row.setdefault("source",source)
        age=(TODAY-date.fromisoformat(row["date"])).days if row.get("date") else None
        row.update(label=label,unit=unit,checked_at=NOW.isoformat(),age_days=age,
                   status=("non disponibile" if age is None else "datato" if age>max_age else "aggiornato" if new else "ultimo dato conservato"),
                   acquisition="ok" if new else fail.get(k,fail.get("drewry","dato non trovato o meno recente")) if k in ("wci","genoa") else fail.get(k,"dato non trovato o meno recente"))
        series[k]=row
        print(k,row["status"],row.get("date","—"),row.get("value","—"),row["acquisition"])
    news=found.get("ustr_news")
    news_obj={"status":"ok" if news else "non aggiornato","checked_at":NOW.isoformat(),"source":USTR,"items":news or previous.get("trade_news",{}).get("items",[]),"error":fail.get("ustr_news")}
    obj={"trade_news":news_obj,"date":str(TODAY),"checked_at":NOW.isoformat(),"series":series,
         "note":"Contesto osservato, non input ponderati del modello. Tassi Fed effettivi e BCE depositi non equivalenti; DXY non disponibile, indice ampio USD distinto. PMI e CPI: mese di riferimento; FBX13: data pubblicazione, variazione settimanale, non prezzo. Benchmark non sono offerte 40HQ. Date diverse per frequenze e ritardi di rilascio.",
         "limits":"SHFE/COMEX, inflazione area euro, miniere e geopolitica globale: nessun feed verificato. USTR: solo comunicati USA, non quadro esaustivo dei dazi; non dedurre assenza di rischio."}
    dump(current,obj)
    archive=DATA/"reports"/"context"/(str(TODAY)+".json")
    if not archive.exists():dump(archive,obj)
if __name__=="__main__":main()
