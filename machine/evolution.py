"""Immutable pre-match inputs, paired model evolution and the existing SCBM parameter contract."""
from datetime import datetime
from collections import defaultdict
from statistics import mean, stdev
from math import log, sqrt, isfinite
from hashlib import sha256
from .core import predict, history_for
from .strata_ledger import opened_positions, settled_positions, append_event
from .config import MACHINE, MINIMUM
PARAMETER="analytical.prior_strength"
DEFAULT=50. if MACHINE=="machine-volleyball" else 4.
DECISION="SCIENTIFIC_MODEL_DECISION"

def capture(f,history,now,baseline,offset,window,strength,minimum):
    def pack(row,keys):
        return {k:row[k].isoformat() if isinstance(row[k],datetime) else row[k] for k in keys if k in row}
    keys=("scope","variant","home_id","away_id","start","status","best_of","target","deciding")
    snapshot={"fixture":pack(f,keys),"history":[pack(r,keys+("observed","regulation","sets")) for r in history_for(f,history,now)],"as_of":now.isoformat()}
    target={"selection":baseline["selection"],"line":baseline["line"],"offset":offset}
    evidence={"snapshot":snapshot,"target":target,"window":window,"strength":strength}
    pair={str(w):replay(evidence,w,strength) for w in (12,6)}
    p=predict(f,history,now,minimum,offset,window=window,prior_strength=strength,target_selection=target["selection"],target_line=target["line"])
    p["model"]+=f"-w{window}"
    if p["probability"]<minimum:
        p["reason"]="BELOW_PROBABILITY_FLOOR"
    return p,{**evidence,"pair":pair,"effective":abs(replay(evidence,window,strength*1.2)-pair[str(window)])>1e-8}

def replay(s,window,strength):
    def unpack(row):
        return {k:datetime.fromisoformat(v) if k in ("start","observed") else v for k,v in row.items()}
    snap=s["snapshot"]
    target=s["target"]
    return predict(unpack(snap["fixture"]),[unpack(r) for r in snap["history"]],datetime.fromisoformat(snap["as_of"]),MINIMUM,target["offset"],window=window,prior_strength=strength,target_selection=target["selection"],target_line=target["line"])["probability"]

def samples(events,now):
    opens=opened_positions(events)
    results=settled_positions(events)
    research={e.payload["evidence_id"]:e.payload for e in events if e.event_type=="RESEARCH_FORECAST_RECORDED"}
    for e in events:
        if e.event_type=="RESEARCH_FORECAST_SETTLED":
            key=e.payload["evidence_id"]
            if key not in opens and key in research:
                opens[key]=research[key]
                results[key]=e.payload
    rows=[]
    for key,r in results.items():
        p=opens.get(key,{})
        if "scientific" not in p or type(r.get("won")) is not bool:
            continue
        t,start,settled=map(datetime.fromisoformat,(p["generated_at"],p["event_at"],r["settled_at"]))
        if t<start<=settled<=now:
            rows.append((key,t,settled,p,int(r["won"])))
    return sorted(rows,key=lambda x:(x[1],x[0]))

def losses(p,y):
    p=max(1e-9,min(1-1e-9,p))
    return (p-y)**2,-(y*log(p)+(1-y)*log(1-p))

def paired(rows):
    groups=defaultdict(list)
    for t,b,c,y in rows:
        groups[t.date()].append(tuple(x-z for x,z in zip(losses(c,y),losses(b,y))))
    evidence={"events":len(rows),"days":len(groups)}
    if len(rows)<30 or len(groups)<10:
        return {**evidence,"reason":"INSUFFICIENT_EVIDENCE","passed":False}
    blocks=[tuple(mean(x[i] for x in group) for i in range(2)) for group in groups.values()]
    diff=[mean(x[i] for x in blocks) for i in range(2)]
    upper=[diff[i]+2.5*stdev(x[i] for x in blocks)/sqrt(len(blocks)) for i in range(2)]
    return {**evidence,"brier_difference":diff[0],"log_loss_difference":diff[1],"brier_upper_95":upper[0],"log_loss_upper_95":upper[1],"passed":all(x<0 for x in upper),"reason":"PAIRED_DAY_BLOCK_TEST"}

def champions(path,events,now,strength):
    states={e.payload["scope"]:e.payload for e in events if e.event_type==DECISION and e.payload["strength"]==strength}
    groups=defaultdict(list)
    for key,t,settled,p,y in samples(events,now):
        if p["scientific"]["strength"]==strength:
            groups[p["scope"]].append((key,t,p["scientific"],y))
    for scope,rows in groups.items():
        prior=states.get(scope,{})
        current=prior.get("window",12)
        cohort=[(key,t,s,y) for key,t,s,y in rows if t.isoformat()>prior.get("through","") and s["window"]==current]
        block=[]
        for item in cohort:
            block.append(item)
            if len(block)>=30 and len({x[1].date() for x in block})>=10:
                break
        evidence=paired([(t,s["pair"]["12"],s["pair"]["6"],y) for _,t,s,y in block])
        if evidence["reason"]=="INSUFFICIENT_EVIDENCE":
            continue
        chosen=6 if evidence["passed"] else 12
        payload={"scope":scope,"window":chosen,"previous":current,"strength":strength,"through":block[-1][1].isoformat(),"evidence":evidence,"cohort":[key for key,_,_,_ in block]}
        ident=sha256(repr((scope,strength,payload["through"],current)).encode()).hexdigest()
        append_event(path,event_id="model:"+ident,event_type=DECISION,payload=payload,occurred_at=now)
        states[scope]=payload
    return {scope:p["window"] for scope,p in states.items()}

def compare(rows,old,new):
    out=[]
    for _,t,_,p,y in rows:
        s=p["scientific"]
        out.append((t,replay(s,s["window"],old),replay(s,s["window"],new),y))
    return paired(out)

def parameter_cycle(store,events,now):
    rows=samples(events,now)
    catalogue={"parameter":PARAMETER,"default_value":DEFAULT,"integer":False,"effective":None}
    route="rpc/bm_parameter_catalog_sync"
    def sync():
        return float(store.parameter_api(route,{"p_machine":MACHINE,"p_rows":[catalogue]}).get(PARAMETER,DEFAULT))
    current=sync()
    if not isfinite(current) or not DEFAULT/4<=current<=DEFAULT*4:
        raise ValueError("CERTIFIED_PARAMETER_OUTSIDE_MODEL_DOMAIN")
    active=[r for r in rows if r[3]["scientific"]["strength"]==current]
    catalogue["effective"]=len(active)>=30 and len({r[1].date() for r in active})>=10 and any(r[3]["scientific"]["effective"] for r in active)
    sync()
    proposals=store.parameter_api("bm_parameter_proposals?machine=eq."+MACHINE+"&state=in.(PROPOSED,CERTIFIED)&order=created_at.asc")
    decisions=[]
    for p in proposals:
        if p["parameter"]!=PARAMETER:
            continue
        old,new=float(p["current_value"]),float(p["proposed_value"])
        state=p["state"]
        if state=="PROPOSED" and (old!=current or not DEFAULT/4<=new<=DEFAULT*4 or not isfinite(new)):
            verdict,evidence="INVALID",{"reason":"STALE_OR_OUTSIDE_MODEL_DOMAIN"}
        else:
            if state=="CERTIFIED" and new!=current:
                continue
            cutoff=datetime.fromisoformat(p["created_at"] if state=="PROPOSED" else p["decided_at"])
            eligible=[r for r in rows if r[2]<=cutoff] if state=="PROPOSED" else [r for r in rows if r[1]>cutoff and r[3]["scientific"]["strength"]==new]
            evidence=compare(eligible,old,new)
            if evidence["reason"]=="INSUFFICIENT_EVIDENCE":
                continue
            verdict=("CERTIFIED" if evidence["passed"] else "REJECTED") if state=="PROPOSED" else ("REVIEWED" if evidence["passed"] else "REVERTED")
        state=store.parameter_api("rpc/bm_parameter_decide",{"p_id":p["id"],"p_state":verdict,"p_evidence":evidence})
        decisions.append({"state":state,"test":evidence})
        if state=="CERTIFIED":
            current=new
        elif state=="REVERTED":
            current=old
    catalogue["effective"]=None
    current=sync()
    actual=[(p["probability"],y) for _,_,_,p,y in rows if p["scientific"]["strength"]==current]
    return current,{"state":"COMPLETE","decisions":decisions,"diagnostics":{PARAMETER:{"value":current,"events":len(actual),"brier":mean(losses(p,y)[0] for p,y in actual) if actual else None,"log_loss":mean(losses(p,y)[1] for p,y in actual) if actual else None}}}
