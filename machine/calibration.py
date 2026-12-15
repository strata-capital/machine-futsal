"""Temporal probability corrections; identity without validated evidence."""
from datetime import datetime
from math import exp, log, log1p
from hashlib import sha256
import json

OFFSETS=(-.75,-.5,-.25,0.,.25,.5,.75)

def adjust(p,offset):
    p=max(1e-9,min(1-1e-9,p))
    return 1/(1+exp(-(log(p)-log1p(-p)+offset)))

def scores(rows,offset):
    ps=[(adjust(p,offset),y) for _,_,p,y in rows]
    return (sum((p-y)**2 for p,y in ps)/len(ps),
            -sum(y*log(p)+(1-y)*log1p(-p) for p,y in ps)/len(ps))

def fit(rows):
    rows=sorted(rows,key=lambda x:x[0])
    days=sorted({x[0].date() for x in rows})
    identity={"offset":0.,"status":"IDENTITY","reason":"INSUFFICIENT_EVIDENCE"}
    if len(days)<8:
        return identity
    boundary=days[len(days)*3//4]
    hold=[x for x in rows if x[0].date()>=boundary]
    first=min(x[0] for x in hold)
    train=[x for x in rows if x[0].date()<boundary and x[1]<first]
    if len(train)<30 or len(hold)<10:
        return identity
    candidate=min(OFFSETS,key=lambda x:(scores(train,x)[1],abs(x)))
    baseline=scores(hold,0.)
    challenger=scores(hold,candidate)
    details={"train":len(train),"holdout":len(hold),"baseline":baseline,"challenger":challenger}
    if not all(a<b-1e-9 for a,b in zip(challenger,baseline)):
        return {**identity,**details,"reason":"HOLDOUT_NOT_IMPROVED"}
    state={**details,"offset":candidate,"status":"PROMOTED","reason":"BOTH_SCORES_IMPROVED"}
    state["digest"]=sha256(json.dumps(state,sort_keys=True).encode()).hexdigest()
    return state

def states(events,as_of):
    from .strata_ledger import opened_positions,settled_positions
    events=list(events)
    opens=opened_positions(events)
    research={e.payload["evidence_id"]:e.payload for e in events if e.event_type=="RESEARCH_FORECAST_RECORDED"}
    results=settled_positions(events)
    for e in events:
        if e.event_type=="RESEARCH_FORECAST_SETTLED":
            pid=e.payload["evidence_id"]
            if pid not in opens and pid in research:
                opens[pid]=research[pid]
                results[pid]=e.payload
    groups={}
    for pid,r in results.items():
        p=opens.get(pid)
        if p is None or type(r.get("won")) is not bool:
            continue
        generated=datetime.fromisoformat(p["generated_at"])
        start=datetime.fromisoformat(p["event_at"])
        settled=datetime.fromisoformat(r["settled_at"])
        raw=p.get("decision_evidence",{}).get("raw_probability",p["probability"])
        if not generated<start<=settled<=as_of or not 0<raw<1:
            continue
        groups.setdefault(p["scope"],[]).append((generated,settled,raw,int(r["won"])))
    return {scope:fit(rows) for scope,rows in groups.items()}
