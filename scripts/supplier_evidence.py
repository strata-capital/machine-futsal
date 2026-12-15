"""Read-only public supplier evidence. No credentials, prices or writes."""
from datetime import datetime,UTC,timedelta
from urllib.request import Request,urlopen
from urllib.parse import urlencode
from urllib.error import HTTPError,URLError
import json
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from machine.config import MACHINE
now=datetime.now(UTC)
def check(name,url,data=None,xml=False,html=False):
    try:
        req=Request(url,data=data,headers={"User-Agent":"StrataSports/1.0","Accept":"application/xml" if xml else "text/html" if html else "application/json"})
        with urlopen(req,timeout=15) as response:
            raw=response.read(5000000)
            if html:
                class Links(HTMLParser):
                    def __init__(self): super().__init__();self.links=[]
                    def handle_starttag(self,tag,attrs):
                        a=dict(attrs)
                        if tag=="a" and any(v in a.get("href","").lower() for v in ("competition","competicao","jogo","match")): self.links.append(a["href"])
                p=Links();p.feed(raw.decode("utf-8",errors="replace"))
                print(name,"HTTP",response.status,"bytes",len(raw),"links",p.links[:20])
            elif xml:
                root=ET.fromstring(raw);print(name,"HTTP",response.status,"root",root.tag,root.attrib,"children",len(root))
                if len(root): print(name,"sample",ET.tostring(root[0],encoding="unicode")[:2200])
            else:
                value=json.loads(raw);print(name,"HTTP",response.status,"keys",list(value)[:20] if isinstance(value,dict) else "array")
                rows=value.get("games",value.get("data",[])) if isinstance(value,dict) else value
                if isinstance(rows,list): 
                    print(name,"rows",len(rows))
                    if rows: print(name,"first_record_keys",list(rows[0])[:30])
    except HTTPError as e: print(name,"HTTP_ERROR",e.code)
    except (OSError,ValueError,TypeError,ET.ParseError) as e: print(name,"ERROR",type(e).__name__)
if MACHINE=="machine-futsal":
    check("FPF","https://centroderesultados-as-prd.azurewebsites.net/",html=True)
    check("SE24-futsal","https://sportsevents24.com/api/v1/events?"+urlencode({"country":"PT","sport_id":27,"limit":2,"from":str(now.date()-timedelta(days=7))}))
elif MACHINE=="machine-hoquei":
    check("NHL","https://api-web.nhle.com/v1/score/"+str(now.date()))
    check("NHL-season","https://api-web.nhle.com/v1/club-schedule-season/TOR/now")
    check("FPP","https://hp.fpp.pt/Competicao/493",html=True)
    for variant,sport in (("field",13),("inline",25),("bandy",66),("floorball",7)):
        check("SE24-"+variant,"https://sportsevents24.com/api/v1/events?"+urlencode({"country":"SE","sport_id":sport,"limit":2,"from":str(now.date()-timedelta(days=7))}))
else:
    request=ET.Element("Request",Type="GetVolleyMatchList",Fields="No NoTournament NoTeamA NoTeamB TeamAName TeamBName DateTimeUtc Format Status StatusText ResultType MatchPointsA MatchPointsB NbSets PointsTeamASet1 PointsTeamBSet1")
    ET.SubElement(request,"Filter",FirstDate=str(now.date()-timedelta(days=7)),LastDate=str(now.date()+timedelta(days=2)))
    check("FIVB","https://www.fivb.org/Vis2009/XmlRequest.asmx?"+urlencode({"Request":ET.tostring(request,encoding="unicode")}),xml=True)

# Structural inspection of public official pages, without retaining whole documents.
import re
def html_sample(url,needle=None):
    try:
        with urlopen(Request(url,headers={"User-Agent":"StrataSports/1.0","Accept":"text/html"}),timeout=15) as response:
            value=response.read(3000000).decode("utf-8",errors="replace")
        if needle:
            index=value.lower().find(needle.lower())
            print("HTML_SHAPE",url,needle,"offset",index)
            if index>=0: print(re.sub(r"\s+"," ",value[max(0,index-1200):index+4500]))
        else:
            print("HTML_LINKS",url,re.findall(r'href=["\']([^"\']*(?:Competition|Competicao|Classificacao|Match|jogo)[^"\']*)["\']',value,re.I)[:60])
            print("HTML_SCRIPTS",re.findall(r'src=["\']([^"\']+\.js[^"\']*)["\']',value,re.I)[-20:])
    except HTTPError as exc: print("HTML_HTTP",exc.code)
    except OSError as exc: print("HTML_ERROR",type(exc).__name__)

html_sample("https://centroderesultados-as-prd.azurewebsites.net/Competition")
html_sample("https://centroderesultados-as-prd.azurewebsites.net/Competition","Futsal")
html_sample("https://centroderesultados-as-prd.azurewebsites.net/Match/GetMatchInformation?matchId=2559686","FUTSAL")
check("SE24-futsal-tournaments","https://sportsevents24.com/api/v1/tournaments?"+urlencode({"country":"PT","sport_id":27,"limit":20}))

# Inspect the actual senior futsal competition schedule, not merely the landing page.
url="https://centroderesultados-as-prd.azurewebsites.net/Competition/Details?competitionId=29817&seasonId=106"
html_sample(url)
html_sample(url,"GetMatchInformation")
html_sample(url,"jornada")
# Read-only catalogue discovery for Investments; do not infer IDs from a different provider.
params={"culture":"es-ES","timezoneOffset":"300","integration":"doradobet","deviceType":"1","numFormat":"en-GB","countryCode":"PE"}
for endpoint in ("GetSports","GetUpcoming"):
    try:
        req=Request("https://sb2frontend-altenar2.biahosted.com/api/widget/"+endpoint+"?"+urlencode(params),
                    headers={"Accept":"application/json","User-Agent":"Mozilla/5.0","Origin":"https://doradobet.com","Referer":"https://doradobet.com/deportes-en-vivo"})
        with urlopen(req,timeout=12) as response:
            data=json.load(response)
        print("ALTENAR_CATALOGUE",endpoint,"keys",list(data)[:20] if isinstance(data,dict) else "array")
        sports=data.get("sports",[]) if isinstance(data,dict) else data
        print("ALTENAR_SPORTS",[{k:x.get(k) for k in ("id","name","sportId")} for x in sports if isinstance(x,dict)][:100])
    except HTTPError as exc:
        print("ALTENAR_CATALOGUE_HTTP",endpoint,exc.code)
    except (OSError,ValueError,TypeError) as exc:
        print("ALTENAR_CATALOGUE_UNAVAILABLE",endpoint,type(exc).__name__)
