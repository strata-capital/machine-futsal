"""Read-only public event adapter. No bookmaker prices are read or stored."""
from datetime import datetime, UTC, timedelta
from urllib.request import Request, urlopen
import json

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
            "home_id":str(h["id"]),"away_id":str(a["id"]),"home":h["name"],"away":a["name"],
            "start":start,"observed":observed,"status":status,"regulation":regulation,
            "sets":sets,"best_of":5,"target":25,"deciding":15}

def schedule(variant,day,observed,fetch=get_json):
    if fetch is get_json and variant=="futsal":
        from . import official_fpf
        return official_fpf.schedule(day,observed)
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
        except (OSError,ValueError,KeyError,TypeError):
            errors.append("SCHEDULE_SOURCE_FAILED:"+variant)
    return list(rows.values()),errors

def recent(f,observed,fetch=get_json):
    if fetch is get_json and f["provider_id"].startswith("fpf:"):
        from . import official_fpf
        return official_fpf.recent(f,observed)
    rows={}
    errors=[]
    for team in (f["home_id"],f["away_id"]):
        try:
            data=fetch(f"/team/{team}/events/last/0")
            for raw in data["events"]:
                if raw["tournament"]["category"]["sport"]["slug"]!=f["variant"]:
                    continue
                try:
                    row=parse(raw,f["variant"],observed)
                    rows[row["id"]]=row
                except (KeyError,ValueError,TypeError):
                    errors.append("MALFORMED_HISTORY")
        except (OSError,ValueError,KeyError,TypeError):
            errors.append("HISTORY_SOURCE_FAILED:"+team)
    return list(rows.values()),errors

def result(variant,provider_id,observed,fetch=get_json):
    if fetch is get_json and provider_id.startswith("fpf:"):
        from . import official_fpf
        return official_fpf.result(provider_id,observed)
    return parse(fetch(f"/event/{provider_id}")["event"],variant,observed)
