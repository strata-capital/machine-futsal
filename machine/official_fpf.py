"""Official FPF regular-season futsal calendars.

FPF upcoming rows do not always expose a match ID. Identify the fixture round
and exact ordered team names; the same identity survives publication of a result.
Historical dates without kickoff hours use the end of that local day as a
conservative observation cutoff, not a purported kickoff.
"""
from datetime import datetime,UTC,timedelta,date,time
from zoneinfo import ZoneInfo
from html.parser import HTMLParser
from urllib.request import Request,urlopen
from urllib.parse import urlsplit, parse_qs
from functools import lru_cache
from hashlib import sha256
import re
import unicodedata

BASE="https://centroderesultados-as-prd.azurewebsites.net"
LISBON=ZoneInfo("Europe/Lisbon")
# Confirmed senior regular-league entries from the FPF 2026/27 index.
SEASON="106"
SEASON_YEAR=2026
COMPETITIONS={"29817":"Liga Placard","29897":"Liga Feminina Placard",
              "29934":"Campeonato Nacional Futsal 2.ª Divisão",
              "29818":"Campeonato Nacional Futsal 3.ª Divisão",
              "29443":"Campeonato Nacional Feminino II Divisão de Futsal"}
MONTHS={x:i+1 for i,x in enumerate(("jan","fev","mar","abr","mai","jun","jul","ago","set","out","nov","dez"))}

def norm(value):
    return " ".join(unicodedata.normalize("NFKC",value).casefold().split())

def competition_key(value):
    return re.sub(r"[^a-z0-9]+","",unicodedata.normalize("NFKD",value).encode("ascii","ignore").decode().casefold())

class CompetitionIndex(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.link=None
        self.links=[]
        self.option=None
        self.seasons={}
    def handle_starttag(self,tag,attrs):
        attrs=dict(attrs)
        if tag=="a":
            url=urlsplit(attrs.get("href",""))
            if url.path=="/Competition/Details" and (not url.netloc or url.netloc==urlsplit(BASE).netloc):
                qs=parse_qs(url.query)
                self.link=(qs.get("competitionId",[""])[0],qs.get("seasonId",[""])[0],[])
        elif tag=="option":
            self.option=(attrs.get("value",""),[])
    def handle_data(self,data):
        if self.link is not None: self.link[2].append(data)
        if self.option is not None: self.option[1].append(data)
    def handle_endtag(self,tag):
        if tag=="a" and self.link is not None:
            comp,season,label=self.link
            self.links.append((comp,season," ".join("".join(label).split())))
            self.link=None
        elif tag=="option" and self.option is not None:
            value,label=self.option
            years=re.search(r"(20\d{2})\s*[-/–]\s*(20\d{2}|\d{2})","".join(label))
            if value.isdigit() and years and int(years[2])%100==(int(years[1])+1)%100:
                self.seasons[value]=int(years[1])
            self.option=None

def discover(day,request):
    """Read the default official competition index; never guess competition IDs."""
    p=CompetitionIndex()
    p.feed(request("/Competition"))
    wanted={competition_key(name):name for name in COMPETITIONS.values()}
    found={}
    expected=day.year if day.month>=7 else day.year-1
    for comp,season,name in p.links:
        key=competition_key(name)
        if key not in wanted or not comp.isdigit() or not season.isdigit():
            continue
        # Current 2026/27 is independently verified; future selections must agree with the
        # official season label when present. The default index is the current season.
        year=p.seasons.get(season,SEASON_YEAR if season==SEASON else expected)
        if year!=expected:
            continue
        item=(season,year,wanted[key])
        if key in found and found[key]!=(comp,item):
            raise ValueError("FPF_AMBIGUOUS_COMPETITION")
        found[key]=(comp,item)
    if len(found)!=len(wanted) or len({v[1][0] for v in found.values()})!=1:
        raise ValueError("FPF_CURRENT_SEASON_INDEX_INCOMPLETE")
    return dict(found.values())

def provider_identity(provider_id):
    parts=provider_id.split(":")
    if len(parts) not in (5,6) or parts[0]!="fpf" or not all(v.isdigit() for v in parts[1:4]):
        raise ValueError("FPF_RESULT_SOURCE_UNVERIFIED")
    _,season,comp,fixture,key,*year=parts
    if not re.fullmatch(r"[a-f0-9]{24}",key):
        raise ValueError("FPF_RESULT_SOURCE_UNVERIFIED")
    if not year and season!=SEASON:
        raise ValueError("FPF_UNKNOWN_HISTORICAL_SEASON")
    season_year=int(year[0]) if year else SEASON_YEAR
    if not 2000<=season_year<=2100 or (season==SEASON and season_year!=SEASON_YEAR):
        raise ValueError("FPF_UNKNOWN_HISTORICAL_SEASON")
    return season,season_year,comp,fixture

def digest(value):
    return sha256(value.encode()).hexdigest()[:24]

class Page(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack=[]
        self.games=[]
        self.rounds=[]
        self.game=None
    def handle_starttag(self,tag,attrs):
        attrs=dict(attrs)
        cls=set(attrs.get("class","").split())
        if tag=="a":
            m=re.fullmatch(r"/Competition/GetClassificationAndMatchesByFixture\?fixtureId=(\d+)",attrs.get("href",""))
            if m:
                self.rounds.append((m.group(1),"past" if "past" in cls else "current" if "current" in cls else "future"))
        if tag=="div" and "game" in cls and "classification" not in cls and self.game is None:
            self.game={"home":[],"away":[],"score":[],"schedule":[]}
            capture="game"
        elif self.game is not None:
            capture=next((k for name,k in (("home-team","home"),("away-team","away"),("score","score"),("game-schedule","schedule")) if name in cls),None)
        else:
            capture=None
        if tag=="br":
            self.handle_data(" ")
        elif tag not in ("img","input","hr","meta","link","area","source","wbr"):
            self.stack.append((tag,capture))
    def handle_startendtag(self,tag,attrs):
        self.handle_starttag(tag,attrs)
        if tag not in ("br","img","input","hr","meta","link","area","source","wbr"):
            self.handle_endtag(tag)
    def handle_data(self,data):
        if self.game is not None:
            captures=[kind for _,kind in self.stack if kind in self.game]
            if captures:
                self.game[captures[-1]].append(data)
    def handle_endtag(self,tag):
        # HTML void elements do not enter the stack.
        if tag in ("br","img","input","hr","meta","link","area","source","wbr"):
            return
        for i in range(len(self.stack)-1,-1,-1):
            if self.stack[i][0]==tag:
                removed=self.stack[i:]
                del self.stack[i:]
                if self.game is not None and any(kind=="game" for _,kind in removed):
                    game={k:" ".join("".join(v).split()) for k,v in self.game.items()}
                    if game["home"] and game["away"]:
                        self.games.append(game)
                    self.game=None
                break

@lru_cache(maxsize=512)
def fetch(path):
    if path!="/Competition" and not re.fullmatch(r"/Competition/(?:Details\?competitionId=\d+&seasonId=\d+|GetClassificationAndMatchesByFixture\?fixtureId=\d+)",path):
        raise ValueError("FPF_PATH_NOT_ALLOWED")
    with urlopen(Request(BASE+path,headers={"Accept":"text/html","User-Agent":"StrataSports/1.0"}),timeout=15) as response:
        return response.read(5000000).decode("utf-8")

def page(html):
    p=Page()
    p.feed(html)
    return p

def round_ids(comp,request,season=SEASON,competitions=None):
    if comp not in (COMPETITIONS if competitions is None else competitions):
        raise ValueError("FPF_UNKNOWN_COMPETITION")
    p=page(request(f"/Competition/Details?competitionId={comp}&seasonId={season}"))
    if not p.rounds:
        raise ValueError("FPF_MISSING_ROUNDS")
    return list(dict.fromkeys(p.rounds))

def parse_date(value,season_year=SEASON_YEAR):
    value=norm(value)
    m=re.fullmatch(r"(\d{1,2})\s+([a-z]{3})\.?\s*(?:(\d{1,2}):(\d{2}))?",value)
    numeric=re.fullmatch(r"(\d{1,2})[/-](\d{1,2})[/-](\d{4})(?:\s+(\d{1,2}):(\d{2}))?",value)
    if numeric:
        d,month,year=map(int,numeric.groups()[:3])
        if year!=(season_year if month>=7 else season_year+1):
            raise ValueError("FPF_SEASON_MISMATCH")
        day=date(year,month,d)
        hour,minute=numeric.groups()[3:]
    elif m and m[2] in MONTHS:
        month=MONTHS[m[2]]
        day=date(season_year if month>=7 else season_year+1,month,int(m[1]))
        hour,minute=m.groups()[2:]
    else:
        raise ValueError("FPF_UNKNOWN_DATE")
    if hour is not None:
        local=datetime.combine(day,time(int(hour),int(minute)),LISBON)
        return local.astimezone(UTC),True
    # Upper bound, used only for completed earlier-day observations.
    return datetime.combine(day+timedelta(days=1),time.min,LISBON).astimezone(UTC),False

def parse_round(html,comp,fixture,now,season=SEASON,season_year=SEASON_YEAR,competition=None):
    rows={}
    errors=[]
    games=page(html).games
    deferred=0
    for g in games:
        try:
            # Explicitly unscheduled matches cannot have a prematch prediction.
            # Do not silently drop empty, unknown or otherwise malformed dates.
            if norm(g["schedule"]) in {"a definir","a designar","por definir","data a definir","data a designar"} and not g["score"]:
                deferred+=1
                continue
            home,away=norm(g["home"]),norm(g["away"])
            if not home or not away or home==away:
                raise ValueError("FPF_TEAM_IDENTITY")
            start,exact=parse_date(g["schedule"],season_year)
            score=re.fullmatch(r"(\d+)\s*-\s*(\d+)",g["score"])
            # No score from a live or future fixture is treated as final.
            finished=score is not None and (start+timedelta(hours=3) if exact else start)<=now
            regulation=tuple(map(int,score.groups())) if finished else None
            status="finished" if finished else "notstarted" if exact and start>now and not g["score"] else "pending"
            key=digest(home+"\x1f"+away)
            event=f"fpf:{season}:{comp}:{fixture}:{key}"
            if season!=SEASON: event+=f":{season_year}"
            row={"id":"futsal:"+event,"provider_id":event,"scope":f"futsal:fpf:{season}:{comp}",
                 "variant":"futsal","competition":competition or COMPETITIONS[comp],
                 "home_id":f"fpf:{season}:{comp}:{digest(home)}","away_id":f"fpf:{season}:{comp}:{digest(away)}",
                 "home":g["home"],"away":g["away"],"start":start,"observed":now,"status":status,
                 "regulation":regulation,"sets":[],"best_of":None,"target":None,"deciding":None,
                 "start_is_upper_bound":not exact}
            if event in rows and row!=rows[event]:
                raise ValueError("FPF_CONFLICTING_FIXTURE")
            rows[event]=row
        except (ValueError,TypeError) as exc:
            errors.append("FPF_EVENT_UNVERIFIED:"+fixture+":"+str(exc))
            print("FPF_REJECTED",fixture,repr(g["schedule"]),repr(g["score"]),repr(g["home"]),repr(g["away"]))
    if not rows and not (games and deferred==len(games)):
        raise ValueError("FPF_EMPTY_ROUND")
    return list(rows.values()),errors

def read_round(comp,fixture,now,request,season=SEASON,season_year=SEASON_YEAR,competition=None):
    return parse_round(request("/Competition/GetClassificationAndMatchesByFixture?fixtureId="+fixture),comp,fixture,now,season,season_year,competition)

def schedule(day,now,request=fetch):
    rows=[]
    errors=[]
    try:
        competitions=discover(day,request)
    except (OSError,ValueError,TypeError,KeyError):
        return [],["FPF_SEASON_DISCOVERY_FAILED"]
    for comp,(season,year,name) in competitions.items():
        try:
            nav=round_ids(comp,request,season,competitions)
            # Dates, not round labels, determine eligibility. Postponed fixtures
            # can belong to any past round, and rearranged matches to future ones.
            for fixture in dict.fromkeys(fid for fid,_ in nav):
                try:
                    events,err=read_round(comp,fixture,now,request,season,year,name)
                    for event in events:
                        local_day=event["start"].astimezone(LISBON).date()
                        if event["start_is_upper_bound"]:
                            local_day-=timedelta(days=1)
                        if local_day in (day,day+timedelta(days=1)):
                            rows.append(event)
                    errors.extend(err)
                except (OSError,ValueError,KeyError,TypeError):
                    errors.append("FPF_ROUND_FAILED:"+comp+":"+fixture)
        except (OSError,ValueError,KeyError,TypeError):
            errors.append("FPF_SCHEDULE_FAILED:"+comp)
    return rows,errors

def recent(f,now,request=fetch):
    season,year,comp,fixture=provider_identity(f["provider_id"])
    rows=[]
    errors=[]
    try:
        nav=round_ids(comp,request,season,{comp:f["competition"]})
        if fixture not in {fid for fid,_ in nav}:
            raise ValueError("FPF_UNKNOWN_FIXTURE")
        cutoff=datetime(year,9,1,tzinfo=LISBON)
        for fid in dict.fromkeys(fid for fid,_ in nav):
            try:
                events,err=read_round(comp,fid,now,request,season,year,f["competition"])
                rows.extend(r for r in events if r["status"]=="finished"
                            and cutoff<=r["start"]<now)
                errors.extend(err)
            except (OSError,ValueError,KeyError,TypeError):
                errors.append("FPF_HISTORY_ROUND_FAILED:"+comp+":"+fid)
    except (OSError,ValueError,KeyError,TypeError,StopIteration):
        errors.append("FPF_HISTORY_FAILED:"+comp)
    return rows,errors

def result(provider_id,now,request=fetch):
    season,year,comp,fixture=provider_identity(provider_id)
    rows,_=read_round(comp,fixture,now,request,season,year,COMPETITIONS.get(comp,comp))
    matches=[f for f in rows if f["provider_id"]==provider_id]
    if len(matches)!=1:
        raise ValueError("FPF_RESULT_IDENTITY_UNRESOLVED")
    return matches[0]
