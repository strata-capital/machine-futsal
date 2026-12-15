from datetime import datetime,UTC,timedelta
import pytest
from machine import evolution as e,core,storage
from machine.strata_ledger import append_event,read_events
NOW=datetime(2026,1,1,tzinfo=UTC)

def fixture():
    f={"scope":"s","variant":"futsal","home_id":"a","away_id":"b","start":NOW+timedelta(hours=1),"status":"notstarted"}
    h=[{**f,"start":NOW-timedelta(days=i+1),"observed":NOW,"status":"finished","regulation":(7 if i<6 else 1,1 if i<6 else 7)} for i in range(12)]
    return f,h

def test_capture():
    f,h=fixture()
    p=core.predict(f,h,NOW,.6)
    selected,s=e.capture(f,h,NOW,p,0.,6,4.,.6)
    assert selected["selection"]==p["selection"]
    assert s["pair"]["6"]!=s["pair"]["12"]
    assert e.replay(s,6,4.)==selected["probability"]
    assert s["effective"]
    assert e.paired([])["reason"]=="INSUFFICIENT_EVIDENCE"
    rows=[(NOW+timedelta(days=i),.3,.8,1) for i in range(30)]
    assert e.paired(rows)["passed"]
    assert not e.paired([(t,c,b,y) for t,b,c,y in rows])["passed"]

def ledger(path,n=30,window=12,start=0,good=True):
    f,h=fixture()
    p=core.predict(f,h,NOW,.6)
    _,s=e.capture(f,h,NOW,p,0.,window,e.DEFAULT,.6)
    for i in range(start,start+n):
        t=NOW+timedelta(days=i)
        key=str(i)
        q={**p,"scientific":{**s,"pair":{"12":.3 if good else .8,"6":.8 if good else .3}},"scope":"s","position_id":key,"generated_at":t.isoformat(),"event_at":(t+timedelta(hours=1)).isoformat()}
        append_event(path,event_id=key+":open",event_type="POSITION_OPENED",payload=q,occurred_at=t)
        append_event(path,event_id=key+":settled",event_type="POSITION_SETTLED",payload={"position_id":key,"won":True,"settled_at":(t+timedelta(hours=2)).isoformat()},occurred_at=t+timedelta(hours=2))
    return read_events(path)

def test_champion(tmp_path):
    p=tmp_path/"l"
    events=ledger(p)
    assert e.samples(events,NOW)==[]
    now=NOW+timedelta(days=31)
    assert e.champions(p,events,now,e.DEFAULT)=={"s":6}
    assert e.champions(p,read_events(p),now,e.DEFAULT)=={"s":6}
    assert len([x for x in read_events(p) if x.event_type==e.DECISION])==1
    events=ledger(p,window=6,start=31,good=False)
    assert e.champions(p,events,NOW+timedelta(days=63),e.DEFAULT)=={"s":12}
    assert e.champions(p,read_events(p),NOW+timedelta(days=63),e.DEFAULT*2)=={}
    assert e.compare(e.samples(events,now),e.DEFAULT,e.DEFAULT*1.2)["events"]==30

class Store:
    def __init__(self,proposals=(),current=e.DEFAULT):
        self.proposals=list(proposals);self.current=current;self.calls=[]
    def parameter_api(self,url,data=None):
        self.calls.append((url,data))
        if "catalog_sync" in url:
            return {e.PARAMETER:self.current}
        if "decide" in url:
            state=data["p_state"]
            if state=="CERTIFIED":self.current=self.proposals[0]["proposed_value"]
            if state=="REVERTED":self.current=self.proposals[0]["current_value"]
            return state
        return self.proposals

def test_parameters(tmp_path,monkeypatch):
    assert e.parameter_cycle(Store(),[],NOW)[0]==e.DEFAULT
    events=ledger(tmp_path/"p")
    now=NOW+timedelta(days=32)
    p={"id":"p","parameter":e.PARAMETER,"state":"PROPOSED","current_value":e.DEFAULT,"proposed_value":e.DEFAULT*1.2,"created_at":now.isoformat()}
    monkeypatch.setattr(e,"compare",lambda *a:{"passed":True,"reason":"PAIRED_DAY_BLOCK_TEST"})
    assert e.parameter_cycle(Store([p]),events,now)[0]==p["proposed_value"]
    assert e.parameter_cycle(Store([{**p,"proposed_value":e.DEFAULT*10}]),events,now)[1]["decisions"][0]["state"]=="INVALID"
    monkeypatch.setattr(e,"compare",lambda *a:{"passed":False,"reason":"INSUFFICIENT_EVIDENCE"})
    assert e.parameter_cycle(Store([p]),[],now)[1]["decisions"]==[]
    monkeypatch.setattr(e,"compare",lambda *a:{"passed":False,"reason":"PAIRED_DAY_BLOCK_TEST"})
    assert e.parameter_cycle(Store([p]),events,now)[1]["decisions"][0]["state"]=="REJECTED"
    certified={**p,"state":"CERTIFIED","decided_at":NOW.isoformat()}
    assert e.parameter_cycle(Store([certified],p["proposed_value"]),events,now)[0]==e.DEFAULT
    monkeypatch.setattr(e,"compare",lambda *a:{"passed":True,"reason":"PAIRED_DAY_BLOCK_TEST"})
    assert e.parameter_cycle(Store([certified],p["proposed_value"]),events,now)[1]["decisions"][0]["state"]=="REVIEWED"
    with pytest.raises(ValueError):e.parameter_cycle(Store(current=0),[],now)

def test_production_and_api(tmp_path,monkeypatch):
    import json
    class Hub:
        def load(self,p):p.write_bytes(b"")
        def save(self,p):pass
    class Projection(Store):
        def sync(self,events):pass
        def diagnostic(self,*args):self.calls.append(args)
    p=Projection()
    def daily(path,now,parameters=None):
        assert parameters==e.DEFAULT
        return {"errors":[]}
    assert storage.production("daily",NOW,daily,None,lambda p:{},Hub(),p,tmp_path/"l",e.parameter_cycle)==0
    assert any(x[0]=="parameter_test" for x in p.calls)
    assert storage.production("settlement",NOW,None,lambda *a:{"errors":[]},lambda p:{},Hub(),p,tmp_path/"l",e.parameter_cycle)==0
    monkeypatch.setenv("SUPABASE_URL","https://example.com")
    monkeypatch.setenv("SUPABASE_SECRET_KEY","eyJtest")
    class Response:
        def __enter__(self):return self
        def __exit__(self,*a):pass
        def read(self):return b'{}'
    calls=[]
    def urlopen(req,timeout):
        calls.append(req)
        return Response()
    monkeypatch.setattr(storage,"urlopen",urlopen)
    store=storage.Projection()
    assert store.parameter_api("rpc/bm_parameter_catalog_sync",{"p_machine":"x"})=={}
    assert json.loads(calls[0].data)=={"p_machine":"x"}
    assert store.parameter_api("bm_parameter_proposals?machine=eq.x")=={}
    assert calls[-1].method=="GET"
