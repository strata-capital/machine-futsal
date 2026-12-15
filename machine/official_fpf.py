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

@lru_cache(maxsize=128)
def fetch(path):
    if not re.fullmatch(r"/Competition/(?:Details\?competitionId=\d+&seasonId=\d+|GetClassificationAndMatchesByFixture\?fixtureId=\d+)",path):
        raise ValueError("FPF_PATH_NOT_ALLOWED")
    with urlopen(Request(BASE+path,headers={"Accept":"text/html","User-Agent":"StrataSports/1.0"}),timeout=15) as response:
        return response.read(5000000).decode("utf-8")

def page(html):
    p=Page()
    p.feed(html)
    return p

def round_ids(comp,request):
    if comp not in COMPETITIONS:
        raise ValueError("FPF_UNKNOWN_COMPETITION")
    p=page(request(f"/Competition/Details?competitionId={comp}&seasonId={SEASON}"))
    if not p.rounds:
        raise ValueError("FPF_MISSING_ROUNDS")
    return list(dict.fromkeys(p.rounds))

def parse_date(value):
    m=re.fullmatch(r"(\d{1,2})\s+([a-z]{3})\.?\s*(?:(\d{1,2}):(\d{2}))?",norm(value))
    if not m or m[2] not in MONTHS:
        raise ValueError("FPF_UNKNOWN_DATE")
    month=MONTHS[m[2]]
    day=date(SEASON_YEAR if month>=7 else SEASON_YEAR+1,month,int(m[1]))
    if m[3] is not None:
        local=datetime.combine(day,time(int(m[3]),int(m[4])),LISBON)
        return local.astimezone(UTC),True
    # Upper bound, used only for completed earlier-day observations.
    return datetime.combine(day+timedelta(days=1),time.min,LISBON).astimezone(UTC),False

def parse_round(html,comp,fixture,now):
    rows={}
    errors=[]
    for g in page(html).games:
        try:
            home,away=norm(g["home"]),norm(g["away"])
            if not home or not away or home==away:
                raise ValueError("FPF_TEAM_IDENTITY")
            start,exact=parse_date(g["schedule"])
            score=re.fullmatch(r"(\d+)\s*-\s*(\d+)",g["score"])
            # No score from a live or future fixture is treated as final.
            finished=score is not None and (start+timedelta(hours=3) if exact else start)<=now
            regulation=tuple(map(int,score.groups())) if finished else None
            status="finished" if finished else "notstarted" if exact and start>now and not g["score"] else "pending"
            key=digest(home+"\x1f"+away)
            event=f"fpf:{SEASON}:{comp}:{fixture}:{key}"
            row={"id":"futsal:"+event,"provider_id":event,"scope":f"futsal:fpf:{SEASON}:{comp}",
                 "variant":"futsal","competition":COMPETITIONS[comp],
                 "home_id":f"fpf:{SEASON}:{comp}:{digest(home)}","away_id":f"fpf:{SEASON}:{comp}:{digest(away)}",
                 "home":g["home"],"away":g["away"],"start":start,"observed":now,"status":status,
                 "regulation":regulation,"sets":[],"best_of":None,"target":None,"deciding":None,
                 "start_is_upper_bound":not exact}
            if event in rows and row!=rows[event]:
                raise ValueError("FPF_CONFLICTING_FIXTURE")
            rows[event]=row
        except (ValueError,TypeError):
            errors.append("FPF_EVENT_UNVERIFIED:"+fixture)
    if not rows:
        raise ValueError("FPF_EMPTY_ROUND")
    return list(rows.values()),errors

def read_round(comp,fixture,now,request):
    return parse_round(request("/Competition/GetClassificationAndMatchesByFixture?fixtureId="+fixture),comp,fixture,now)

def schedule(day,now,request=fetch):
    rows=[]
    errors=[]
    for comp in COMPETITIONS:
        try:
            nav=round_ids(comp,request)
            # Current and the next round in every series (separate league groups).
            chosen=[]
            for i,(fixture,state) in enumerate(nav):
                if state=="current":
                    chosen.append(fixture)
                    if i+1<len(nav) and nav[i+1][1]=="future":
                        chosen.append(nav[i+1][0])
            if not chosen:
                chosen=[f for f,s in nav if s=="future"][:1]
            for fixture in dict.fromkeys(chosen):
                events,err=read_round(comp,fixture,now,request)
                rows.extend(events)
                errors.extend(err)
        except (OSError,ValueError,KeyError,TypeError):
            errors.append("FPF_SCHEDULE_FAILED:"+comp)
    return rows,errors

def recent(f,now,request=fetch):
    _,season,comp,fixture,_=f["provider_id"].split(":")
    rows=[]
    errors=[]
    try:
        nav=round_ids(comp,request)
        index=next(i for i,(fid,_) in enumerate(nav) if fid==fixture)
        selected=[fid for fid,state in nav[:index] if state in ("past","current")][-12:]
        for fid in selected:
            events,err=read_round(comp,fid,now,request)
            rows.extend(events)
            errors.extend(err)
    except (OSError,ValueError,KeyError,TypeError,StopIteration):
        errors.append("FPF_HISTORY_FAILED:"+comp)
    return rows,errors

def result(provider_id,now,request=fetch):
    prefix,season,comp,fixture,key=provider_id.split(":")
    if prefix!="fpf" or season!=SEASON or comp not in COMPETITIONS:
        raise ValueError("FPF_RESULT_SOURCE_UNVERIFIED")
    rows,_=read_round(comp,fixture,now,request)
    matches=[f for f in rows if f["provider_id"]==provider_id]
    if len(matches)!=1:
        raise ValueError("FPF_RESULT_IDENTITY_UNRESOLVED")
    return matches[0]
