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
from . import evolution

RESEARCH_FORECAST = "RESEARCH_FORECAST_RECORDED"
RESEARCH_RESULT = "RESEARCH_FORECAST_SETTLED"

def research_rows(events):
    return {e.payload["evidence_id"]: e.payload for e in events if e.event_type==RESEARCH_FORECAST}

def research_results(events):
    return {e.payload["evidence_id"]: e.payload for e in events if e.event_type==RESEARCH_RESULT}

def daily(path,now,fetch=provider.get_json,parameters=None):
    events=read_events(path)
    opened=opened_positions(events)
    calibration=states(events,now)
    strength=evolution.DEFAULT if parameters is None else parameters
    models=evolution.champions(path,events,now,strength)
    research=research_rows(events)
    observed=0
    abstentions=[]
    errors=[]
    count=0
    day=now.astimezone(ZoneInfo("Europe/Lisbon")).date()
    cache={}
    coverage={"acquired":0,"eligible":0,"analysed":0,"already_published":0,"outside_window_or_status":0,"competitions":{},"sources":{}}
    for variant in VARIANTS:
        fixtures,err=provider.schedule(variant,day,now,fetch)
        errors.extend(err)
        coverage["acquired"]+=len(fixtures)
        for f in fixtures:
            source=f.get("source","fpf" if f["provider_id"].startswith("fpf:") else "sofascore")
            coverage["sources"][source]=coverage["sources"].get(source,0)+1
            comp=coverage["competitions"].setdefault(f["scope"],{"name":f["competition"],"acquired":0,"eligible":0,"analysed":0,"published":0})
            comp["acquired"]+=1
            if f["start"]<=now or f["start"].astimezone(ZoneInfo("Europe/Lisbon")).date() not in (day,day+timedelta(days=1)) or f["status"]!="notstarted":
                coverage["outside_window_or_status"]+=1
                continue
            coverage["eligible"]+=1
            comp["eligible"]+=1
            pid=MACHINE+":"+f["id"]
            if pid in opened:
                coverage["already_published"]+=1
                continue
            if (variant,f["home_id"],f["away_id"]) not in cache:
                cache[variant,f["home_id"],f["away_id"]]=provider.recent(f,now,fetch)
            history,err=cache[variant,f["home_id"],f["away_id"]]
            errors.extend(err)
            try:
                # The public archive is observed now. Only completed earlier events enter the model.
                state=calibration.get(f["scope"],{"offset":0.,"status":"IDENTITY"})
                p=predict(f,history,now,MINIMUM,state["offset"])
                coverage["analysed"]+=1
                comp["analysed"]+=1
                if "raw_probability" in p:
                    p,scientific=evolution.capture(f,history,now,p,state["offset"],models.get(f["scope"],12),strength,MINIMUM)
                    p["scientific"]=scientific
            except ValueError:
                errors.append("MODEL_INPUT_INVALID:"+f["id"])
                continue
            reason=p.get("reason")
            if reason:
                abstentions.append(reason+":"+f["id"])
                if "raw_probability" not in p or pid in research:
                    continue
            payload={**p,"position_id":pid,"event_id":f["id"],"provider_id":f["provider_id"],
                "scope":f["scope"],"variant":variant,"competition":f["competition"],
                "home_id":f["home_id"],"away_id":f["away_id"],"home_team":f["home"],
                "away_team":f["away"],"event_at":f["start"].isoformat(),"generated_at":now.isoformat(),
                "market_scope":"FULL_MATCH_POINTS" if variant=="volleyball" else "REGULATION",
                "decision_evidence":{"decision":"ABSTAIN" if reason else "PUBLISH","decision_probability":p["probability"],
                   "raw_probability":p["raw_probability"],"final_probability":p["probability"],
                   "calibration":state,
                   "minimum_probability":MINIMUM,"odds_dependency":False}}
            if reason:
                payload.pop("position_id")
                payload["evidence_id"]=pid
                append_event(path,event_id=pid+":research",event_type=RESEARCH_FORECAST,payload=payload,occurred_at=now)
                research[pid]=payload
                observed+=1
                continue
            append_event(path,event_id=open_event_id(pid),event_type=POSITION_OPENED,payload=payload,occurred_at=now)
            opened[pid]=payload
            count+=1
            comp["published"]+=1
    return {"published":count,"coverage":coverage,"errors":errors,"abstentions":abstentions,"research_recorded":observed,"calibration":calibration,"scientific_models":models,"prior_strength":strength}

def settle(path,now,fetch=provider.get_json):
    events=read_events(path)
    closed=settled_positions(events)
    errors=[]
    count=0
    research_closed=research_results(events)
    observations=research_rows(events)
    research_count=0
    work=[(False,pid,p) for pid,p in opened_positions(events).items()]+[(True,pid,p) for pid,p in observations.items()]
    for scientific,pid,p in work:
        if pid in (research_closed if scientific else closed) or datetime.fromisoformat(p["event_at"])>=now:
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
        result={**r,"settled_at":now.isoformat(),"result_source":p["provider_id"].split(":")[0] if p["provider_id"].startswith(("fpf:","rfef:","pl:")) else "sofascore"}
        if scientific:
            append_event(path,event_id=pid+":research-settled",event_type=RESEARCH_RESULT,
                         payload={**result,"evidence_id":pid},occurred_at=now)
            research_closed[pid]=result
            research_count+=1
        else:
            append_event(path,event_id=settled_event_id(pid),event_type=POSITION_SETTLED,
                         payload={**result,"position_id":pid},occurred_at=now)
            count+=1
    scored=[(p,research_closed[pid]) for pid,p in observations.items() if pid in research_closed
            and type(research_closed[pid].get("won")) is bool]
    return {"settled":count,"errors":errors,"research_settled":research_count,
            "research_evidence":{"scored":len(scored),"wins":sum(int(r["won"]) for p,r in scored),
                "brier":sum((p["probability"]-int(r["won"]))**2 for p,r in scored)/len(scored) if scored else None}}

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
