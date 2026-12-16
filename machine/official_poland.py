"""Official Polish regular-season Futsal Ekstraklasa calendar.

Strictly validate season, teams, fixture time and score. Unknown kickoff
(00:00 placeholders) is pending, never a forecast. Only reported final
regular-season results are used, not live scores or playoff aggregate scores.
"""
from datetime import datetime, UTC, timedelta
from functools import lru_cache
from urllib.request import Request,urlopen
from zoneinfo import ZoneInfo
import re
from .official_rfef import VisibleText,key

WARSAW=ZoneInfo("Europe/Warsaw")
LISBON=ZoneInfo("Europe/Lisbon")
BASE="https://www.futsalekstraklasa.pl/terminarz/sezon"
COMPETITION="Futsal Ekstraklasa"
ROUND=re.compile(r"(?mi)^[ \t]*(\d+)\s+kolejka[ \t]*$")
DATE=re.compile(r"(?m)^[ \t]*(\d{2}\.\d{2}\.\d{4})(?:[ \t]+|\n)(?:Poniedziałek|Wtorek|Środa|Czwartek|Piątek|Sobota|Niedziela)[ \t]*$")
MATCH=re.compile(r"(?m)^[ \t]*(\d{2}:\d{2})[ \t]*\n([^\n]+)\n[ \t]*(?:(\d+)[ \t\n:]+(\d+)|-[ \t\n]*-)[ \t]*\n([^\n]+)")

def season_for(day):
    return day.year if day.month>=8 else day.year-1

@lru_cache(maxsize=3)
def fetch(season):
    if not 2000<=season<=2100:
        raise ValueError("PL_INVALID_SEASON")
    with urlopen(Request(f"{BASE}{season}{season+1}",headers={"Accept":"text/html","User-Agent":"StrataSports/1.0"}),timeout=15) as response:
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
        for j,date_match in enumerate(dates):
            segment=section[date_match.end():dates[j+1].start() if j+1<len(dates) else len(section)]
            matches=list(MATCH.finditer(segment))
            if not matches:
                errors.append("PL_DATE_WITHOUT_FIXTURES:"+date_match[1])
            for k,match in enumerate(matches):
                try:
                    hour,home,x,y,away=match.groups()
                    home,away=home.strip(),away.strip()
                    start=datetime.strptime(date_match[1]+" "+hour,"%d.%m.%Y %H:%M").replace(tzinfo=WARSAW).astimezone(UTC)
                    if season_for(start.astimezone(WARSAW).date())!=season or key(home)==key(away) or not all(any(c.isalpha() for c in name) for name in (home,away)):
                        raise ValueError("PL_EVENT_IDENTITY")
                    tail=segment[match.end():matches[k+1].start() if k+1<len(matches) else len(segment)]
                    final=x is not None and "Sprawozdanie" in tail and start+timedelta(hours=3)<=now
                    status="finished" if final else "notstarted" if x is None and hour!="00:00" and start>now else "pending"
                    identity=f"pl:{season}:{round_match[1]}:{key(home+'|'+away)}"
                    row={"id":"futsal:"+identity,"provider_id":identity,"scope":f"futsal:pl:{season}:ekstraklasa",
                         "variant":"futsal","competition":COMPETITION,"country":"Poland","source":"pl",
                         "home_id":f"pl:{season}:{key(home)}","away_id":f"pl:{season}:{key(away)}",
                         "home":home,"away":away,"start":start,"observed":now,"status":status,
                         "regulation":(int(x),int(y)) if final else None,
                         "sets":[],"best_of":None,"target":None,"deciding":None}
                    if identity in rows and row!=rows[identity]:
                        raise ValueError("PL_CONFLICTING_FIXTURE")
                    rows[identity]=row
                except (ValueError,TypeError):
                    errors.append("PL_EVENT_UNVERIFIED:"+round_match[1])
    if not rows:
        raise ValueError("PL_EMPTY_CALENDAR")
    return list(rows.values()),errors

def schedule(day,now,request=fetch):
    try:
        rows,errors=parse(request(season_for(day)),season_for(day),now)
        # A stale first-half-only calendar cannot certify an empty future day.
        if max(r["start"].astimezone(LISBON).date() for r in rows)<day+timedelta(days=1):
            errors.append("PL_CALENDAR_WINDOW_UNVERIFIED")
        return [r for r in rows if r["start"].astimezone(LISBON).date() in (day,day+timedelta(days=1))],errors
    except (OSError,ValueError,TypeError):
        return [],["PL_SCHEDULE_FAILED"]

def recent(f,now,request=fetch):
    try:
        season=int(f["provider_id"].split(":")[1])
        rows,errors=parse(request(season),season,now)
        cutoff=datetime(season,9,1,tzinfo=WARSAW)
        return [r for r in rows if r["status"]=="finished" and cutoff<=r["start"]<now],errors
    except (OSError,ValueError,TypeError,IndexError):
        return [],["PL_HISTORY_FAILED"]

def result(provider_id,now,request=fetch):
    season=int(provider_id.split(":")[1])
    rows,_=parse(request(season),season,now)
    matches=[r for r in rows if r["provider_id"]==provider_id]
    if len(matches)!=1:
        raise ValueError("PL_RESULT_IDENTITY_UNRESOLVED")
    return matches[0]
