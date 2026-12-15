"""Daily and settlement, using the canonical immutable Strata ledger."""
from datetime import datetime, UTC, timedelta
from zoneinfo import ZoneInfo
from pathlib import Path
import json
from . import provider
from .core import predict,outcome
from .strata_ledger import (append_event,read_events,opened_positions,settled_positions,
                            open_event_id,settled_event_id,POSITION_OPENED,POSITION_SETTLED)
from .config import MACHINE,VARIANTS,MINIMUM
from .calibration import states

def daily(path,now,fetch=provider.get_json):
    events=read_events(path)
    opened=opened_positions(events)
    calibration=states(events,now)
    abstentions=[]
    errors=[]
    count=0
    day=now.astimezone(ZoneInfo("Europe/Lisbon")).date()
    cache={}
    for variant in VARIANTS:
        fixtures,err=provider.schedule(variant,day,now,fetch)
        errors.extend(err)
        for f in fixtures:
            if f["start"]<=now or f["start"].astimezone(ZoneInfo("Europe/Lisbon")).date() not in (day,day+timedelta(days=1)) or f["status"]!="notstarted":
                continue
            pid=MACHINE+":"+f["id"]
            if pid in opened:
                continue
            if (variant,f["home_id"],f["away_id"]) not in cache:
                cache[variant,f["home_id"],f["away_id"]]=provider.recent(f,now,fetch)
            history,err=cache[variant,f["home_id"],f["away_id"]]
            errors.extend(err)
            try:
                # The public archive is observed now. Only completed earlier events enter the model.
                state=calibration.get(f["scope"],{"offset":0.,"status":"IDENTITY"})
                p=predict(f,history,now,MINIMUM,state["offset"])
            except ValueError:
                errors.append("MODEL_INPUT_INVALID:"+f["id"])
                continue
            if "reason" in p:
                abstentions.append(p["reason"]+":"+f["id"])
                continue
            payload={**p,"position_id":pid,"event_id":f["id"],"provider_id":f["provider_id"],
                "scope":f["scope"],"variant":variant,"competition":f["competition"],
                "home_id":f["home_id"],"away_id":f["away_id"],"home_team":f["home"],
                "away_team":f["away"],"event_at":f["start"].isoformat(),"generated_at":now.isoformat(),
                "market_scope":"FULL_MATCH_POINTS" if variant=="volleyball" else "REGULATION",
                "decision_evidence":{"decision":"PUBLISH","decision_probability":p["probability"],
                   "raw_probability":p["raw_probability"],"final_probability":p["probability"],
                   "calibration":state,
                   "minimum_probability":MINIMUM,"odds_dependency":False}}
            append_event(path,event_id=open_event_id(pid),event_type=POSITION_OPENED,payload=payload,occurred_at=now)
            opened[pid]=payload
            count+=1
    return {"published":count,"errors":errors,"abstentions":abstentions,"calibration":calibration}

def settle(path,now,fetch=provider.get_json):
    events=read_events(path)
    closed=settled_positions(events)
    errors=[]
    count=0
    for pid,p in opened_positions(events).items():
        if pid in closed or datetime.fromisoformat(p["event_at"])>=now:
            continue
        try:
            f=provider.result(p["variant"],p["provider_id"],now,fetch)
            if (f["id"],f["home_id"],f["away_id"],f["scope"])!=(p["event_id"],p["home_id"],p["away_id"],p["scope"]):
                raise ValueError("identity mismatch")
            r=outcome(f,p)
        except (OSError,ValueError,KeyError,TypeError):
            errors.append("RESULT_UNVERIFIED:"+pid)
            continue
        if r is None:
            continue
        append_event(path,event_id=settled_event_id(pid),event_type=POSITION_SETTLED,
                     payload={**r,"position_id":pid,"settled_at":now.isoformat(),"result_source":"fpf" if p["provider_id"].startswith("fpf:") else "sofascore"},occurred_at=now)
        count+=1
    return {"settled":count,"errors":errors}

def scoreboard(path):
    events=read_events(path)
    opened=opened_positions(events)
    groups={}
    for pid,r in settled_positions(events).items():
        if type(r.get("won")) is not bool or pid not in opened:
            continue
        p=opened[pid]
        key=p["scope"]
        row=groups.setdefault(key,{"n":0,"wins":0,"brier_sum":0.})
        row["n"]+=1
        row["wins"]+=int(r["won"])
        row["brier_sum"]+=(p["probability"]-int(r["won"]))**2
    return {k:{"n":v["n"],"wins":v["wins"],"hit_rate":v["wins"]/v["n"],"brier":v["brier_sum"]/v["n"]} for k,v in groups.items()}

def main():
    import argparse
    parser=argparse.ArgumentParser()
    parser.add_argument("operation",choices=["daily","settlement"])
    parser.add_argument("--ledger",type=Path)
    parser.add_argument("--production",action="store_true")
    args=parser.parse_args()
    now=datetime.now(UTC)
    if args.production:
        from .storage import run_production
        return run_production(args.operation,now,daily,settle,scoreboard)
    if args.ledger is None:
        parser.error("--ledger required without --production")
    report=(daily if args.operation=="daily" else settle)(args.ledger,now)
    print(json.dumps({**report,"scoreboard":scoreboard(args.ledger)},ensure_ascii=False))
    return 4 if report["errors"] else 0
