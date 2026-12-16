"""Read-only public event adapter. No bookmaker prices are read or stored."""
from datetime import datetime, UTC, timedelta
from urllib.request import Request, urlopen
import json
import re
import unicodedata
from zoneinfo import ZoneInfo

BASE="https://api.sofascore.com/api/v1"

def get_json(path):
    with urlopen(Request(BASE+path,headers={"Accept":"application/json","User-Agent":"StrataSports/1.0"}),timeout=15) as response:
        return json.load(response)

def integer(value):
    if type(value) is not int or value<0:
        raise ValueError("invalid score")
    return value

def parse(raw,variant,observed):
    h,a=raw["homeTeam"],raw["awayTeam"]
    if h["id"]==a["id"]:
        raise ValueError("identical participants")
    status=raw["status"]["type"]
    start=datetime.fromtimestamp(raw["startTimestamp"],UTC)
    tournament=raw["tournament"]
    scope=variant+":"+str(tournament.get("uniqueTournament",tournament)["id"])
    x,y=raw.get("homeScore",{}),raw.get("awayScore",{})
    regulation=None
    sets=[]
    if status=="finished":
        if variant=="volleyball":
            for i in range(1,6):
                key=f"period{i}"
                if key in x and key in y:
                    sets.append((integer(x[key]),integer(y[key])))
            if not sets or sum(i>j for i,j in sets)!=x.get("current") or sum(j>i for i,j in sets)!=y.get("current"):
                raise ValueError("incomplete set scores")
        elif "normaltime" in x and "normaltime" in y:
            regulation=(integer(x["normaltime"]),integer(y["normaltime"]))
        elif variant in ("ice-hockey","bandy","floorball","futsal"):
            periods=3 if variant in ("ice-hockey","floorball") else 2
            keys=[f"period{i}" for i in range(1,periods+1)]
            if all(k in x and k in y for k in keys):
                regulation=(sum(integer(x[k]) for k in keys),sum(integer(y[k]) for k in keys))
    return {"id":variant+":"+str(raw["id"]),"provider_id":str(raw["id"]),
            "scope":scope,"variant":variant,"competition":tournament["name"],
            "country":tournament.get("category",{}).get("name",""),"source":"sofascore",
            "home_id":str(h["id"]),"away_id":str(a["id"]),"home":h["name"],"away":a["name"],
            "start":start,"observed":observed,"status":status,"regulation":regulation,
            "sets":sets,"best_of":5,"target":25,"deciding":15}

def failure_reason(exc):
    """The provider's own answer (HTTP status) or the exception type, never its text."""
    code=getattr(exc,"code",None)
    return f"HTTP_{code}" if isinstance(code,int) else type(exc).__name__

def international_schedule(variant,day,observed,fetch=get_json):
    rows={}
    errors=[]
    # UTC adjacent dates prevent Lisbon DST omissions.
    for offset in (-1,0,1):
        try:
            data=fetch(f"/sport/{variant}/scheduled-events/{day+timedelta(days=offset)}")
            for raw in data["events"]:
                try:
                    row=parse(raw,variant,observed)
                    rows[row["id"]]=row
                except (KeyError,ValueError,TypeError):
                    errors.append("MALFORMED_EVENT")
        except (OSError,ValueError,KeyError,TypeError) as exc:
            errors.append("SCHEDULE_SOURCE_FAILED:"+variant+":"+failure_reason(exc))
    return list(rows.values()),errors

def name_key(name):
    value=unicodedata.normalize("NFKD",name).encode("ascii","ignore").decode().casefold()
    return tuple(sorted(x for x in re.findall(r"[a-z0-9]+",value) if x not in {"fc","cf","sc","cp","sl","ac","cd","fs","futsal","clube","club"}))

def match_key(row):
    return (row["start"].astimezone(ZoneInfo("Europe/Lisbon")).date(),
            name_key(row["home"]),name_key(row["away"]))

def same_match(first,second):
    return (match_key(first)==match_key(second)
            and abs((first["start"]-second["start"]).total_seconds())<=3600)

def merge_schedules(official,international):
    # FPF identities have priority for exact, unambiguous cross-provider matches.
    # Do not silently merge distinct fixtures or assign unverified aliases.
    merged=list(official)
    errors=[]
    for row in international:
        candidates=[f for f in official if same_match(f,row)]
        if len(candidates)==1:
            continue
        if len(candidates)>1:
            errors.append("AMBIGUOUS_CROSS_SOURCE_FIXTURE:"+row["id"])
            continue
        merged.append(row)
    return merged,errors

def schedule(variant,day,observed,fetch=get_json):
    if fetch is not get_json or variant!="futsal":
        return international_schedule(variant,day,observed,fetch)
    from . import official_fpf,official_rfef,official_poland
    portuguese,portuguese_errors=official_fpf.schedule(day,observed)
    spanish,spanish_errors=official_rfef.schedule(day,observed)
    polish,polish_errors=official_poland.schedule(day,observed)
    international,international_errors=international_schedule(variant,day,observed)
    rows,matching_errors=merge_schedules(portuguese+spanish+polish,international)
    return rows,list(dict.fromkeys(portuguese_errors+spanish_errors+polish_errors+international_errors+matching_errors))

def recent(f,observed,fetch=get_json):
    if fetch is get_json and f["provider_id"].startswith("pl:"):
        from . import official_poland
        return official_poland.recent(f,observed)
    if fetch is get_json and f["provider_id"].startswith("rfef:"):
        from . import official_rfef
        return official_rfef.recent(f,observed)
    if fetch is get_json and f["provider_id"].startswith("fpf:"):
        from . import official_fpf
        return official_fpf.recent(f,observed)
    rows={}
    errors=[]
    season_start=datetime(observed.year if observed.month>=9 else observed.year-1,9,1,tzinfo=UTC)
    for team in (f["home_id"],f["away_id"]):
        try:
            page=0
            seen=set()
            while True:
                data=fetch(f"/team/{team}/events/last/{page}")
                batch=data["events"]
                ids={raw["id"] for raw in batch}
                if page and ids and ids<=seen:
                    raise ValueError("HISTORY_PAGINATION_STALLED")
                seen.update(ids)
                for raw in batch:
                    if raw["tournament"]["category"]["sport"]["slug"]!=f["variant"]:
                        continue
                    try:
                        row=parse(raw,f["variant"],observed)
                        if season_start<=row["start"]<observed:
                            rows[row["id"]]=row
                    except (KeyError,ValueError,TypeError):
                        errors.append("MALFORMED_HISTORY")
                if not batch or not data.get("hasNextPage",False):
                    break
                if max(raw["startTimestamp"] for raw in batch)<season_start.timestamp():
                    break
                page+=1
        except (OSError,ValueError,KeyError,TypeError):
            errors.append("HISTORY_SOURCE_FAILED:"+team)
    return list(rows.values()),errors

def result(variant,provider_id,observed,fetch=get_json):
    if fetch is get_json and provider_id.startswith("pl:"):
        from . import official_poland
        return official_poland.result(provider_id,observed)
    if fetch is get_json and provider_id.startswith("rfef:"):
        from . import official_rfef
        return official_rfef.result(provider_id,observed)
    if fetch is get_json and provider_id.startswith("fpf:"):
        from . import official_fpf
        return official_fpf.result(provider_id,observed)
    return parse(fetch(f"/event/{provider_id}")["event"],variant,observed)
