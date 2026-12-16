"""RFEF Liga Prime regular-season calendar, without credentials.

Use explicit finished status and regulation scores only; an unverified calendar
must degrade the run. The opening phase URL is verified; other phases must be
validated independently before activation.
"""
from datetime import datetime, UTC, timedelta
from functools import lru_cache
from hashlib import sha256
from html.parser import HTMLParser
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo
import re
import unicodedata

BASE="https://futsal.rfef.es"
MADRID=ZoneInfo("Europe/Madrid")
LISBON=ZoneInfo("Europe/Lisbon")
COMPETITION="Liga Prime Futsal"
DATE=re.compile(r"(?m)^\s*(\d{2}-\d{2}-\d{4})[ \t\n]+(\d{2}:\d{2})\s*$")
ROUND=re.compile(r"(?mi)^\s*Jornada[ \t\n]+(\d+)\s*$")
SCORE=re.compile(r"(?m)^[ \t]*(?:(\d+)\s*-\s*(\d+)|-)[ \t]*$")

class VisibleText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts=[]
        self.hidden=0
    def handle_starttag(self,tag,attrs):
        if tag in ("script","style","noscript"):
            self.hidden+=1
    def handle_endtag(self,tag):
        if tag in ("script","style","noscript") and self.hidden:
            self.hidden-=1
    def handle_data(self,data):
        if not self.hidden:
            value=" ".join(data.split())
            if value:
                self.parts.append(value)

def key(value):
    return sha256(unicodedata.normalize("NFKC",value).casefold().encode()).hexdigest()[:24]

def season_for(day):
    return day.year+1 if day.month>=9 else day.year

@lru_cache(maxsize=4)
def fetch(season):
    if not 2000<=season<=2100:
        raise ValueError("RFEF_INVALID_SEASON")
    url=f"{BASE}/competicion/liga-prime-futsal/{season}/calendario/1"
    with urlopen(Request(url,headers={"Accept":"text/html","User-Agent":"StrataSports/1.0"}),timeout=15) as response:
        return response.read(5000000).decode("utf-8")

def parse(html,season,now):
    parser=VisibleText()
    parser.feed(html)
    body="\n".join(parser.parts)
    rounds=list(ROUND.finditer(body))
    rows={}
    errors=[]
    for i,round_match in enumerate(rounds):
        section=body[round_match.end():rounds[i+1].start() if i+1<len(rounds) else len(body)]
        dates=list(DATE.finditer(section))
        for j,match in enumerate(dates):
            segment=section[match.end():dates[j+1].start() if j+1<len(dates) else len(section)].strip()
            try:
                start=datetime.strptime(" ".join(match.groups()),"%d-%m-%Y %H:%M").replace(tzinfo=MADRID).astimezone(UTC)
                if season_for(start.astimezone(MADRID).date())!=season:
                    raise ValueError("RFEF_SEASON_MISMATCH")
                score=SCORE.search(segment)
                if not score:
                    raise ValueError("RFEF_SCORE_UNVERIFIED")
                before=segment[:score.start()].strip().splitlines()
                after=segment[score.end():].strip().splitlines()
                home,away=before[-1].strip(),after[0].strip()
                if not home or not away or key(home)==key(away) or not any(c.isalpha() for c in home) or not any(c.isalpha() for c in away):
                    raise ValueError("RFEF_TEAMS_UNVERIFIED")
                finished="Finalizado" in before and score[1] is not None and start+timedelta(hours=3)<=now
                status="finished" if finished else "notstarted" if score[1] is None and start>now else "pending"
                identity=f"rfef:{season}:{round_match[1]}:{key(home+'|'+away)}"
                row={"id":"futsal:"+identity,"provider_id":identity,"scope":f"futsal:rfef:{season}:prime",
                     "variant":"futsal","competition":COMPETITION,"country":"Spain","source":"rfef",
                     "home_id":f"rfef:{season}:prime:{key(home)}","away_id":f"rfef:{season}:prime:{key(away)}",
                     "home":home,"away":away,"start":start,"observed":now,"status":status,
                     "regulation":(int(score[1]),int(score[2])) if finished else None,
                     "sets":[],"best_of":None,"target":None,"deciding":None}
                if identity in rows and row!=rows[identity]:
                    raise ValueError("RFEF_CONFLICTING_FIXTURE")
                rows[identity]=row
            except (ValueError,TypeError,IndexError):
                errors.append("RFEF_EVENT_UNVERIFIED:"+round_match[1])
    if not rows:
        raise ValueError("RFEF_EMPTY_CALENDAR")
    return list(rows.values()),errors

def schedule(day,now,request=fetch):
    season=season_for(day)
    try:
        rows,errors=parse(request(season),season,now)
        return [r for r in rows if r["start"].astimezone(LISBON).date() in (day,day+timedelta(days=1))],errors
    except (OSError,ValueError,TypeError):
        return [],["RFEF_SCHEDULE_FAILED"]

def recent(f,now,request=fetch):
    try:
        season=int(f["provider_id"].split(":")[1])
        rows,errors=parse(request(season),season,now)
        return [r for r in rows if r["status"]=="finished" and r["start"]<now],errors
    except (OSError,ValueError,TypeError,IndexError):
        return [],["RFEF_HISTORY_FAILED"]

def result(provider_id,now,request=fetch):
    season=int(provider_id.split(":")[1])
    rows,_=parse(request(season),season,now)
    matches=[r for r in rows if r["provider_id"]==provider_id]
    if len(matches)!=1:
        raise ValueError("RFEF_RESULT_IDENTITY_UNRESOLVED")
    return matches[0]
